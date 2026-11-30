"""Course scheduling smoke on the real database: the scheduler's six steps
over the course library and the schedule, the handoff docs' Xiao Lin
samples, deletion (also concurrent with placement) and DELETE /courses.

Run (from backend/), with a profile that has no schedule tasks and no
processing record yet (the script refuses otherwise):
    uv run python scripts/smoke_course_scheduling.py --user-id <profile uuid>

Uses fake "today"s in 2030. Every course, task and processing record it
creates is removed at the end.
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
from sqlalchemy import delete, event, func, select, text

from core.database import AsyncSessionLocal, engine
from core.errors import BusinessError
from core.security import CurrentUser, get_current_user
from core.transaction import transaction
from main import app
from models.course import Course
from models.schedule_overdue_record import ScheduleOverdueRecord
from models.schedule_task import ScheduleTask
from services import course_deletion, course_library, course_scheduling, schedule
from services.schedule import ItemProgress, NewTask, SourceRef, TaskMove
from services.schedule_sources import register_schedule_sources
from tests.course_library.samples import edges as lin_edges
from tests.course_library.samples import names as lin_names
from tests.course_library.samples import syllabus as lin_syllabus
from tests.course_scheduling.samples import samples as scheduling_samples

FAILURES: list[str] = []
STATEMENTS = 0
BASE = date(2030, 1, 7)  # a Monday: day 0 of the docs


def check(condition: bool, label: str) -> None:
    print(("PASS " if condition else "FAIL ") + label)
    if not condition:
        FAILURES.append(label)


@event.listens_for(engine.sync_engine, "before_cursor_execute")
def _count(*_args: Any) -> None:
    global STATEMENTS
    STATEMENTS += 1


async def measured(label: str, coro: Awaitable[Any]) -> Any:
    before, started = STATEMENTS, time.monotonic()
    result = await coro
    print(f"     {label}: {STATEMENTS - before} statements, {time.monotonic() - started:.2f}s")
    return result


def d(offset: int) -> date:
    return BASE + timedelta(days=offset)


def offsets(days: list[date]) -> list[int]:
    return [(day - BASE).days for day in days]


async def expect_code(code: str, coro: Awaitable[Any], label: str) -> None:
    try:
        await coro
    except BusinessError as error:
        check(error.code == code, f"{label} -> {code} (got {error.code})")
        return
    check(False, f"{label} -> {code} (nothing raised)")


class MathSource:
    """The docs' fictional maths course as a plain schedule source."""

    kind = f"smoke-math-{uuid.uuid4().hex[:6]}"
    ref = SourceRef(kind=kind, id="math")

    async def reconcile_progress(self, db: Any, *, user_id: uuid.UUID, source_id: str) -> list[ItemProgress]:
        return []

    async def replan(self, db: Any, *, user_id: uuid.UUID, source_id: str, today: date) -> None:
        unfinished = [t for t in await schedule.list_source_tasks(db, user_id=user_id, source=self.ref) if t.completed_at is None]
        await schedule.move_tasks(
            db, user_id=user_id, source=self.ref,
            moves=[TaskMove(item_ref=t.item_ref, planned_date=today) for t in unfinished if t.planned_date < today],
        )


async def build_course(user_id: uuid.UUID, *, small: bool, confirm: bool = True) -> uuid.UUID:
    async with AsyncSessionLocal() as db:
        course_id = await course_library.create_course(db, user_id=user_id, volume="medium", original_request="smoke")
        if small:
            km = course_library.KnowledgeMapInput(points=["点甲"], edges=[])
            syllabus = course_library.SyllabusInput(
                name="小课",
                chapters=[course_library.ChapterInput(name="章", units=[course_library.UnitInput(name="单元", lessons=[course_library.LessonInput(title="课", goal="目标", points=["点甲"])])])],
            )
        else:
            km = course_library.KnowledgeMapInput(
                points=lin_names(), edges=[course_library.EdgeInput(before=a, after=b) for a, b in lin_edges()]
            )
            syllabus = lin_syllabus()
        await course_library.write_knowledge_map(db, user_id=user_id, course_id=course_id, knowledge_map=km)
        await course_library.write_syllabus(db, user_id=user_id, course_id=course_id, syllabus=syllabus)
        if confirm:
            await course_library.confirm_course(db, user_id=user_id, course_id=course_id)
    return course_id


