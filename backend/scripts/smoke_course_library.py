"""Course library smoke on the real database: the six actions, the five
queries, the two read endpoints, locking and the database-kept invariants.

Run (from backend/):
    uv run python scripts/smoke_course_library.py --user-id <profile uuid>

Builds Xiao Lin's physics course from the handoff doc samples and a scratch
course, checks every refusal, the locks (two sessions, one waiting) and the
constraints the database keeps. Every course it creates is hard-deleted at
the end, which also exercises the whole-course CASCADE with positions set.
Lines tagged [不变量 N] map to the handoff doc's invariants.
"""

import argparse
import asyncio
import sys
import time
import uuid
from collections.abc import Awaitable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, event, insert, select, text
from sqlalchemy.exc import IntegrityError

from core.database import AsyncSessionLocal, engine
from core.errors import BusinessError, BusyError
from core.security import CurrentUser, get_current_user
from core.transaction import lock_in_transaction, transaction
from main import app
from models.course import Course
from models.course_knowledge import CourseKnowledgeEdge, CourseKnowledgePoint
from models.course_syllabus import CourseChapter, CourseUnit
from services import course_library as lib
from tests.course_library.samples import edges, names, samples, syllabus

FAILURES: list[str] = []
STATEMENTS = 0


def check(condition: bool, label: str) -> None:
    print(("PASS " if condition else "FAIL ") + label)
    if not condition:
        FAILURES.append(label)


@event.listens_for(engine.sync_engine, "before_cursor_execute")
def _count_statement(*_args: Any) -> None:
    global STATEMENTS
    STATEMENTS += 1


async def measured(label: str, coro: Awaitable[Any]) -> Any:
    before, started = STATEMENTS, time.monotonic()
    result = await coro
    print(f"     {label}: {STATEMENTS - before} statements, {time.monotonic() - started:.2f}s")
    return result


async def expect_code(code: str, coro: Awaitable[Any], label: str) -> BusinessError | None:
    try:
        await coro
    except BusinessError as error:
        check(error.code == code, f"{label} -> {code} (got {error.code})")
        return error
    check(False, f"{label} -> {code} (nothing raised)")
    return None


def km(point_names: list[str], pairs: list[tuple[str, str]]) -> lib.KnowledgeMapInput:
    return lib.KnowledgeMapInput(
        points=point_names, edges=[lib.EdgeInput(before=a, after=b) for a, b in pairs]
    )


def reorder(title: str, points: list[str]) -> list[str]:
    return ["位移公式", "面积表示位移", "速度位移关系"] if title == "位移与时间" else points


async def snapshot(user_id: uuid.UUID, course_id: uuid.UUID) -> tuple:
    async with AsyncSessionLocal() as db:
        info = await lib.get_course(db, user_id=user_id, course_id=course_id)
        tree = await lib.get_syllabus(db, user_id=user_id, course_id=course_id)
        kmap = await lib.get_knowledge_map(db, user_id=user_id, course_id=course_id)
    assert info is not None and tree is not None and kmap is not None
    return (
        info.name, info.qa_pairs, info.confirmed_at, info.deleted_at, info.counts,
        tree.model_dump(), kmap.model_dump(),
    )


async def build_lin(user_id: uuid.UUID) -> uuid.UUID:
    async with AsyncSessionLocal() as db:
        course_id = await measured(
            "create_course",
            lib.create_course(db, user_id=user_id, volume="medium", original_request="开学前想预习高一物理必修一，基础还行"),
        )
        await measured(
            "write_qa_pairs",
            lib.write_qa_pairs(
                db, user_id=user_id, course_id=course_id,
                qa_pairs=[lib.QAPair(question="学习主题", answer="高中物理"), lib.QAPair(question="学习范围", answer="必修第一册")],
            ),
        )
        check(lib.check_knowledge_map(km(names(), edges())) == [], "check_knowledge_map passes on Xiao Lin's map")
        await measured("write_knowledge_map", lib.write_knowledge_map(db, user_id=user_id, course_id=course_id, knowledge_map=km(names(), edges())))
        found = await measured("check_syllabus", lib.check_syllabus(db, user_id=user_id, course_id=course_id, syllabus=syllabus()))
        check(found == [], "check_syllabus passes on Xiao Lin's syllabus")
        await measured("write_syllabus", lib.write_syllabus(db, user_id=user_id, course_id=course_id, syllabus=syllabus()))
        await measured("confirm_course", lib.confirm_course(db, user_id=user_id, course_id=course_id))
    return course_id


