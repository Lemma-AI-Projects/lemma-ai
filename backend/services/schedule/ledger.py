"""The schedule book (日程本): stores tasks. Only these four actions change it.

Knows nothing about courses, AI or the rules layer (it never imports rules,
sources or derived). Every action:
- runs inside `transaction(db)`; all or nothing;
- takes the user's schedule lock first (同一个用户的日程写入一个一个来),
  blocking up to the shared lock limit;
- carries the source and only touches tasks that source placed (invariant 3);
- reads the rows it decides on fresh, by column.

Completed tasks are never moved, withdrawn or rolled back (invariant 2).
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime

from sqlalchemy import bindparam, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.transaction import lock_in_transaction, transaction, try_lock_in_transaction
from models.schedule_task import ScheduleTask
from services.schedule.errors import INVALID_PROGRESS, ScheduleError
from services.schedule.ledger_decisions import (
    Existing,
    move_refusal,
    placement,
    progress_to_store,
    valid_progress,
    withdrawal,
)
from services.schedule.types import NewTask, OrderKey, SourceRef, Task, TaskMove

_TASKS = ScheduleTask.__table__


def _lock_key(user_id: uuid.UUID) -> str:
    return f"schedule:{user_id}"


async def lock_user_schedule(db: AsyncSession, *, user_id: uuid.UUID) -> None:
    """Take the user's schedule lock for the rest of the current transaction
    (lock_in_transaction with key "schedule:{user_id}"), waiting at most the
    shared lock limit. Must be inside a transaction scope. A timeout surfaces
    as BusyError (resource_busy) when it leaves the scope.

    Lock order: a course row lock, if any, is taken before this one; while
    holding this lock, never write to or lock rows of the course library.
    """
    await lock_in_transaction(db, _lock_key(user_id))


async def try_lock_user_schedule(db: AsyncSession, *, user_id: uuid.UUID) -> bool:
    """The same lock without waiting (the rules layer's queries use this so a
    waiting query never holds a connection)."""
    return await try_lock_in_transaction(db, _lock_key(user_id))


def _of_source(user_id: uuid.UUID, source: SourceRef) -> tuple:
    return (
        ScheduleTask.user_id == user_id,
        ScheduleTask.source_kind == source.kind,
        ScheduleTask.source_id == source.id,
    )


async def _existing(db: AsyncSession, user_id: uuid.UUID, source: SourceRef) -> list[Existing]:
    rows = await db.execute(
        select(
            ScheduleTask.item_ref,
            ScheduleTask.sequence,
            ScheduleTask.planned_date,
            ScheduleTask.completed_at,
        ).where(*_of_source(user_id, source))
    )
    return [
        Existing(
            key=OrderKey(item_ref=item_ref, sequence=sequence, planned_date=planned_date),
            completed=completed_at is not None,
        )
        for item_ref, sequence, planned_date, completed_at in rows.all()
    ]


async def place_tasks(
    db: AsyncSession, *, user_id: uuid.UUID, source: SourceRef, tasks: Sequence[NewTask]
) -> None:
    """放入: items this source already has a task for are skipped (existing
    tasks untouched). If the source's unfinished tasks would then be out of
    order, the whole batch is refused (task_order_violation). Each new row
    gets original_planned_date = planned_date, progress 0."""
    async with transaction(db):
        await lock_user_schedule(db, user_id=user_id)
        to_insert, refuse = placement(await _existing(db, user_id, source), tasks)
        if refuse is not None:
            raise ScheduleError(refuse)
        if to_insert:
            await db.execute(
                insert(ScheduleTask).values(
                    [
                        {
                            "id": uuid.uuid4(),
                            "user_id": user_id,
                            "source_kind": source.kind,
                            "source_id": source.id,
                            "item_ref": task.item_ref,
                            "title": task.title,
                            "weight": task.weight,
                            "sequence": task.sequence,
                            "planned_date": task.planned_date,
                            "original_planned_date": task.planned_date,
                            "overdue_policy": task.overdue_policy,
                            "progress": 0,
                        }
                        for task in to_insert
                    ]
                )
            )


async def move_tasks(
    db: AsyncSession, *, user_id: uuid.UUID, source: SourceRef, moves: Sequence[TaskMove]
) -> None:
    """改期: every item must be an unfinished task of this source
    (task_not_found / task_completed) and the result must keep order
    (task_order_violation); otherwise the whole batch is refused. Only
    planned_date changes."""
    if not moves:
        return
    async with transaction(db):
        await lock_user_schedule(db, user_id=user_id)
        refuse = move_refusal(await _existing(db, user_id, source), moves)
        if refuse is not None:
            raise ScheduleError(refuse)
        await db.execute(
            update(_TASKS)
            .where(
                _TASKS.c.user_id == user_id,
                _TASKS.c.source_kind == source.kind,
                _TASKS.c.source_id == source.id,
                _TASKS.c.item_ref == bindparam("ref"),
            )
            .values(planned_date=bindparam("day")),
            [{"ref": move.item_ref, "day": move.planned_date} for move in moves],
        )


async def withdraw_tasks(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    source: SourceRef,
    item_refs: Sequence[str] | None = None,
) -> None:
    """撤走: delete the named tasks, or all unfinished ones when item_refs is
    None. A named item that is completed refuses the batch (task_completed);
    a named item that does not exist counts as already withdrawn."""
    async with transaction(db):
        await lock_user_schedule(db, user_id=user_id)
        refs, refuse = withdrawal(await _existing(db, user_id, source), item_refs)
        if refuse is not None:
            raise ScheduleError(refuse)
        if refs:
            await db.execute(
                _TASKS.delete().where(
                    _TASKS.c.user_id == user_id,
                    _TASKS.c.source_kind == source.kind,
                    _TASKS.c.source_id == source.id,
                    _TASKS.c.item_ref.in_(refs),
                    _TASKS.c.completed_at.is_(None),
                )
            )


async def record_progress(
    db: AsyncSession, *, user_id: uuid.UUID, source: SourceRef, item_ref: str, progress: float
) -> None:
    """记进度: progress outside 0..1 is invalid_progress. No such task: do
    nothing. Completed, or not larger than the stored value: unchanged.
    Otherwise store it; at 1 set completed_at = now."""
    if not valid_progress(progress):
        raise ScheduleError(INVALID_PROGRESS)
    async with transaction(db):
        await lock_user_schedule(db, user_id=user_id)
        row = (
            await db.execute(
                select(ScheduleTask.progress, ScheduleTask.completed_at).where(
                    *_of_source(user_id, source), ScheduleTask.item_ref == item_ref
                )
            )
        ).one_or_none()
        if row is None:
            return
        value = progress_to_store(current=row.progress, completed=row.completed_at is not None, reported=progress)
        if value is None:
            return
        await db.execute(
            update(_TASKS)
            .where(
                _TASKS.c.user_id == user_id,
                _TASKS.c.source_kind == source.kind,
                _TASKS.c.source_id == source.id,
                _TASKS.c.item_ref == item_ref,
            )
            .values(progress=value, completed_at=datetime.now(UTC) if value >= 1 else None)
        )


_ORDER = (ScheduleTask.planned_date, ScheduleTask.created_at, ScheduleTask.sequence)


async def _tasks(db: AsyncSession, *criteria: object, order: tuple = _ORDER) -> list[Task]:
    rows = await db.execute(
        select(ScheduleTask).where(*criteria).order_by(*order).execution_options(populate_existing=True)
    )
    return [_to_task(row) for row in rows.scalars()]


async def list_source_tasks(
    db: AsyncSession, *, user_id: uuid.UUID, source: SourceRef
) -> list[Task]:
    """按来源读: every task of this source (finished or not), by sequence.
    For sources (schedulers) only; date-range reads go through the rules
    layer."""
    return await _tasks(
        db,
        *_of_source(user_id, source),
        order=(ScheduleTask.sequence.asc().nulls_last(), ScheduleTask.planned_date, ScheduleTask.created_at),
    )


async def list_tasks_in_range(
    db: AsyncSession, *, user_id: uuid.UUID, start: date, end: date | None
) -> list[Task]:
    """按用户和日子的范围读 (end None = no upper bound). Used inside the
    package by the rules layer; not part of the public entry."""
    criteria = [ScheduleTask.user_id == user_id, ScheduleTask.planned_date >= start]
    if end is not None:
        criteria.append(ScheduleTask.planned_date <= end)
    return await _tasks(db, *criteria)


async def list_unfinished_tasks(db: AsyncSession, *, user_id: uuid.UUID) -> list[Task]:
    """All of the user's unfinished tasks, for overdue processing. Used inside
    the package by the rules layer; not part of the public entry."""
    return await _tasks(db, ScheduleTask.user_id == user_id, ScheduleTask.completed_at.is_(None))


async def first_placed(db: AsyncSession, *, user_id: uuid.UUID) -> dict[SourceRef, datetime]:
    """Each source's earliest created_at among the user's tasks on record
    (按各自第一次放入日程的先后). Used inside the package by the rules layer."""
    rows = await db.execute(
        select(ScheduleTask.source_kind, ScheduleTask.source_id, func.min(ScheduleTask.created_at))
        .where(ScheduleTask.user_id == user_id)
        .group_by(ScheduleTask.source_kind, ScheduleTask.source_id)
    )
    return {SourceRef(kind=kind, id=source_id): first for kind, source_id, first in rows.all()}


def _to_task(row: ScheduleTask) -> Task:
    """Row -> boundary type; rows never leave this module."""
    return Task(
        id=row.id,
        user_id=row.user_id,
        source=SourceRef(kind=row.source_kind, id=row.source_id),
        item_ref=row.item_ref,
        title=row.title,
        weight=row.weight,
        sequence=row.sequence,
        planned_date=row.planned_date,
        original_planned_date=row.original_planned_date,
        overdue_policy=row.overdue_policy,  # type: ignore[arg-type]
        progress=row.progress,
        completed_at=row.completed_at,
        created_at=row.created_at,
    )