WORKDAYS = course_scheduling.PlanInput(study_weekdays=[0, 1, 2, 3, 4], period="one_month")


async def course_tasks(user_id: uuid.UUID, course_id: uuid.UUID) -> list[Any]:
    async with AsyncSessionLocal() as db:
        return await schedule.list_source_tasks(
            db, user_id=user_id, source=SourceRef(kind=course_scheduling.COURSE_SOURCE_KIND, id=str(course_id))
        )


async def xiao_lin(user_id: uuid.UUID, created: list[uuid.UUID]) -> None:
    expected = scheduling_samples()
    lin_id = await build_course(user_id, small=False, confirm=False)
    created.append(lin_id)
    async with AsyncSessionLocal() as db:
        await measured("save_plan", course_scheduling.save_plan(db, user_id=user_id, course_id=lin_id, plan=course_scheduling.PlanInput(study_weekdays=[0, 1, 2, 3, 4], period="two_weeks")))
        await course_scheduling.save_plan(db, user_id=user_id, course_id=lin_id, plan=WORKDAYS)
        plan = await course_scheduling.get_plan(db, user_id=user_id, course_id=lin_id)
        check(plan is not None and plan.period == "one_month" and plan.start_date is None and plan.end_date is None, "1 存排期计划: replaced before placement; start and end empty")

        await expect_code("course_not_confirmed", course_scheduling.place_into_schedule(db, user_id=user_id, course_id=lin_id, today=d(0)), "排进日程 before confirm")
        placed = await course_scheduling.placed_lessons(db, user_id=user_id, course_id=lin_id, today=d(0))
        check(placed == [] and await course_tasks(user_id, lin_id) == [], "2 before placement: 查已排的日子 is empty, no task")
        await course_library.confirm_course(db, user_id=user_id, course_id=lin_id)

        math_days = sorted(int(k) for k in expected["math_load"])
        await schedule.place_tasks(
            db, user_id=user_id, source=MathSource.ref,
            tasks=[NewTask(item_ref=f"math-{i}", title=f"数学第 {i} 课", weight=3, sequence=i, planned_date=d(day)) for i, day in enumerate(math_days, start=1)],
        )

        await measured("place_into_schedule", course_scheduling.place_into_schedule(db, user_id=user_id, course_id=lin_id, today=d(0)))
    tasks = await course_tasks(user_id, lin_id)
    async with AsyncSessionLocal() as db:
        tree = await course_library.get_syllabus(db, user_id=user_id, course_id=lin_id)
        plan = await course_scheduling.get_plan(db, user_id=user_id, course_id=lin_id)
    assert tree is not None and plan is not None
    lessons = [l for c in tree.chapters for u in c.units for l in u.lessons]
    check(
        [t.item_ref for t in tasks] == [str(l.id) for l in lessons]
        and [t.sequence for t in tasks] == list(range(1, 8))
        and [t.weight for t in tasks] == expected["weights"]
        and offsets([t.planned_date for t in tasks]) == expected["with_math_one_month"]["days"],
        f"3 排进日程: 7 tasks (lesson ids, order, weights, dates) as in the doc ({offsets([t.planned_date for t in tasks])})",
    )
    check(tasks[1].title == f"{tree.name} · 第 2 课 速度与图像" and all(t.overdue_policy == "replan_by_source" for t in tasks), "task titles and overdue policy")
    check(plan.start_date == d(0) and plan.end_date == d(29), "plan start = placement day, end = start + 29")
    async with AsyncSessionLocal() as db:
        placed = await measured("placed_lessons", course_scheduling.placed_lessons(db, user_id=user_id, course_id=lin_id, today=d(0)))
    check(
        [p.lesson_id for p in placed] == [l.id for l in lessons]
        and [p.number for p in placed] == list(range(1, 8))
        and [p.planned_date for p in placed] == [t.planned_date for t in tasks]
        and all(p.status == "todo" for p in placed),
        "查已排的日子: the 7 lessons with the tasks' days, all todo",
    )

    async with AsyncSessionLocal() as db:
        await course_scheduling.place_into_schedule(db, user_id=user_id, course_id=lin_id, today=d(1))
        await expect_code("plan_locked", course_scheduling.save_plan(db, user_id=user_id, course_id=lin_id, plan=WORKDAYS), "存排期计划 after placement")
    check([t.planned_date for t in await course_tasks(user_id, lin_id)] == [t.planned_date for t in tasks], "排进日程 twice changes nothing")

    # 「日程系统」的周六: physics lesson 1 and maths 1-2 done, physics lesson 2 missed.
    lin_source = SourceRef(kind=course_scheduling.COURSE_SOURCE_KIND, id=str(lin_id))
    async with AsyncSessionLocal() as db:
        await schedule.record_progress(db, user_id=user_id, source=lin_source, item_ref=tasks[0].item_ref, progress=1)
        for item in ("math-1", "math-2"):
            await schedule.record_progress(db, user_id=user_id, source=MathSource.ref, item_ref=item, progress=1)
        await measured("today_list with overdue processing (course replan)", schedule.today_list(db, user_id=user_id, today=d(5)))
    after = await course_tasks(user_id, lin_id)
    relevel = next(c for c in expected["relevel"] if c["key"] == "戊")
    check(
        offsets([t.planned_date for t in after]) == [0, *relevel["days"]],
        f"4 重排 on Saturday: only lesson 2 moves, to next Monday ({offsets([t.planned_date for t in after])})",
    )
    async with AsyncSessionLocal() as db:
        math_days_after = [t.planned_date for t in await schedule.list_source_tasks(db, user_id=user_id, source=MathSource.ref)]
        placed = await course_scheduling.placed_lessons(db, user_id=user_id, course_id=lin_id, today=d(5))
    check(offsets(math_days_after) == math_days, "maths tasks untouched")
    check(
        [p.planned_date for p in placed] == [t.planned_date for t in after]
        and placed[0].status == "done"
        and placed[1].planned_date == d(7),
        f"查已排的日子 on Saturday: lesson 1 done, lesson 2 on next Monday ({[(p.number, offsets([p.planned_date])[0], p.status) for p in placed[:2]]})",
    )

    async with AsyncSessionLocal() as db:
        await measured("delete_course (with withdraw)", course_deletion.delete_course(db, user_id=user_id, course_id=lin_id))
        plan = await course_scheduling.get_plan(db, user_id=user_id, course_id=lin_id)
    left = await course_tasks(user_id, lin_id)
    check([t.item_ref for t in left] == [tasks[0].item_ref], "6 撤走: deleting the course withdrew every unfinished task, the done one stays")
    check(plan is not None, "the schedule plan stays")