async def verify_lin(user_id: uuid.UUID, course_id: uuid.UUID) -> None:
    expected = samples()
    async with AsyncSessionLocal() as db:
        info = await measured("get_course", lib.get_course(db, user_id=user_id, course_id=course_id))
        tree = await measured("get_syllabus", lib.get_syllabus(db, user_id=user_id, course_id=course_id))
        kmap = await measured("get_knowledge_map", lib.get_knowledge_map(db, user_id=user_id, course_id=course_id))
        assert info is not None and tree is not None and kmap is not None
        check(info.status == "confirmed" and info.confirmed_at is not None, "course is confirmed")
        check(info.name == expected["syllabus"]["name"], "course name written with the syllabus")
        check(info.counts.model_dump() == expected["counts"], f"counts match the doc ({info.counts.model_dump()})")
        check(info.qa_pairs is not None and len(info.qa_pairs) == 2, "qa pairs stored")

        lessons = [lesson for chapter in tree.chapters for unit in chapter.units for lesson in unit.lessons]
        check(
            [(l.number, l.title, l.weight, [p.name for p in l.points]) for l in lessons]
            == [(l["number"], l["title"], l["weight"], l["points"]) for l in expected["lessons"]],
            "syllabus: lesson numbers, titles, weights and points match the doc",
        )
        check([p.name for p in kmap.points] == names(), "knowledge map lists points in map order")
        name_of = {p.id: p.name for p in kmap.points}
        index = {n: i for i, n in enumerate(names())}
        check(
            [(name_of[e.before], name_of[e.after]) for e in kmap.edges]
            == sorted(edges(), key=lambda e: (index[e[0]], index[e[1]])),
            "knowledge map lists edges by the map order of their ends",
        )
        check(
            len({p.id for p in kmap.points}) == 16 and all(len(p.id) == 8 for p in kmap.points),
            "[不变量 1] 16 distinct 8-digit point ids",
        )

        number_of = {l.id: l.number for l in lessons}
        prerequisites_ok = True
        for lesson, wanted in zip(lessons, expected["lessons"]):
            pre = await lib.get_prerequisites(db, user_id=user_id, course_id=course_id, lesson_id=lesson.id)
            assert pre is not None
            got = {
                "direct": [{"name": p.name, "lesson_number": number_of[p.lesson_id]} for p in pre.direct],
                "all": [p.name for p in pre.all],
            }
            prerequisites_ok &= got == {"direct": wanted["direct"], "all": wanted["all"]}
        check(prerequisites_ok, "lesson prerequisites (direct and all) match the doc for all 7 lessons")
        point = next(p for p in kmap.points if p.name == "位移")
        pre = await lib.get_prerequisites(db, user_id=user_id, course_id=course_id, point_id=point.id)
        check(
            pre is not None and [p.name for p in pre.direct] == ["质点", "参考系"] and [p.name for p in pre.all] == ["质点", "参考系"],
            "point prerequisites of 位移",
        )

        third = await lib.get_lesson(db, user_id=user_id, course_id=course_id, lesson_id=lessons[2].id)
        check(
            third is not None and third.number == 3 and third.chapter.name == "运动的描述"
            and third.previous_lesson_id == lessons[1].id and third.next_lesson_id == lessons[3].id
            and [p.name for p in third.points] == ["质点", "参考系", "位移"],
            "get_lesson: number, chapter, neighbours and ordered points of lesson 3",
        )
        listed = await lib.list_courses(db, user_id=user_id)
        check(any(c.id == course_id for c in listed), "list_courses includes the course")

        bad_map = await lib.check_syllabus(
            db, user_id=user_id, course_id=course_id, syllabus=syllabus(reorder)
        )
        check(bad_map == expected["syllabus_cases"]["swapped_in_lesson_6"], "[不变量 5] check_syllabus finds the swapped lesson 6")


