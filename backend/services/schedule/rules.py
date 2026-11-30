"""Rules layer (规则层): overdue processing, the queries, comfort load.

Doesn't know which course a task belongs to; reaches sources only through
the registry.

Every query starts with _ensure_overdue_processed:
1. this session carries the "processing overdue for this user" mark
   (db.info[_OVERDUE_MARK_KEY] == user_id): return — we are inside a source's
   replan, reading in the same transaction what has already been reconciled
   and moved;
2. the processing record is today or later (不早于今天): return, without
   lock or write;
3. open a transaction scope and TRY the user's schedule lock
   (try_lock_user_schedule — never blocks);
4. got it: read the record again (fresh, by column); processed -> return
   (another request just finished); otherwise set the mark and process
   overdue (_process_overdue), clearing the mark afterwards whether it
   succeeded or not; every source succeeded -> record = today, in the same
   transaction as the task changes, so step 2 seeing "processed" implies the
   changes are visible;
5. didn't get it: leave the scope — it ends the transaction (nothing was
   written) and the connection goes back to the pool — then sleep outside
   any transaction and go back to step 2. After 15 s in total ->
   BusyError (resource_busy); a query never answers with unprocessed data.
   Inside someone else's scope (depth > 0 on entry) there is no retry: the
   query can't end a transaction it doesn't own, so a missed lock is
   resource_busy at once.

Write actions keep blocking for the lock (up to the shared 5 s limit).

So a source's replan can call the public queries without recursing, and
neither the query signatures nor SourceHandler need a special flag.
"""

import asyncio
import logging
import time
import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import BusyError
from core.transaction import transaction, transaction_depth
from models.schedule_overdue_record import ScheduleOverdueRecord
from services.product_params import SCHEDULE
from services.schedule.derived import daily_load, overdue_sources, sources_in_placement_order, task_status
from services.schedule.errors import SOURCE_NOT_REGISTERED, ScheduleError
from services.schedule.ledger import (
    first_placed,
    list_source_tasks,
    list_tasks_in_range,
    list_unfinished_tasks,
    record_progress,
    try_lock_user_schedule,
)
from services.schedule.sources import handler_for
from services.schedule.types import DayLoad, SourceHandler, SourceRef, Task, TaskView

logger = logging.getLogger("lemma.schedule.rules")

_OVERDUE_MARK_KEY = "lemma_schedule_overdue_user"
_RETRY_INTERVAL_S = 0.3
_WAIT_LIMIT_S = 15.0


def comfort_load() -> float:
    """舒适量 (services/product_params.py, SCHEDULE section)."""
    return SCHEDULE.comfort_load


async def _last_processed_on(db: AsyncSession, *, user_id: uuid.UUID) -> date | None:
    """ScheduleOverdueRecord.last_processed_on, selected by column so a value
    the session already holds is never reused after taking the lock."""
    return (
        await db.execute(
            select(ScheduleOverdueRecord.last_processed_on).where(
                ScheduleOverdueRecord.user_id == user_id
            )
        )
    ).scalar_one_or_none()


def _processed(last: date | None, today: date) -> bool:
    return last is not None and last >= today


async def _record_processed(db: AsyncSession, *, user_id: uuid.UUID, today: date) -> None:
    """Upsert the ScheduleOverdueRecord row for the user; never moves it back."""
    statement = insert(ScheduleOverdueRecord).values(user_id=user_id, last_processed_on=today)
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=[ScheduleOverdueRecord.user_id],
            set_={
                "last_processed_on": func.greatest(
                    ScheduleOverdueRecord.last_processed_on, statement.excluded.last_processed_on
                ),
                "updated_at": func.now(),
            },
        )
    )


async def _ensure_overdue_processed(
    db: AsyncSession, *, user_id: uuid.UUID, today: date
) -> None:
    """Steps 1-5 in the module docstring."""
    if db.info.get(_OVERDUE_MARK_KEY) == user_id:
        return
    nested = transaction_depth(db) > 0
    waiting_since: float | None = None
    while True:
        if _processed(await _last_processed_on(db, user_id=user_id), today):
            return
        got_lock = False
        async with transaction(db):
            if await try_lock_user_schedule(db, user_id=user_id):
                got_lock = True
                if not _processed(await _last_processed_on(db, user_id=user_id), today):
                    db.info[_OVERDUE_MARK_KEY] = user_id
                    try:
                        succeeded = await _process_overdue(db, user_id=user_id, today=today)
                    finally:
                        db.info.pop(_OVERDUE_MARK_KEY, None)
                    if succeeded:
                        await _record_processed(db, user_id=user_id, today=today)
        if got_lock:
            return
        if nested:
            raise BusyError("schedule lock held by someone else")
        # The scope above ended the transaction: this session holds no
        # connection while it sleeps.
        now = time.monotonic()
        waiting_since = now if waiting_since is None else waiting_since
        if now - waiting_since >= _WAIT_LIMIT_S:
            raise BusyError("overdue processing still running elsewhere")
        await asyncio.sleep(_RETRY_INTERVAL_S)