async def no_plan(user_id: uuid.UUID, created: list[uuid.UUID]) -> None:
    course_id = await build_course(user_id, small=True)
    created.append(course_id)
    async with AsyncSessionLocal() as db:
        check(await course_scheduling.placed_lessons(db, user_id=user_id, course_id=course_id, today=d(5)) == [], "no plan: 查已排的日子 is empty")
        await course_scheduling.place_into_schedule(db, user_id=user_id, course_id=course_id, today=d(5))
    check(await course_tasks(user_id, course_id) == [], "no plan: 排进日程 does nothing")


async def concurrent_deletion(user_id: uuid.UUID, created: list[uuid.UUID]) -> None:
    first, second = await build_course(user_id, small=True), await build_course(user_id, small=True)
    created += [first, second]
    async with AsyncSessionLocal() as db:
        for course_id in (first, second):
            await course_scheduling.save_plan(db, user_id=user_id, course_id=course_id, plan=WORKDAYS)

    # Placement takes the schedule lock first; the deletion waits for it.
    async with AsyncSessionLocal() as placer, AsyncSessionLocal() as deleter:
        async with transaction(placer):
            await schedule.lock_user_schedule(placer, user_id=user_id)
            await course_scheduling.place_into_schedule(placer, user_id=user_id, course_id=first, today=d(5))
            deletion = asyncio.create_task(course_deletion.delete_course(deleter, user_id=user_id, course_id=first))
            await asyncio.sleep(1.5)
            check(not deletion.done(), "placement first: the deletion waits for the schedule lock")
        await deletion
    unfinished = [t for t in await course_tasks(user_id, first) if t.completed_at is None]
    check(unfinished == [], "placement first: the deletion withdrew what was just placed")

    # The deletion takes the schedule lock first; placement then sees deleted_at.
    async with AsyncSessionLocal() as placer, AsyncSessionLocal() as deleter:
        async with transaction(deleter):
            await course_deletion.delete_course(deleter, user_id=user_id, course_id=second)
            placement = asyncio.create_task(course_scheduling.place_into_schedule(placer, user_id=user_id, course_id=second, today=d(5)))
            await asyncio.sleep(1.5)
            check(not placement.done(), "deletion first: the placement waits for the schedule lock")
        try:
            await placement
            check(False, "deletion first: placement should refuse")
        except BusinessError as error:
            check(error.code == "course_deleted", f"deletion first: placement refuses with course_deleted (got {error.code})")
    check(await course_tasks(user_id, second) == [], "deletion first: no task placed")


