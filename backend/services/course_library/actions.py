"""The six actions (六个动作) — the only way to change the course library —
plus 检查课表.

Every action:
- runs inside `transaction(db)` (core/transaction.py): standalone it commits,
  inside a larger scope it joins it; all or nothing either way;
- first locks the course row with an ownership-filtered SELECT ... FOR UPDATE
  (同一门课的写入一个一个来), waiting at most the shared lock limit
  (core.transaction.limit_lock_wait) — except create_course;
- refuses with CourseLibraryError and writes nothing when a check fails.

Rewrites delete the old rows with DELETE statements first (sent at once,
before any insert), so old and new rows never meet in one flush.

Lock order across modules: the course row lock is always taken before the
schedule lock; nothing here touches the schedule.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Exists, delete, exists, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.transaction import limit_lock_wait, transaction
from models.course import Course
from models.course_knowledge import CourseKnowledgeEdge, CourseKnowledgePoint
from models.course_syllabus import CourseChapter, CourseLesson, CourseUnit
from services.course_library.checks import (
    canonical_map,
    canonical_syllabus,
    knowledge_map_problems,
    syllabus_problems,
)
from services.course_library.errors import (
    COURSE_NOT_FOUND,
    KNOWLEDGE_MAP_INVALID,
    POINT_ID_COLLISION,
    SYLLABUS_INVALID,
    CourseLibraryError,
)
from services.course_library.guards import Action, CourseState, verdict
from services.course_library.point_ids import colliding_names, point_ids_for
from services.course_library.types import (
    CourseVolume,
    KnowledgeMapInput,
    QAPair,
    SyllabusInput,
)
from services.product_params import COURSE_LIBRARY

_VOLUMES = ("light", "medium", "deep")


@dataclass
class _Locked:
    course: Course
    state: CourseState
    # The action was already done; nothing to write.
    noop: bool = False


def _has_points() -> Exists:
    return exists().where(CourseKnowledgePoint.course_id == Course.id)


def _has_chapters() -> Exists:
    return exists().where(CourseChapter.course_id == Course.id)


async def _lock_owned_course(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID
) -> _Locked:
    """SELECT ... FOR UPDATE OF courses filtered by id AND user_id, read fresh
    (populate_existing), together with whether a map / syllabus exists.
    Raises course_not_found."""
    await limit_lock_wait(db)
    row = (
        await db.execute(
            select(Course, _has_points(), _has_chapters())
            .where(Course.id == course_id, Course.user_id == user_id)
            .with_for_update(of=Course)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    if row is None:
        raise CourseLibraryError(COURSE_NOT_FOUND)
    course, has_map, has_syllabus = row
    return _Locked(
        course=course,
        state=CourseState(
            confirmed=course.confirmed_at is not None,
            deleted=course.deleted_at is not None,
            has_map=bool(has_map),
            has_syllabus=bool(has_syllabus),
        ),
    )


async def _locked_for(
    db: AsyncSession, action: Action, *, user_id: uuid.UUID, course_id: uuid.UUID
) -> _Locked:
    """Lock and apply the guard: raises on refusal; `noop` set when the
    action was already done."""
    locked = await _lock_owned_course(db, user_id=user_id, course_id=course_id)
    result = verdict(action, locked.state)
    if result.refuse is not None:
        raise CourseLibraryError(result.refuse)
    locked.noop = result.noop
    return locked


async def _stored_map(
    db: AsyncSession, course_id: uuid.UUID
) -> tuple[list[str], list[tuple[str, str]], dict[str, str]]:
    """(names in map order, edges by name, name -> id) of the stored map.
    Edges are ordered by the map order of their ends — the same order 查知识地图
    returns — so the findings of a syllabus check come out in a fixed order."""
    points = (
        await db.execute(
            select(CourseKnowledgePoint.id, CourseKnowledgePoint.name)
            .where(CourseKnowledgePoint.course_id == course_id)
            .order_by(CourseKnowledgePoint.map_index)
        )
    ).all()
    name_of = {pid: name for pid, name in points}
    index_of = {pid: index for index, (pid, _) in enumerate(points)}
    edges = (
        await db.execute(
            select(CourseKnowledgeEdge.before_id, CourseKnowledgeEdge.after_id).where(
                CourseKnowledgeEdge.course_id == course_id
            )
        )
    ).all()
    ordered = sorted(edges, key=lambda edge: (index_of[edge[0]], index_of[edge[1]]))
    return (
        [name for _, name in points],
        [(name_of[a], name_of[b]) for a, b in ordered],
        {name: pid for pid, name in points},
    )


async def _delete_syllabus(db: AsyncSession, course_id: uuid.UUID) -> None:
    """Positions first (their FK has no ON DELETE action), then chapters —
    units and lessons follow by CASCADE."""
    await db.execute(
        update(CourseKnowledgePoint)
        .where(CourseKnowledgePoint.course_id == course_id)
        .values(lesson_id=None, order_index=None)
        .execution_options(synchronize_session=False)
    )
    await db.execute(delete(CourseChapter).where(CourseChapter.course_id == course_id))


async def create_course(
    db: AsyncSession, *, user_id: uuid.UUID, volume: CourseVolume, original_request: str
) -> uuid.UUID:
    """新建课程: one course row with a new id; qa pairs, name, confirmed_at and
    deleted_at empty. The request is stored verbatim. Returns the course id."""
    if volume not in _VOLUMES:
        raise ValueError(f"volume must be one of {_VOLUMES}")
    course = Course(id=uuid.uuid4(), user_id=user_id, volume=volume, original_request=original_request)
    async with transaction(db):
        db.add(course)
    return course.id


async def write_qa_pairs(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, qa_pairs: Sequence[QAPair]
) -> None:
    """写入问答对: replace the whole list. Refused once confirmed or deleted."""
    async with transaction(db):
        locked = await _locked_for(db, "write_qa_pairs", user_id=user_id, course_id=course_id)
        locked.course.qa_pairs_json = [pair.model_dump() for pair in qa_pairs]


async def write_knowledge_map(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    course_id: uuid.UUID,
    knowledge_map: KnowledgeMapInput,
) -> None:
    """写入知识地图: refused once confirmed or deleted, or when the map does
    not make sense (knowledge_map_invalid with problems) or two names hash to
    the same id (point_id_collision).

    Clears the course's points (edges follow by CASCADE), syllabus and name,
    then writes one row per point (id computed, map_index = given order, no
    position) and per edge (names turned into ids).
    """
    async with transaction(db):
        locked = await _locked_for(db, "write_knowledge_map", user_id=user_id, course_id=course_id)
        points, edges = canonical_map(knowledge_map)
        problems = knowledge_map_problems(points, edges)
        if problems:
            raise CourseLibraryError(KNOWLEDGE_MAP_INVALID, problems=problems)
        ids = point_ids_for(course_id, points, length=COURSE_LIBRARY.point_id_length)
        collisions = colliding_names(ids)
        if collisions:
            raise CourseLibraryError(POINT_ID_COLLISION, message=f"same id for {collisions}")

        await db.execute(delete(CourseKnowledgePoint).where(CourseKnowledgePoint.course_id == course_id))
        await db.execute(delete(CourseChapter).where(CourseChapter.course_id == course_id))
        locked.course.name = None
        await db.execute(
            insert(CourseKnowledgePoint).values(
                [
                    {"course_id": course_id, "id": ids[name], "name": name, "map_index": index}
                    for index, name in enumerate(points)
                ]
            )
        )
        if edges:
            await db.execute(
                insert(CourseKnowledgeEdge).values(
                    [
                        {"course_id": course_id, "before_id": ids[a], "after_id": ids[b]}
                        for a, b in edges
                    ]
                )
            )


async def _write_positions(
    db: AsyncSession, course_id: uuid.UUID, positions: list[dict[str, object]]
) -> None:
    """One executemany: (course_id, id) -> (lesson_id, order_index)."""
    await db.execute(update(CourseKnowledgePoint), positions)


async def write_syllabus(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, syllabus: SyllabusInput
) -> None:
    """写入课表: refused once confirmed or deleted, without a map
    (knowledge_map_missing), or when the syllabus does not make sense against
    the stored map (syllabus_invalid with problems).

    Clears positions, then chapters/units/lessons; writes the course name,
    one row per chapter, unit and lesson (new ids, order as given) and every
    point's position.
    """
    async with transaction(db):
        locked = await _locked_for(db, "write_syllabus", user_id=user_id, course_id=course_id)
        clean = canonical_syllabus(syllabus)
        names, edges, id_of = await _stored_map(db, course_id)
        problems = syllabus_problems(clean, names, edges)
        if problems:
            raise CourseLibraryError(SYLLABUS_INVALID, problems=problems)

        chapters: list[dict[str, object]] = []
        units: list[dict[str, object]] = []
        lessons: list[dict[str, object]] = []
        positions: list[dict[str, object]] = []
        for chapter_index, chapter in enumerate(clean.chapters, start=1):
            chapter_id = uuid.uuid4()
            chapters.append(
                {"id": chapter_id, "course_id": course_id, "order_index": chapter_index, "name": chapter.name}
            )
            for unit_index, unit in enumerate(chapter.units, start=1):
                unit_id = uuid.uuid4()
                units.append(
                    {
                        "id": unit_id,
                        "course_id": course_id,
                        "chapter_id": chapter_id,
                        "order_index": unit_index,
                        "name": unit.name,
                    }
                )
                for lesson_index, lesson in enumerate(unit.lessons, start=1):
                    lesson_id = uuid.uuid4()
                    lessons.append(
                        {
                            "id": lesson_id,
                            "course_id": course_id,
                            "unit_id": unit_id,
                            "order_index": lesson_index,
                            "title": lesson.title,
                            "goal": lesson.goal,
                        }
                    )
                    positions.extend(
                        {
                            "course_id": course_id,
                            "id": id_of[point],
                            "lesson_id": lesson_id,
                            "order_index": point_index,
                        }
                        for point_index, point in enumerate(lesson.points, start=1)
                    )

        await _delete_syllabus(db, course_id)
        locked.course.name = clean.name
        await db.execute(insert(CourseChapter).values(chapters))
        await db.execute(insert(CourseUnit).values(units))
        await db.execute(insert(CourseLesson).values(lessons))
        await _write_positions(db, course_id, positions)


async def confirm_course(db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID) -> None:
    """确认: confirmed_at = now. Needs a syllabus (syllabus_missing); confirming
    again changes nothing; refused once deleted."""
    async with transaction(db):
        locked = await _locked_for(db, "confirm", user_id=user_id, course_id=course_id)
        if not locked.noop:
            locked.course.confirmed_at = datetime.now(UTC)


async def delete_course(db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID) -> None:
    """删除课程: deleted_at = now, content kept. Deleting again changes nothing.

    Users delete through services/course_deletion.py, which also withdraws
    the course's schedule tasks in the same transaction.
    """
    async with transaction(db):
        locked = await _locked_for(db, "delete", user_id=user_id, course_id=course_id)
        if not locked.noop:
            locked.course.deleted_at = datetime.now(UTC)


async def check_syllabus(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, syllabus: SyllabusInput
) -> list[str]:
    """检查课表: findings for a syllabus against the course's stored map,
    exactly what write_syllabus would refuse with. Writes nothing. Raises
    course_not_found / knowledge_map_missing."""
    row = (
        await db.execute(
            select(Course.confirmed_at, Course.deleted_at, _has_points(), _has_chapters()).where(
                Course.id == course_id, Course.user_id == user_id
            )
        )
    ).one_or_none()
    if row is None:
        raise CourseLibraryError(COURSE_NOT_FOUND)
    confirmed_at, deleted_at, has_map, has_syllabus = row
    state = CourseState(
        confirmed=confirmed_at is not None,
        deleted=deleted_at is not None,
        has_map=bool(has_map),
        has_syllabus=bool(has_syllabus),
    )
    result = verdict("check_syllabus", state)
    if result.refuse is not None:
        raise CourseLibraryError(result.refuse)
    names, edges, _ = await _stored_map(db, course_id)
    return syllabus_problems(canonical_syllabus(syllabus), names, edges)
