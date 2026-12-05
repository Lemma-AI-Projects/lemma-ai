"""Storage of build records (course_builds). The only module touching the
table. Reads select columns (always fresh) together with the database's
now(), so lease checks use one clock whichever machine reads. Writes are
Core statements inside the caller's transaction scope.

work_json is no longer read or written (the map draft it held went away
with the cross check); the column stays until a later revision drops it."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from core.transaction import limit_lock_wait
from models.course_build import CourseBuild
from services.course_builder.types import RevisionRecord, RunRecord, RunState

_B = CourseBuild
_COLUMNS = (
    _B.course_id,
    _B.user_id,
    _B.conversation_id,
    _B.run_status,
    _B.run_id,
    _B.lease_until,
    _B.error_code,
    _B.error_problems_json,
    _B.revisions_json,
    _B.runs_json,
    _B.closed_run_id,
    _B.updated_at,
    func.now().label("now"),
)


@dataclass(frozen=True)
class BuildRow:
    course_id: uuid.UUID
    user_id: uuid.UUID
    conversation_id: uuid.UUID | None
    run: RunState
    revisions: list[RevisionRecord]
    runs: list[RunRecord]
    closed_run_id: uuid.UUID | None
    updated_at: datetime
    now: datetime  # the database's clock at the read


async def read(
    db: AsyncSession,
    *,
    course_id: uuid.UUID,
    user_id: uuid.UUID | None = None,
    lock: bool = False,
) -> BuildRow | None:
    """The build, or None (none, or not the caller's when user_id is given).
    lock=True: SELECT ... FOR UPDATE with the wait limit — the first lock in
    the order course_builds row -> course row -> schedule lock."""
    stmt = select(*_COLUMNS).where(_B.course_id == course_id)
    if user_id is not None:
        stmt = stmt.where(_B.user_id == user_id)
    if lock:
        await limit_lock_wait(db)
        stmt = stmt.with_for_update(of=_B)
    row = (await db.execute(stmt)).one_or_none()
    if row is None:
        return None
    return BuildRow(
        course_id=row.course_id,
        user_id=row.user_id,
        conversation_id=row.conversation_id,
        run=RunState(
            status=row.run_status,
            run_id=row.run_id,
            lease_until=row.lease_until,
            error_code=row.error_code,
            error_problems=list(row.error_problems_json or []),
        ),
        revisions=[RevisionRecord.model_validate(record) for record in row.revisions_json or []],
        runs=[RunRecord.model_validate(record) for record in row.runs_json or []],
        closed_run_id=row.closed_run_id,
        updated_at=row.updated_at,
        now=row.now,
    )


async def find_by_conversation(
    db: AsyncSession, *, user_id: uuid.UUID, conversation_id: uuid.UUID
) -> uuid.UUID | None:
    """The course handed over from this conversation, deleted or not."""
    return (
        await db.execute(
            select(_B.course_id).where(_B.user_id == user_id, _B.conversation_id == conversation_id)
        )
    ).scalar_one_or_none()


def _lease(seconds: float) -> object:
    return func.now() + timedelta(seconds=seconds)


async def insert_running(
    db: AsyncSession,
    *,
    course_id: uuid.UUID,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    run_id: uuid.UUID,
    lease_s: float,
    runs: list[RunRecord],
) -> None:
    await db.execute(
        insert(_B).values(
            course_id=course_id,
            user_id=user_id,
            conversation_id=conversation_id,
            run_status="running",
            run_id=run_id,
            lease_until=_lease(lease_s),
            runs_json=_runs_json(runs),
        )
    )


async def start_run(
    db: AsyncSession, *, course_id: uuid.UUID, run_id: uuid.UUID, lease_s: float
) -> None:
    """A new run: running under a new run_id, failure cleared."""
    await db.execute(
        update(_B)
        .where(_B.course_id == course_id)
        .values(
            run_status="running",
            run_id=run_id,
            lease_until=_lease(lease_s),
            error_code=None,
            error_problems_json=None,
        )
    )


async def claim_closing(db: AsyncSession, *, course_id: uuid.UUID, lease_s: float) -> None:
    """The run owing its closing turn runs again under the same run_id, for
    the closing only. The failure's findings are kept for when it fails again."""
    await db.execute(
        update(_B)
        .where(_B.course_id == course_id)
        .values(run_status="running", lease_until=_lease(lease_s), error_code=None)
    )


async def renew_lease(db: AsyncSession, *, course_id: uuid.UUID, lease_s: float) -> None:
    await db.execute(update(_B).where(_B.course_id == course_id).values(lease_until=_lease(lease_s)))


async def set_revisions(db: AsyncSession, *, course_id: uuid.UUID, revisions: list[RevisionRecord]) -> None:
    """The whole list, under the caller's row lock."""
    await db.execute(
        update(_B)
        .where(_B.course_id == course_id)
        .values(revisions_json=[record.model_dump(mode="json") for record in revisions])
    )


def _runs_json(runs: list[RunRecord]) -> list[dict[str, object]]:
    return [record.model_dump(mode="json") for record in runs]


async def set_runs(db: AsyncSession, *, course_id: uuid.UUID, runs: list[RunRecord]) -> None:
    """The whole list, under the caller's row lock."""
    await db.execute(update(_B).where(_B.course_id == course_id).values(runs_json=_runs_json(runs)))


async def mark_closed(db: AsyncSession, *, course_id: uuid.UUID, run_id: uuid.UUID) -> None:
    """This run's closing turn is written (or no longer owed)."""
    await db.execute(update(_B).where(_B.course_id == course_id).values(closed_run_id=run_id))


async def finish_run(db: AsyncSession, *, course_id: uuid.UUID) -> None:
    """Nothing running: the build waits for the user, or is done."""
    await db.execute(
        update(_B)
        .where(_B.course_id == course_id)
        .values(run_status="idle", run_id=None, lease_until=None, error_code=None, error_problems_json=None)
    )


async def fail_run(
    db: AsyncSession, *, course_id: uuid.UUID, code: str, problems: list[str]
) -> None:
    """Failed at the current step. run_id is kept, so a re-delivered task of
    the same run still finds the run over and exits."""
    await db.execute(
        update(_B)
        .where(_B.course_id == course_id)
        .values(run_status="failed", lease_until=None, error_code=code, error_problems_json=problems or None)
    )