async def delete_endpoint(user_id: uuid.UUID, created: list[uuid.UUID]) -> None:
    course_id = await build_course(user_id, small=True)
    created.append(course_id)
    async with AsyncSessionLocal() as db:
        await course_scheduling.save_plan(db, user_id=user_id, course_id=course_id, plan=WORKDAYS)
        await course_scheduling.place_into_schedule(db, user_id=user_id, course_id=course_id, today=d(5))
    check(len(await course_tasks(user_id, course_id)) == 1, "a placed course has its task")
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=user_id, email=None)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://smoke", timeout=60) as client:
            response = await client.delete(f"/api/v1/courses/{course_id}")
            check(response.status_code == 204, f"DELETE course: 204 ({response.status_code})")
            check(await course_tasks(user_id, course_id) == [], "DELETE withdrew the course's tasks")
            check((await client.delete(f"/api/v1/courses/{course_id}")).status_code == 204, "DELETE again: 204")
            check((await client.get(f"/api/v1/courses/{course_id}/syllabus")).status_code == 404, "deleted course reads 404")
            response = await client.delete(f"/api/v1/courses/{uuid.uuid4()}")
            check(response.status_code == 404 and response.json()["detail"] == "course_not_found", "DELETE unknown course: 404")
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=uuid.uuid4(), email=None)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://smoke") as client:
            check((await client.delete(f"/api/v1/courses/{created[0]}")).status_code == 404, "DELETE someone else's course: 404")
    finally:
        app.dependency_overrides.clear()


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user-id", required=True, type=uuid.UUID)
    user_id: uuid.UUID = parser.parse_args().user_id
    assert BASE.weekday() == 0
    async with AsyncSessionLocal() as db:
        existing = (await db.execute(select(func.count()).select_from(ScheduleTask).where(ScheduleTask.user_id == user_id))).scalar_one()
        record = (await db.execute(select(ScheduleOverdueRecord).where(ScheduleOverdueRecord.user_id == user_id))).first()
    if existing or record is not None:
        print("refusing: this user already has schedule tasks or a processing record")
        return 2

    register_schedule_sources()
    register_schedule_sources()
    check(True, "registering the schedule sources twice in one process is harmless")
    schedule.register_source(MathSource.kind, MathSource())

    created: list[uuid.UUID] = []
    started = time.monotonic()
    try:
        await xiao_lin(user_id, created)
        await no_plan(user_id, created)
        await concurrent_deletion(user_id, created)
        await delete_endpoint(user_id, created)
        async with AsyncSessionLocal() as db:
            orphans = (
                await db.execute(
                    text(
                        "select count(*) from schedule_tasks t left join courses c on c.id::text = t.source_id "
                        "where t.user_id = :u and t.source_kind = 'course' and t.completed_at is null "
                        "and (c.id is null or c.deleted_at is not null)"
                    ),
                    {"u": user_id},
                )
            ).scalar_one()
        check(orphans == 0, f"no unfinished task of a deleted or missing course is left ({orphans})")
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(ScheduleTask).where(ScheduleTask.user_id == user_id))
            await db.execute(delete(ScheduleOverdueRecord).where(ScheduleOverdueRecord.user_id == user_id))
            await db.execute(delete(Course).where(Course.id.in_(created)))
            await db.commit()
        await engine.dispose()
    print(f"\n{time.monotonic() - started:.1f}s total")
    if FAILURES:
        print(f"SMOKE FAILED: {len(FAILURES)}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