def _handler(source: SourceRef) -> SourceHandler:
    handler = handler_for(source.kind)
    if handler is None:
        raise ScheduleError(SOURCE_NOT_REGISTERED, f"no handler for source kind {source.kind!r}")
    return handler


async def _process_overdue(db: AsyncSession, *, user_id: uuid.UUID, today: date) -> bool:
    """处理过期, inside the caller's scope and schedule lock.

    1. For every source with unfinished tasks, in first-placement order:
       apply its reconcile_progress answer with record_progress, inside its
       own savepoint; a failure rolls back only that source, which is then
       not replanned today.
    2. For every source with overdue tasks, in first-placement order: its
       replan(today), inside its own savepoint; a failure (including an
       unregistered kind or a lock timeout) rolls back only that source and
       moves on.
    Returns True when every source succeeded in both phases.
    """
    unfinished = await list_unfinished_tasks(db, user_id=user_id)
    if not unfinished:
        return True
    placed = await first_placed(db, user_id=user_id)
    failed: set[SourceRef] = set()

    for source in sources_in_placement_order([task.source for task in unfinished], placed):
        try:
            async with db.begin_nested():
                reports = await _handler(source).reconcile_progress(db, user_id=user_id, source_id=source.id)
                for report in reports:
                    await record_progress(
                        db, user_id=user_id, source=source, item_ref=report.item_ref, progress=report.progress
                    )
        except Exception:  # noqa: BLE001 — one source must not stop the others
            logger.exception("reconcile_progress failed for %s (user %s)", source, user_id)
            failed.add(source)

    unfinished = await list_unfinished_tasks(db, user_id=user_id)
    for source in overdue_sources(unfinished, placed, today=today):
        if source in failed:
            continue
        try:
            async with db.begin_nested():
                await _handler(source).replan(db, user_id=user_id, source_id=source.id, today=today)
        except Exception:  # noqa: BLE001 — one source must not stop the others
            logger.exception("replan failed for %s (user %s)", source, user_id)
            failed.add(source)
    return not failed


def _view(task: Task, today: date) -> TaskView:
    return TaskView(
        **task.model_dump(), status=task_status(task.planned_date, task.completed_at, today=today)
    )


async def today_list(db: AsyncSession, *, user_id: uuid.UUID, today: date) -> list[TaskView]:
    """今天的清单: tasks planned for today, each with its status."""
    await _ensure_overdue_processed(db, user_id=user_id, today=today)
    tasks = await list_tasks_in_range(db, user_id=user_id, start=today, end=today)
    return [_view(task, today) for task in tasks]


async def list_tasks(
    db: AsyncSession, *, user_id: uuid.UUID, start: date, end: date, today: date
) -> list[TaskView]:
    """查任务: tasks planned from start to end inclusive, each with its status."""
    await _ensure_overdue_processed(db, user_id=user_id, today=today)
    tasks = await list_tasks_in_range(db, user_id=user_id, start=start, end=end)
    return [_view(task, today) for task in tasks]


async def list_tasks_by_source(
    db: AsyncSession, *, user_id: uuid.UUID, source: SourceRef, today: date
) -> list[TaskView]:
    """按来源查任务: every task of one source, finished or not, each with its
    status, by sequence. Unlike the schedule book's list_source_tasks (which
    replans read), overdue is processed first, so the days are the ones the
    calendar shows."""
    await _ensure_overdue_processed(db, user_id=user_id, today=today)
    tasks = await list_source_tasks(db, user_id=user_id, source=source)
    return [_view(task, today) for task in tasks]


async def load_by_day(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    start: date,
    end: date | None,
    today: date,
    exclude_source: SourceRef | None = None,
) -> list[DayLoad]:
    """查负荷: one entry per day from start to end inclusive. end None = up to
    the last day that has an unfinished task (empty list when there is none).
    exclude_source leaves one source out, e.g. the course being replanned."""
    await _ensure_overdue_processed(db, user_id=user_id, today=today)
    tasks = await list_tasks_in_range(db, user_id=user_id, start=start, end=end)
    if end is None:
        counted = [t for t in tasks if t.source != exclude_source and t.completed_at is None]
        if not counted:
            return []
        end = max(t.planned_date for t in counted)
    if end < start:
        return []
    return daily_load(tasks, start=start, end=end, exclude_source=exclude_source)
