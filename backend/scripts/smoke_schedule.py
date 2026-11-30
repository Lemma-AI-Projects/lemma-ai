"""Schedule system smoke on the real database: the four actions, overdue
processing, the queries and endpoints, the source registry and locks.

Run (from backend/), with a profile that has no schedule tasks and no
processing record yet (the script refuses otherwise):
    uv run python scripts/smoke_schedule.py --user-id <profile uuid>

Uses fake sources registered by the script and fake "today"s in 2030 for
the rules part, then the real today (user's timezone) for the endpoints. Every
task and the processing record it creates are removed at the end. Lines
tagged [不变量 N] map to the handoff doc's invariants.
"""

import argparse
import asyncio
import sys
import time
import uuid
from collections.abc import Awaitable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, event, func, insert, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from core.config import settings
from core.database import AsyncSessionLocal, engine
from core.errors import BusinessError, BusyError
from core.security import CurrentUser, get_current_user
from core.transaction import transaction
from main import app
from models.schedule_overdue_record import ScheduleOverdueRecord
from models.schedule_task import ScheduleTask
from services import schedule as sched
from services.schedule import ItemProgress, NewTask, SourceRef, TaskMove
from services.user_service import local_today

FAILURES: list[str] = []
STATEMENTS = 0
TRY_LOCKS = 0
LOG: list[tuple[str, str]] = []
D0 = date(2030, 1, 7)  # a Monday, far from any real data


def check(condition: bool, label: str) -> None:
    print(("PASS " if condition else "FAIL ") + label)
    if not condition:
        FAILURES.append(label)