async def refusals(user_id: uuid.UUID, lin_id: uuid.UUID, scratch_id: uuid.UUID) -> None:
    expected = samples()
    async with AsyncSessionLocal() as db:
        before = await snapshot(user_id, scratch_id)
        error = await expect_code(
            "knowledge_map_invalid",
            lib.write_knowledge_map(db, user_id=user_id, course_id=scratch_id, knowledge_map=km(names(), [*edges(), ("v–t 图像", "速度公式")])),
            "write_knowledge_map with a cycle",
        )
        check(error is not None and error.problems == expected["map_cases"]["extra_reverse_edge"], "[不变量 3] refusal carries the doc's problems verbatim")
        await expect_code("knowledge_map_missing", lib.write_syllabus(db, user_id=user_id, course_id=scratch_id, syllabus=syllabus()), "write_syllabus without a map")
        await expect_code("syllabus_missing", lib.confirm_course(db, user_id=user_id, course_id=scratch_id), "confirm without a syllabus")
        check(await snapshot(user_id, scratch_id) == before, "refusals left the scratch course unchanged")

        before = await snapshot(user_id, lin_id)
        for action, coro in [
            ("write_qa_pairs", lib.write_qa_pairs(db, user_id=user_id, course_id=lin_id, qa_pairs=[])),
            ("write_knowledge_map", lib.write_knowledge_map(db, user_id=user_id, course_id=lin_id, knowledge_map=km(names(), edges()))),
            ("write_syllabus", lib.write_syllabus(db, user_id=user_id, course_id=lin_id, syllabus=syllabus())),
        ]:
            await expect_code("course_confirmed", coro, f"[不变量 7] {action} after confirm")
        await lib.confirm_course(db, user_id=user_id, course_id=lin_id)
        check(await snapshot(user_id, lin_id) == before, "[不变量 7] confirmed course unchanged; confirming again is harmless")

        stranger = uuid.uuid4()
        check(await lib.get_course(db, user_id=stranger, course_id=lin_id) is None, "stranger: get_course is None")
        check(await lib.get_syllabus(db, user_id=stranger, course_id=lin_id) is None, "stranger: get_syllabus is None")
        await expect_code("course_not_found", lib.write_qa_pairs(db, user_id=stranger, course_id=lin_id, qa_pairs=[]), "stranger: write")
        await expect_code("course_not_found", lib.delete_course(db, user_id=stranger, course_id=lin_id), "stranger: delete")


