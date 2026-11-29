"""The five queries (五个查询). Read only.

Every query filters by course id AND user_id: "not yours" and "not there"
both return None. Deleted courses are still found by id (删除之后按编号还查得到)
unless the caller passes include_deleted=False, as user-facing endpoints do.
Status, lesson numbers, weights and prerequisites are computed here from the
stored rows.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.course import Course
from models.course_knowledge import CourseKnowledgeEdge, CourseKnowledgePoint
from models.course_syllabus import CourseChapter, CourseLesson, CourseUnit
from services.course_library.derived import course_status, lesson_weight, number_lessons
from services.course_library.prerequisites import (
    all_prerequisites,
    direct_prerequisites,
    lesson_prerequisites,
)
from services.course_library.types import (
    CourseCounts,
    CourseInfo,
    KnowledgeEdge,
    KnowledgeMap,
    KnowledgePoint,
    LessonDetail,
    NodeRef,
    PrerequisitePoint,
    Prerequisites,
    QAPair,
    Syllabus,
    SyllabusChapter,
    SyllabusLesson,
    SyllabusUnit,
)


def _count(model: type, column: object) -> object:
    return select(func.count()).select_from(model).where(column == Course.id).scalar_subquery()


_COUNTS = (
    _count(CourseChapter, CourseChapter.course_id),
    _count(CourseUnit, CourseUnit.course_id),
    _count(CourseLesson, CourseLesson.course_id),
    _count(CourseKnowledgePoint, CourseKnowledgePoint.course_id),
    _count(CourseKnowledgeEdge, CourseKnowledgeEdge.course_id),
)


def _info(course: Course, counts: tuple[int, int, int, int, int]) -> CourseInfo:
    chapters, units, lessons, points, edges = counts
    return CourseInfo(
        id=course.id,
        user_id=course.user_id,
        name=course.name,
        volume=course.volume,  # type: ignore[arg-type]
        original_request=course.original_request,
        qa_pairs=(
            [QAPair.model_validate(pair) for pair in course.qa_pairs_json]
            if course.qa_pairs_json is not None
            else None
        ),
        status=course_status(course.confirmed_at),
        confirmed_at=course.confirmed_at,
        deleted_at=course.deleted_at,
        counts=CourseCounts(chapters=chapters, units=units, lessons=lessons, points=points, edges=edges),
    )


@dataclass(frozen=True)
class _Found:
    name: str | None  # None before a syllabus


async def _find_course(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, include_deleted: bool
) -> _Found | None:
    """None when not found, not the caller's, or deleted and not included."""
    row = (
        await db.execute(
            select(Course.name, Course.deleted_at).where(
                Course.id == course_id, Course.user_id == user_id
            )
        )
    ).one_or_none()
    if row is None or (row.deleted_at is not None and not include_deleted):
        return None
    return _Found(name=row.name)