@event.listens_for(engine.sync_engine, "before_cursor_execute")
def _count(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
    global STATEMENTS, TRY_LOCKS
    STATEMENTS += 1
    if "pg_try_advisory_xact_lock" in statement:
        TRY_LOCKS += 1


# A second engine for lock holders, so the app pool only ever shows the
# session under test.
_holder_engine = create_async_engine(
    settings.database_url, poolclass=NullPool, connect_args={"timeout": 10, "command_timeout": 30}
)
HolderSession = async_sessionmaker(_holder_engine, expire_on_commit=False, autoflush=False)


class FakeSource:
    """A SourceHandler whose replan moves its overdue tasks to today, after
    calling the public queries (they must not recurse)."""

    def __init__(self, label: str) -> None:
        self.label = label
        self.kind = f"smoke-{label}-{uuid.uuid4().hex[:6]}"
        self.ref = SourceRef(kind=self.kind, id="s1")
        self.reports: dict[str, float] = {}
        self.fail_reconcile = False
        self.fail_replan = False
        self.seen_load: list[Any] = []
        self.seen_by_source: list[Any] = []

    async def reconcile_progress(self, db: Any, *, user_id: uuid.UUID, source_id: str) -> list[ItemProgress]:
        LOG.append((self.label, "reconcile"))
        if self.fail_reconcile:
            raise RuntimeError("reconcile failed (smoke)")
        return [ItemProgress(item_ref=ref, progress=value) for ref, value in self.reports.items()]

    async def replan(self, db: Any, *, user_id: uuid.UUID, source_id: str, today: date) -> None:
        LOG.append((self.label, "replan"))
        self.seen_load = await sched.load_by_day(
            db, user_id=user_id, start=today, end=today + timedelta(days=13), today=today, exclude_source=self.ref
        )
        await sched.list_tasks(db, user_id=user_id, start=today, end=today, today=today)
        unfinished = [t for t in await sched.list_source_tasks(db, user_id=user_id, source=self.ref) if t.completed_at is None]
        moves = [TaskMove(item_ref=t.item_ref, planned_date=today) for t in unfinished if t.planned_date < today]
        await sched.move_tasks(db, user_id=user_id, source=self.ref, moves=moves)
        self.seen_by_source = await sched.list_tasks_by_source(db, user_id=user_id, source=self.ref, today=today)
        if self.fail_replan:
            raise RuntimeError("replan failed after moving (smoke)")


def nt(ref: str, seq: int | None, day: date, weight: int = 2) -> NewTask:
    return NewTask(item_ref=ref, title=f"smoke {ref}", weight=weight, sequence=seq, planned_date=day)


def d(offset: int) -> date:
    return D0 + timedelta(days=offset)


async def expect_code(code: str, coro: Awaitable[Any], label: str) -> None:
    try:
        await coro
    except BusinessError as error:
        check(error.code == code, f"{label} -> {code} (got {error.code})")
        return
    check(False, f"{label} -> {code} (nothing raised)")


async def run(coro_factory: Any) -> Any:
    async with AsyncSessionLocal() as db:
        return await coro_factory(db)


async def tasks_of(user_id: uuid.UUID, source: SourceRef) -> dict[str, Any]:
    async with AsyncSessionLocal() as db:
        return {t.item_ref: t for t in await sched.list_source_tasks(db, user_id=user_id, source=source)}


async def record_of(user_id: uuid.UUID) -> date | None:
    async with AsyncSessionLocal() as db:
        return (
            await db.execute(select(ScheduleOverdueRecord.last_processed_on).where(ScheduleOverdueRecord.user_id == user_id))
        ).scalar_one_or_none()


async def set_record(user_id: uuid.UUID, day: date | None) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(delete(ScheduleOverdueRecord).where(ScheduleOverdueRecord.user_id == user_id))
        if day is not None:
            await db.execute(insert(ScheduleOverdueRecord).values(user_id=user_id, last_processed_on=day))
        await db.commit()


async def clear_tasks(user_id: uuid.UUID) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(delete(ScheduleTask).where(ScheduleTask.user_id == user_id))
        await db.commit()


def calls(label: str, kind: str) -> int:
    return sum(1 for who, what in LOG if who == label and what == kind)


async def ledger_actions(user_id: uuid.UUID, a: FakeSource, b: FakeSource) -> None:
    await run(lambda db: sched.place_tasks(db, user_id=user_id, source=a.ref, tasks=[nt("a1", 1, d(0)), nt("a2", 2, d(1)), nt("a3", 3, d(2))]))
    tasks = await tasks_of(user_id, a.ref)
    check(sorted(tasks) == ["a1", "a2", "a3"] and all(t.original_planned_date == t.planned_date and t.progress == 0 for t in tasks.values()), "place 3 tasks")

    await run(lambda db: sched.place_tasks(db, user_id=user_id, source=a.ref, tasks=[nt("a1", 1, d(9)), nt("a2", 2, d(9)), nt("a4", 4, d(3))]))
    tasks = await tasks_of(user_id, a.ref)
    check(sorted(tasks) == ["a1", "a2", "a3", "a4"] and tasks["a1"].planned_date == d(0), "[不变量 1][不变量 5] placing again skips known items, adds new ones")

    await expect_code("task_order_violation", run(lambda db: sched.place_tasks(db, user_id=user_id, source=a.ref, tasks=[nt("a6", 6, d(9)), nt("a5", 5, d(0))])), "[不变量 4] place out of order")
    check(sorted(await tasks_of(user_id, a.ref)) == ["a1", "a2", "a3", "a4"], "refused batch placed nothing")

    await expect_code("task_not_found", run(lambda db: sched.move_tasks(db, user_id=user_id, source=a.ref, moves=[TaskMove(item_ref="nope", planned_date=d(4))])), "move an unknown item")
    await expect_code("task_order_violation", run(lambda db: sched.move_tasks(db, user_id=user_id, source=a.ref, moves=[TaskMove(item_ref="a3", planned_date=d(5)), TaskMove(item_ref="a2", planned_date=d(1))])), "[不变量 4] move breaking the order")
    check((await tasks_of(user_id, a.ref))["a3"].planned_date == d(2), "refused move batch moved nothing")
    await run(lambda db: sched.move_tasks(db, user_id=user_id, source=a.ref, moves=[TaskMove(item_ref="a3", planned_date=d(3))]))
    a3 = (await tasks_of(user_id, a.ref))["a3"]
    check(a3.planned_date == d(3) and a3.original_planned_date == d(2), "move changes the planned date, never the original")

    await expect_code("invalid_progress", run(lambda db: sched.record_progress(db, user_id=user_id, source=a.ref, item_ref="a1", progress=1.5)), "progress 1.5")
    for value in (0.5, 0.3):
        await run(lambda db, v=value: sched.record_progress(db, user_id=user_id, source=a.ref, item_ref="a1", progress=v))
    check((await tasks_of(user_id, a.ref))["a1"].progress == 0.5, "[不变量 5] progress only grows (0.5 then 0.3 -> 0.5)")
    await run(lambda db: sched.record_progress(db, user_id=user_id, source=a.ref, item_ref="a1", progress=1))
    first_done = (await tasks_of(user_id, a.ref))["a1"].completed_at
    await run(lambda db: sched.record_progress(db, user_id=user_id, source=a.ref, item_ref="a1", progress=1))
    check(first_done is not None and (await tasks_of(user_id, a.ref))["a1"].completed_at == first_done, "[不变量 5] completing twice changes nothing")
    await run(lambda db: sched.record_progress(db, user_id=user_id, source=a.ref, item_ref="nope", progress=1))
    check(len(await tasks_of(user_id, a.ref)) == 4, "progress for an unknown item does nothing")

    await expect_code("task_completed", run(lambda db: sched.move_tasks(db, user_id=user_id, source=a.ref, moves=[TaskMove(item_ref="a1", planned_date=d(4))])), "[不变量 2] move a completed task")
    await expect_code("task_completed", run(lambda db: sched.withdraw_tasks(db, user_id=user_id, source=a.ref, item_refs=["a1", "a2"])), "[不变量 2] withdraw a completed task by name")

    await expect_code("task_not_found", run(lambda db: sched.move_tasks(db, user_id=user_id, source=b.ref, moves=[TaskMove(item_ref="a2", planned_date=d(4))])), "[不变量 3] source B moves A's task")
    await run(lambda db: sched.withdraw_tasks(db, user_id=user_id, source=b.ref, item_refs=["a2"]))
    await run(lambda db: sched.record_progress(db, user_id=user_id, source=b.ref, item_ref="a2", progress=0.9))
    a2 = (await tasks_of(user_id, a.ref)).get("a2")
    check(a2 is not None and a2.progress == 0, "[不变量 3] source B can't withdraw or report progress on A's task")

    await run(lambda db: sched.withdraw_tasks(db, user_id=user_id, source=a.ref))
    check(sorted(await tasks_of(user_id, a.ref)) == ["a1"], "[不变量 2] withdrawing all leaves the completed task")

    async def refused(label: str, values: dict[str, Any]) -> None:
        row = {
            "id": uuid.uuid4(), "user_id": user_id, "source_kind": a.kind, "source_id": "s1", "item_ref": "x",
            "title": "x", "weight": 1, "planned_date": d(0), "original_planned_date": d(0),
            "overdue_policy": "replan_by_source", **values,
        }
        async with AsyncSessionLocal() as db:
            try:
                await db.execute(insert(ScheduleTask).values(row))
                check(False, f"{label}: database accepted it")
            except IntegrityError:
                check(True, f"{label}: database refuses")
            finally:
                await db.rollback()

    await refused("[不变量 2] progress 1 without completed_at", {"progress": 1})
    await refused("[不变量 1] second task for the same item", {"item_ref": "a1"})
    await refused("weight 0", {"weight": 0})
    async with AsyncSessionLocal() as db:
        columns = set((await db.execute(text("select column_name from information_schema.columns where table_name in ('schedule_tasks','schedule_overdue_records')"))).scalars())
    check(columns.isdisjoint({"status", "load", "is_overdue", "course_id", "lesson_id"}), "[不变量 6] nothing derived stored")


async def overdue_rules(user_id: uuid.UUID, a: FakeSource, b: FakeSource) -> None:
    await clear_tasks(user_id)
    await set_record(user_id, None)
    LOG.clear()
    await run(lambda db: sched.place_tasks(db, user_id=user_id, source=a.ref, tasks=[nt("a1", 1, d(0)), nt("a2", 2, d(1))]))
    await run(lambda db: sched.place_tasks(db, user_id=user_id, source=b.ref, tasks=[nt("b1", 1, d(2))]))

    today_list = await run(lambda db: sched.today_list(db, user_id=user_id, today=d(1)))
    check(LOG == [("a", "reconcile"), ("b", "reconcile"), ("a", "replan")], f"first query: reconcile every source, then replan the overdue one, in placement order ({LOG})")
    check(sorted(t.item_ref for t in today_list) == ["a1", "a2"] and all(t.status == "todo" for t in today_list), "today's list after processing holds only today's tasks")
    check(await record_of(user_id) == d(1), "processing record = today")
    check(len(a.seen_load) == 14 and a.seen_load[1].load == 2, "replan read the load through the public query without recursing")

    await run(lambda db: sched.today_list(db, user_id=user_id, today=d(1)))
    check(len(LOG) == 3, "[不变量 5] same day: no second processing")

    a.reports = {"a1": 1.0}
    await run(lambda db: sched.list_tasks(db, user_id=user_id, start=d(0), end=d(6), today=d(2)))
    tasks = await tasks_of(user_id, a.ref)
    check(tasks["a1"].completed_at is not None and tasks["a1"].planned_date == d(1), "[不变量 7] reconciled progress comes first: a1 completed, not moved")
    check(tasks["a2"].planned_date == d(2) and calls("a", "replan") == 2, "a2 (overdue) replanned to the new today")
    a.reports = {}

    b.fail_replan = True
    await run(lambda db: sched.today_list(db, user_id=user_id, today=d(3)))
    check((await tasks_of(user_id, b.ref))["b1"].planned_date == d(2), "failing replan of B rolled back its own moves")
    check((await tasks_of(user_id, a.ref))["a2"].planned_date == d(3), "A was replanned despite B failing")
    check(await record_of(user_id) == d(2), "a failed source leaves today unrecorded")
    replans_b = calls("b", "replan")
    await run(lambda db: sched.today_list(db, user_id=user_id, today=d(3)))
    check(calls("b", "replan") == replans_b + 1, "next query of the same day retries the failed source")
    b.fail_replan = False
    await run(lambda db: sched.today_list(db, user_id=user_id, today=d(3)))
    check((await tasks_of(user_id, b.ref))["b1"].planned_date == d(3) and await record_of(user_id) == d(3), "B succeeds on retry; day recorded")

    a.fail_reconcile = True
    replans_a = calls("a", "replan")
    await run(lambda db: sched.today_list(db, user_id=user_id, today=d(4)))
    check(calls("a", "replan") == replans_a, "a source whose reconcile failed is not replanned that day")
    check((await tasks_of(user_id, b.ref))["b1"].planned_date == d(4), "other sources are processed")
    check(await record_of(user_id) == d(3), "failed reconcile leaves today unrecorded")
    a.fail_reconcile = False
    await run(lambda db: sched.today_list(db, user_id=user_id, today=d(4)))
    check((await tasks_of(user_id, a.ref))["a2"].planned_date == d(4) and await record_of(user_id) == d(4), "A catches up once reconcile works")

    ghost = SourceRef(kind=f"smoke-unregistered-{uuid.uuid4().hex[:6]}", id="s1")
    await run(lambda db: sched.place_tasks(db, user_id=user_id, source=ghost, tasks=[nt("u1", 1, d(0))]))
    await run(lambda db: sched.today_list(db, user_id=user_id, today=d(5)))
    check(await record_of(user_id) == d(4), "an unregistered source kind counts as failure")
    check((await tasks_of(user_id, a.ref))["a2"].planned_date == d(5), "registered sources still processed")
    await run(lambda db: sched.withdraw_tasks(db, user_id=user_id, source=ghost))
    await run(lambda db: sched.today_list(db, user_id=user_id, today=d(5)))
    check(await record_of(user_id) == d(5), "once the unregistered tasks are gone the day is recorded")

    before_a, before_b = calls("a", "replan"), calls("b", "replan")
    await run(lambda db: sched.today_list(db, user_id=user_id, today=d(9)))
    check(calls("a", "replan") == before_a + 1 and calls("b", "replan") == before_b + 1, "days unopened: each source replanned once, from the opening day")
    check((await tasks_of(user_id, a.ref))["a2"].planned_date == d(9), "replanned from the opening day")

    await set_record(user_id, d(20))
    before = len(LOG)
    await run(lambda db: sched.today_list(db, user_id=user_id, today=d(10)))
    check(len(LOG) == before, "a record later than today counts as processed")
    await set_record(user_id, d(9))

    sched.register_source(a.kind, a)
    try:
        sched.register_source(a.kind, FakeSource("other"))
        check(False, "registering a different handler for a kind should fail")
    except ValueError:
        check(True, "same handler registers twice harmlessly; a different one for the kind is refused")


async def by_source(user_id: uuid.UUID, a: FakeSource, b: FakeSource) -> None:
    await clear_tasks(user_id)
    await set_record(user_id, None)
    LOG.clear()
    await run(lambda db: sched.place_tasks(db, user_id=user_id, source=a.ref, tasks=[nt("a1", 1, d(30)), nt("a2", 2, d(31)), nt("a3", 3, d(35))]))
    await run(lambda db: sched.place_tasks(db, user_id=user_id, source=b.ref, tasks=[nt("b1", 1, d(32))]))
    await run(lambda db: sched.record_progress(db, user_id=user_id, source=a.ref, item_ref="a1", progress=1))

    tasks = await run(lambda db: sched.list_tasks_by_source(db, user_id=user_id, source=a.ref, today=d(31)))
    check([t.item_ref for t in tasks] == ["a1", "a2", "a3"] and all(t.source == a.ref for t in tasks), "按来源查任务: only this source's tasks, the finished one included, by sequence")
    check([t.status for t in tasks] == ["done", "todo", "todo"], f"each with its status ({[t.status for t in tasks]})")
    check(LOG == [("a", "reconcile"), ("b", "reconcile")] and await record_of(user_id) == d(31), f"the first query of the day processes overdue first ({LOG})")
    await run(lambda db: sched.list_tasks_by_source(db, user_id=user_id, source=a.ref, today=d(31)))
    check(len(LOG) == 2, "a second query of the same day does not process again")

    tasks = await run(lambda db: sched.list_tasks_by_source(db, user_id=user_id, source=a.ref, today=d(33)))
    check(LOG[2:] == [("a", "reconcile"), ("b", "reconcile"), ("a", "replan"), ("b", "replan")], f"a later day: each overdue source replanned once ({LOG[2:]})")
    check([t.planned_date for t in tasks] == [d(30), d(33), d(35)] and [t.status for t in tasks] == ["done", "todo", "todo"], "the answer has the replanned day")
    check([t.planned_date for t in a.seen_by_source] == [d(30), d(33), d(35)], "a replan calling it does not recurse and reads the moves made so far")


async def locks(user_id: uuid.UUID, a: FakeSource) -> None:
    # A write waits for the holder, then runs.
    async with HolderSession() as holder:
        async with transaction(holder):
            await sched.lock_user_schedule(holder, user_id=user_id)
            task = asyncio.create_task(run(lambda db: sched.place_tasks(db, user_id=user_id, source=a.ref, tasks=[nt("a9", 9, d(40))])))
            await asyncio.sleep(1.5)
            check(not task.done(), "a schedule write waits while another session holds the user's schedule")
        await task
    check("a9" in await tasks_of(user_id, a.ref), "the waiting write ran after the holder committed")

    # A write gives up after the 5 s lock limit.
    async with HolderSession() as holder:
        async with transaction(holder):
            await sched.lock_user_schedule(holder, user_id=user_id)
            started = time.monotonic()
            await expect_code("resource_busy", run(lambda db: sched.record_progress(db, user_id=user_id, source=a.ref, item_ref="a9", progress=0.1)), "write past the lock limit")
            check(4.5 <= time.monotonic() - started < 15, f"write gave up after ~5 s ({time.monotonic() - started:.1f}s)")

    # A query waiting for processing holds no connection between attempts.
    await set_record(user_id, None)
    attempts_before = TRY_LOCKS
    async with HolderSession() as holder, AsyncSessionLocal() as waiter:
        async with transaction(holder):
            await sched.lock_user_schedule(holder, user_id=user_id)
            task = asyncio.create_task(sched.today_list(waiter, user_id=user_id, today=d(12)))
            samples: list[tuple[int, bool]] = []
            started = time.monotonic()
            while time.monotonic() - started < 4:
                samples.append((engine.sync_engine.pool.checkedout(), waiter.in_transaction()))
                await asyncio.sleep(0.02)
            check(not task.done(), "query keeps waiting while processing is held elsewhere")
        await task
    idle = [out for out, in_tx in samples if not in_tx]
    check(bool(idle) and all(out == 0 for out in idle), f"between attempts the waiting query holds 0 connections ({len(idle)} idle samples, max {max(o for o, _ in samples)} while reading)")
    print(f"     waiting query tried the lock {TRY_LOCKS - attempts_before} times")
    check(await record_of(user_id) == d(12), "after the holder let go the waiting query processed the day")

    # A query gives up after 15 s.
    await set_record(user_id, None)
    async with HolderSession() as holder:
        async with transaction(holder):
            await sched.lock_user_schedule(holder, user_id=user_id)
            started = time.monotonic()
            await expect_code("resource_busy", run(lambda db: sched.today_list(db, user_id=user_id, today=d(13))), "query past the 15 s wait")
            check(15 <= time.monotonic() - started < 25, f"query gave up after ~15 s ({time.monotonic() - started:.1f}s)")

    # Inside someone else's scope: no retry.
    async with HolderSession() as holder, AsyncSessionLocal() as waiter:
        async with transaction(holder):
            await sched.lock_user_schedule(holder, user_id=user_id)
            started = time.monotonic()
            try:
                async with transaction(waiter):
                    await sched.today_list(waiter, user_id=user_id, today=d(13))
                check(False, "nested query should not wait")
            except BusyError:
                check(time.monotonic() - started < 6, f"nested query -> resource_busy at once ({time.monotonic() - started:.1f}s)")

    # Already processed: no lock needed at all.
    await set_record(user_id, d(13))
    async with HolderSession() as holder:
        async with transaction(holder):
            await sched.lock_user_schedule(holder, user_id=user_id)
            started = time.monotonic()
            await run(lambda db: sched.today_list(db, user_id=user_id, today=d(13)))
            check(time.monotonic() - started < 5, f"processed day: query answers without touching the lock ({time.monotonic() - started:.1f}s)")


async def endpoints(user_id: uuid.UUID, a: FakeSource) -> None:
    await clear_tasks(user_id)
    await set_record(user_id, None)
    LOG.clear()
    today = await run(lambda db: local_today(db, user_id=user_id))
    await run(lambda db: sched.place_tasks(db, user_id=user_id, source=a.ref, tasks=[nt("x1", 1, today - timedelta(days=1)), nt("x2", 2, today)]))

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=user_id, email=None)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://smoke", timeout=60) as client:
            peak = 0
            done = False

            async def sample() -> None:
                nonlocal peak
                while not done:
                    peak = max(peak, engine.sync_engine.pool.checkedout())
                    await asyncio.sleep(0.02)

            sampler = asyncio.create_task(sample())
            statements, try_locks, started = STATEMENTS, TRY_LOCKS, time.monotonic()
            responses = await asyncio.gather(
                client.get("/api/v1/schedule/today"),
                client.get(f"/api/v1/schedule/tasks?start={today}&end={today + timedelta(days=6)}"),
                client.get(f"/api/v1/schedule/load?start={today}&end={today + timedelta(days=6)}"),
            )
            elapsed = time.monotonic() - started
            done = True
            await sampler
            check([r.status_code for r in responses] == [200, 200, 200], f"three first-of-the-day queries at once all succeed ({[r.status_code for r in responses]})")
            check(calls("a", "replan") == 1 and await record_of(user_id) == today, "overdue processed exactly once; record = today")
            today_items = sorted(t["itemRef"] for t in responses[0].json())
            check(today_items == ["x1", "x2"] and set(responses[0].json()[0]) >= {"id", "source", "itemRef", "plannedDate", "originalPlannedDate", "status"}, "GET today: both tasks, camelCase fields")
            load = responses[2].json()
            check(load["comfortLoad"] == 6 and load["days"][0]["load"] == 4 and len(load["days"]) == 7, "GET load: comfort load and per-day load")
            print(f"     three concurrent queries: {elapsed:.1f}s, {STATEMENTS - statements} statements, {TRY_LOCKS - try_locks} lock tries, peak {peak} pooled connections")

            statements, started = STATEMENTS, time.monotonic()
            response = await client.get("/api/v1/schedule/today")
            print(f"     a later query of the same day: {STATEMENTS - statements} statements, {time.monotonic() - started:.1f}s")
            check(response.status_code == 200, "GET today again: 200")
    finally:
        app.dependency_overrides.clear()


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user-id", required=True, type=uuid.UUID)
    user_id: uuid.UUID = parser.parse_args().user_id
    assert D0.weekday() == 0
    async with AsyncSessionLocal() as db:
        existing = (await db.execute(select(func.count()).select_from(ScheduleTask).where(ScheduleTask.user_id == user_id))).scalar_one()
    if existing or await record_of(user_id) is not None:
        print("refusing: this user already has schedule tasks or a processing record")
        return 2

    a, b = FakeSource("a"), FakeSource("b")
    sched.register_source(a.kind, a)
    sched.register_source(b.kind, b)
    started = time.monotonic()
    try:
        await ledger_actions(user_id, a, b)
        await overdue_rules(user_id, a, b)
        await by_source(user_id, a, b)
        await locks(user_id, a)
        await endpoints(user_id, a)
    finally:
        await clear_tasks(user_id)
        await set_record(user_id, None)
        await engine.dispose()
        await _holder_engine.dispose()
    print(f"\n{time.monotonic() - started:.1f}s total")
    if FAILURES:
        print(f"SMOKE FAILED: {len(FAILURES)}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