async def rewrites(user_id: uuid.UUID, scratch_id: uuid.UUID) -> None:
    async with AsyncSessionLocal() as db:
        await lib.write_knowledge_map(db, user_id=user_id, course_id=scratch_id, knowledge_map=km(names(), edges()))
        await lib.write_syllabus(db, user_id=user_id, course_id=scratch_id, syllabus=syllabus())
        first = await lib.get_knowledge_map(db, user_id=user_id, course_id=scratch_id)
        renamed = [("重力加速度 g" if n == "重力加速度" else n) for n in names()]
        renamed_edges = [(a, "重力加速度 g" if b == "重力加速度" else b) for a, b in edges()]
        await lib.write_knowledge_map(db, user_id=user_id, course_id=scratch_id, knowledge_map=km(renamed, renamed_edges))
        second = await lib.get_knowledge_map(db, user_id=user_id, course_id=scratch_id)
        info = await lib.get_course(db, user_id=user_id, course_id=scratch_id)
        tree = await lib.get_syllabus(db, user_id=user_id, course_id=scratch_id)
    assert first is not None and second is not None and info is not None and tree is not None
    old = {p.name: p.id for p in first.points}
    new = {p.name: p.id for p in second.points}
    check(all(new[n] == old[n] for n in names() if n != "重力加速度"), "[不变量 1] unchanged names keep their ids after a map rewrite")
    check(new["重力加速度 g"] != old["重力加速度"], "a renamed point gets a new id")
    check(info.name is None and tree.chapters == [] and info.counts.lessons == 0, "map rewrite cleared the syllabus and the course name")

    # A failure after the first step of a larger scope leaves nothing behind.
    async with AsyncSessionLocal() as db:
        await lib.write_syllabus(db, user_id=user_id, course_id=scratch_id, syllabus=syllabus(lambda t, p: ["重力加速度 g" if x == "重力加速度" else x for x in p]))
    before = await snapshot(user_id, scratch_id)
    async with AsyncSessionLocal() as db:
        try:
            async with transaction(db):
                await lib.write_knowledge_map(db, user_id=user_id, course_id=scratch_id, knowledge_map=km(names(), edges()))
                await lib.write_syllabus(db, user_id=user_id, course_id=scratch_id, syllabus=syllabus(reorder))
        except BusinessError as error:
            check(error.code == "syllabus_invalid", "second step failed (syllabus_invalid)")
    check(await snapshot(user_id, scratch_id) == before, "a scope failing after the map was rewritten left map and syllabus as before")


async def locks(user_id: uuid.UUID, course_id: uuid.UUID) -> None:
    # Two sessions writing the same course are serialised.
    async with AsyncSessionLocal() as holder, AsyncSessionLocal() as waiter:
        async with transaction(holder):
            await lib.write_qa_pairs(holder, user_id=user_id, course_id=course_id, qa_pairs=[lib.QAPair(question="a", answer="1")])
            task = asyncio.create_task(
                lib.write_qa_pairs(waiter, user_id=user_id, course_id=course_id, qa_pairs=[lib.QAPair(question="b", answer="2")])
            )
            await asyncio.sleep(1.5)
            check(not task.done(), "second writer waits while the first holds the course row")
        await task
        info = await lib.get_course(waiter, user_id=user_id, course_id=course_id)
        check(info is not None and info.qa_pairs == [lib.QAPair(question="b", answer="2")], "second writer ran after the first committed")

    # The second writer gives up after the lock limit with resource_busy.
    async with AsyncSessionLocal() as holder, AsyncSessionLocal() as waiter:
        async with transaction(holder):
            await lib.write_qa_pairs(holder, user_id=user_id, course_id=course_id, qa_pairs=[])
            started = time.monotonic()
            await expect_code("resource_busy", lib.write_qa_pairs(waiter, user_id=user_id, course_id=course_id, qa_pairs=[]), "same-course writer past the lock limit")
            waited = time.monotonic() - started
            check(4.5 <= waited < 15, f"gave up after the 5s lock limit, not the 30s statement timeout ({waited:.1f}s)")

    # Advisory lock: a second taker times out with resource_busy.
    key = f"smoke:{uuid.uuid4()}"
    async with AsyncSessionLocal() as holder, AsyncSessionLocal() as waiter:
        async with transaction(holder):
            await lock_in_transaction(holder, key)
            started = time.monotonic()
            try:
                async with transaction(waiter):
                    await lock_in_transaction(waiter, key)
                check(False, "advisory lock: second taker should time out")
            except BusyError:
                check(4.5 <= time.monotonic() - started < 15, f"advisory lock: second taker gets resource_busy after ~5s ({time.monotonic() - started:.1f}s)")

    # lock_timeout set by the advisory lock also bounds a later row-lock wait.
    async with AsyncSessionLocal() as holder, AsyncSessionLocal() as waiter:
        async with transaction(holder):
            await lib.write_qa_pairs(holder, user_id=user_id, course_id=course_id, qa_pairs=[])
            started = time.monotonic()
            try:
                async with transaction(waiter):
                    await lock_in_transaction(waiter, f"smoke:{uuid.uuid4()}")
                    await waiter.execute(select(Course.id).where(Course.id == course_id).with_for_update())
                check(False, "row lock after advisory lock should time out")
            except BusyError:
                check(4.5 <= time.monotonic() - started < 15, f"row-lock wait after an advisory lock -> resource_busy ({time.monotonic() - started:.1f}s)")