async def get_course(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID
) -> CourseInfo | None:
    """查课程(课程编号). Deleted courses are still returned (deleted_at set).
    Always read fresh (populate_existing): callers check confirmed / deleted
    after taking a lock, and the session may hold an older copy."""
    row = (
        await db.execute(
            select(Course, *_COUNTS)
            .where(Course.id == course_id, Course.user_id == user_id)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    return None if row is None else _info(row[0], tuple(row[1:]))


async def list_courses(
    db: AsyncSession, *, user_id: uuid.UUID, limit: int = 50, offset: int = 0
) -> list[CourseInfo]:
    """查用户的课程: newest first, without deleted courses."""
    rows = (
        await db.execute(
            select(Course, *_COUNTS)
            .where(Course.user_id == user_id, Course.deleted_at.is_(None))
            .order_by(Course.updated_at.desc())
            .limit(limit)
            .offset(offset)
            .execution_options(populate_existing=True)
        )
    ).all()
    return [_info(row[0], tuple(row[1:])) for row in rows]


@dataclass
class _Tree:
    syllabus: Syllabus
    lessons: list[tuple[SyllabusChapter, SyllabusUnit, SyllabusLesson]]


async def _load_tree(db: AsyncSession, course_id: uuid.UUID, name: str | None) -> _Tree:
    rows = (
        await db.execute(
            select(
                CourseChapter.id,
                CourseChapter.name,
                CourseUnit.id,
                CourseUnit.name,
                CourseLesson.id,
                CourseLesson.title,
                CourseLesson.goal,
            )
            .select_from(CourseChapter)
            .join(
                CourseUnit,
                and_(
                    CourseUnit.course_id == CourseChapter.course_id,
                    CourseUnit.chapter_id == CourseChapter.id,
                ),
            )
            .join(
                CourseLesson,
                and_(
                    CourseLesson.course_id == CourseUnit.course_id,
                    CourseLesson.unit_id == CourseUnit.id,
                ),
            )
            .where(CourseChapter.course_id == course_id)
            .order_by(CourseChapter.order_index, CourseUnit.order_index, CourseLesson.order_index)
        )
    ).all()
    placed = (
        await db.execute(
            select(CourseKnowledgePoint.lesson_id, CourseKnowledgePoint.id, CourseKnowledgePoint.name)
            .where(
                CourseKnowledgePoint.course_id == course_id,
                CourseKnowledgePoint.lesson_id.is_not(None),
            )
            .order_by(CourseKnowledgePoint.lesson_id, CourseKnowledgePoint.order_index)
        )
    ).all()
    points_of: dict[uuid.UUID, list[KnowledgePoint]] = {}
    for lesson_id, point_id, point_name in placed:
        points_of.setdefault(lesson_id, []).append(KnowledgePoint(id=point_id, name=point_name))

    tree: dict[uuid.UUID, tuple[str, dict[uuid.UUID, tuple[str, list[tuple]]]]] = {}
    for chapter_id, chapter_name, unit_id, unit_name, lesson_id, title, goal in rows:
        units = tree.setdefault(chapter_id, (chapter_name, {}))[1]
        units.setdefault(unit_id, (unit_name, []))[1].append((lesson_id, title, goal))
    numbers = number_lessons(
        [[[lesson[0] for lesson in lessons] for _, lessons in units.values()] for _, units in tree.values()]
    )

    chapters: list[SyllabusChapter] = []
    flat: list[tuple[SyllabusChapter, SyllabusUnit, SyllabusLesson]] = []
    for chapter_id, (chapter_name, units) in tree.items():
        chapter = SyllabusChapter(id=chapter_id, name=chapter_name, units=[])
        for unit_id, (unit_name, lessons) in units.items():
            unit = SyllabusUnit(id=unit_id, name=unit_name, lessons=[])
            for lesson_id, title, goal in lessons:
                points = points_of.get(lesson_id, [])
                lesson = SyllabusLesson(
                    id=lesson_id,
                    number=numbers[lesson_id],
                    title=title,
                    goal=goal,
                    weight=lesson_weight(points),
                    points=points,
                )
                unit.lessons.append(lesson)
                flat.append((chapter, unit, lesson))
            chapter.units.append(unit)
        chapters.append(chapter)
    return _Tree(syllabus=Syllabus(name=name, chapters=chapters), lessons=flat)


async def get_syllabus(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    course_id: uuid.UUID,
    include_deleted: bool = True,
) -> Syllabus | None:
    """查课表: the whole tree, each lesson with its number, weight and points.
    A course without a syllabus yet gives name None and no chapters."""
    found = await _find_course(db, user_id=user_id, course_id=course_id, include_deleted=include_deleted)
    if found is None:
        return None
    return (await _load_tree(db, course_id, found.name)).syllabus


async def _load_map(
    db: AsyncSession, course_id: uuid.UUID
) -> tuple[list[tuple[str, str, uuid.UUID | None]], list[tuple[str, str]]]:
    """Points (id, name, lesson_id) by map_index; edges (before, after) by the
    map_index of their ends."""
    points = (
        await db.execute(
            select(CourseKnowledgePoint.id, CourseKnowledgePoint.name, CourseKnowledgePoint.lesson_id)
            .where(CourseKnowledgePoint.course_id == course_id)
            .order_by(CourseKnowledgePoint.map_index)
        )
    ).all()
    index_of = {point_id: index for index, (point_id, _, _) in enumerate(points)}
    edges = (
        await db.execute(
            select(CourseKnowledgeEdge.before_id, CourseKnowledgeEdge.after_id).where(
                CourseKnowledgeEdge.course_id == course_id
            )
        )
    ).all()
    ordered = sorted(((a, b) for a, b in edges), key=lambda e: (index_of[e[0]], index_of[e[1]]))
    return [(p[0], p[1], p[2]) for p in points], ordered


async def get_knowledge_map(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    course_id: uuid.UUID,
    include_deleted: bool = True,
) -> KnowledgeMap | None:
    """查知识地图: points (id, name) in map order and edges (ids) ordered by
    the map order of their ends. A course without a map yet gives empty
    lists."""
    found = await _find_course(db, user_id=user_id, course_id=course_id, include_deleted=include_deleted)
    if found is None:
        return None
    points, edges = await _load_map(db, course_id)
    return KnowledgeMap(
        points=[KnowledgePoint(id=pid, name=name) for pid, name, _ in points],
        edges=[KnowledgeEdge(before=a, after=b) for a, b in edges],
    )


async def get_lesson(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, lesson_id: uuid.UUID
) -> LessonDetail | None:
    """查一节课: also None when the lesson is not in this course."""
    found = await _find_course(db, user_id=user_id, course_id=course_id, include_deleted=True)
    if found is None:
        return None
    flat = (await _load_tree(db, course_id, found.name)).lessons
    for index, (chapter, unit, lesson) in enumerate(flat):
        if lesson.id != lesson_id:
            continue
        return LessonDetail(
            id=lesson.id,
            number=lesson.number,
            title=lesson.title,
            goal=lesson.goal,
            weight=lesson.weight,
            chapter=NodeRef(id=chapter.id, name=chapter.name),
            unit=NodeRef(id=unit.id, name=unit.name),
            points=lesson.points,
            previous_lesson_id=flat[index - 1][2].id if index > 0 else None,
            next_lesson_id=flat[index + 1][2].id if index + 1 < len(flat) else None,
        )
    return None


async def get_prerequisites(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    course_id: uuid.UUID,
    point_id: str | None = None,
    lesson_id: uuid.UUID | None = None,
) -> Prerequisites | None:
    """查前置 of one point or one lesson (exactly one of the two must be given;
    ValueError otherwise). None when the course, point or lesson is not found."""
    if (point_id is None) == (lesson_id is None):
        raise ValueError("give exactly one of point_id / lesson_id")
    found = await _find_course(db, user_id=user_id, course_id=course_id, include_deleted=True)
    if found is None:
        return None
    points, edges = await _load_map(db, course_id)
    info = {pid: (name, lesson) for pid, name, lesson in points}
    order = [pid for pid, _, _ in points]

    if point_id is not None:
        if point_id not in info:
            return None
        direct = direct_prerequisites(point_id, edges)
        every = all_prerequisites(point_id, edges)
        direct = [p for p in order if p in direct]
        every = [p for p in order if p in every]
    else:
        lesson_points = [pid for pid, (_, lesson) in info.items() if lesson == lesson_id]
        if not lesson_points:
            return None
        direct, every = lesson_prerequisites(lesson_points, edges, map_order=order)

    def refs(ids: list[str]) -> list[PrerequisitePoint]:
        return [PrerequisitePoint(id=p, name=info[p][0], lesson_id=info[p][1]) for p in ids]

    return Prerequisites(direct=refs(direct), all=refs(every))