async def expect_integrity(label: str, statement: Any) -> None:
    async with AsyncSessionLocal() as db:
        try:
            await db.execute(statement)
            check(False, f"{label}: database accepted it")
        except IntegrityError:
            check(True, f"{label}: database refuses")
        finally:
            await db.rollback()


async def database_invariants(user_id: uuid.UUID, lin_id: uuid.UUID, scratch_id: uuid.UUID) -> None:
    async with AsyncSessionLocal() as db:
        lin_lesson, lin_chapter = (
            await db.execute(
                text(
                    "select l.id, u.chapter_id from course_lessons l join course_units u on u.id = l.unit_id "
                    "where l.course_id = :c limit 1"
                ),
                {"c": lin_id},
            )
        ).one()
        point_id = (
            await db.execute(select(CourseKnowledgePoint.id).where(CourseKnowledgePoint.course_id == lin_id).limit(1))
        ).scalar_one()
    await expect_integrity(
        "[不变量 2] duplicate point name in one course",
        insert(CourseKnowledgePoint).values(course_id=lin_id, id="ffffffff", name="位移", map_index=99),
    )
    await expect_integrity(
        "[不变量 2] empty point name",
        insert(CourseKnowledgePoint).values(course_id=lin_id, id="fffffffe", name="", map_index=98),
    )
    await expect_integrity(
        "[不变量 3] edge to itself",
        insert(CourseKnowledgeEdge).values(course_id=lin_id, before_id=point_id, after_id=point_id),
    )
    await expect_integrity(
        "[不变量 3] edge to a point of another course",
        insert(CourseKnowledgeEdge).values(course_id=scratch_id, before_id=point_id, after_id="00000000"),
    )
    await expect_integrity(
        "[不变量 4] point placed into another course's lesson",
        insert(CourseKnowledgePoint).values(course_id=scratch_id, id="fffffffd", name="越界", map_index=97, lesson_id=lin_lesson, order_index=1),
    )
    await expect_integrity(
        "[不变量 6] unit hung under another course's chapter",
        insert(CourseUnit).values(id=uuid.uuid4(), course_id=scratch_id, chapter_id=lin_chapter, order_index=1, name="越界"),
    )
    await expect_integrity(
        "[不变量 6] chapter without a name",
        insert(CourseChapter).values(id=uuid.uuid4(), course_id=scratch_id, order_index=9, name=""),
    )
    async with AsyncSessionLocal() as db:
        columns = set(
            (
                await db.execute(
                    text(
                        "select column_name from information_schema.columns where table_name in "
                        "('courses','course_chapters','course_units','course_lessons','course_knowledge_points','course_knowledge_edges')"
                    )
                )
            ).scalars()
        )
    check(columns.isdisjoint({"status", "number", "weight", "progress", "planned_date", "mastery"}), "[不变量 8] no derived or foreign columns in the database")


async def endpoints(user_id: uuid.UUID, lin_id: uuid.UUID, empty_id: uuid.UUID, deleted_id: uuid.UUID) -> None:
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=user_id, email=None)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://smoke") as client:
            response = await client.get(f"/api/v1/courses/{lin_id}/syllabus")
            body = response.json()
            first = body["chapters"][0]["units"][0]["lessons"][0] if response.status_code == 200 else {}
            check(
                response.status_code == 200 and body["name"] == samples()["syllabus"]["name"]
                and set(first) == {"id", "number", "title", "goal", "weight", "points"},
                "GET syllabus: 200, camelCase lesson fields",
            )
            response = await client.get(f"/api/v1/courses/{lin_id}/knowledge-map")
            check(response.status_code == 200 and len(response.json()["points"]) == 16 and set(response.json()["edges"][0]) == {"before", "after"}, "GET knowledge-map: 200, 16 points")
            response = await client.get(f"/api/v1/courses/{empty_id}/syllabus")
            check(response.status_code == 200 and response.json() == {"name": None, "chapters": []}, "GET syllabus of a course without one: 200 empty")
            response = await client.get(f"/api/v1/courses/{empty_id}/knowledge-map")
            check(response.status_code == 200 and response.json() == {"points": [], "edges": []}, "GET knowledge-map of a course without one: 200 empty")
            for tail in ("syllabus", "knowledge-map"):
                response = await client.get(f"/api/v1/courses/{deleted_id}/{tail}")
                check(response.status_code == 404 and response.json()["detail"] == "course_not_found", f"GET {tail} of a deleted course: 404")
                response = await client.get(f"/api/v1/courses/{uuid.uuid4()}/{tail}")
                check(response.status_code == 404, f"GET {tail} of an unknown course: 404")
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=uuid.uuid4(), email=None)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://smoke") as client:
            response = await client.get(f"/api/v1/courses/{lin_id}/syllabus")
            check(response.status_code == 404, "GET syllabus of someone else's course: 404")
    finally:
        app.dependency_overrides.clear()


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user-id", required=True, type=uuid.UUID)
    args = parser.parse_args()
    user_id: uuid.UUID = args.user_id
    created: list[uuid.UUID] = []
    started = time.monotonic()
    try:
        lin_id = await build_lin(user_id)
        created.append(lin_id)
        await verify_lin(user_id, lin_id)

        async with AsyncSessionLocal() as db:
            scratch_id = await lib.create_course(db, user_id=user_id, volume="light", original_request="scratch")
            empty_id = await lib.create_course(db, user_id=user_id, volume="deep", original_request="empty")
            deleted_id = await lib.create_course(db, user_id=user_id, volume="light", original_request="to delete")
        created += [scratch_id, empty_id, deleted_id]

        await refusals(user_id, lin_id, scratch_id)
        await rewrites(user_id, scratch_id)
        await locks(user_id, scratch_id)
        await database_invariants(user_id, lin_id, scratch_id)

        async with AsyncSessionLocal() as db:
            await lib.delete_course(db, user_id=user_id, course_id=deleted_id)
            await lib.delete_course(db, user_id=user_id, course_id=deleted_id)
            info = await lib.get_course(db, user_id=user_id, course_id=deleted_id)
            check(info is not None and info.deleted_at is not None, "deleted course still found by id; deleting twice is harmless")
            check(all(c.id != deleted_id for c in await lib.list_courses(db, user_id=user_id)), "deleted course left the user's list")
            await expect_code("course_deleted", lib.write_qa_pairs(db, user_id=user_id, course_id=deleted_id, qa_pairs=[]), "write after delete")
            await expect_code("course_deleted", lib.confirm_course(db, user_id=user_id, course_id=deleted_id), "confirm after delete")

        await endpoints(user_id, lin_id, empty_id, deleted_id)
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(Course).where(Course.id.in_(created)))
            await db.commit()
            left = (
                await db.execute(
                    text(
                        "select (select count(*) from courses where id = any(:ids)) + "
                        "(select count(*) from course_knowledge_points where course_id = any(:ids)) + "
                        "(select count(*) from course_lessons where course_id = any(:ids))"
                    ),
                    {"ids": created},
                )
            ).scalar_one()
        check(left == 0, "hard-deleting the courses cascaded through lessons and placed points")
        await engine.dispose()
    print(f"\n{time.monotonic() - started:.1f}s total")
    if FAILURES:
        print(f"SMOKE FAILED: {len(FAILURES)}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
