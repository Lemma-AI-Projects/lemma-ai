"""The course library's eight invariants (永远成立的八条), one test each.

Code-kept parts are checked on the pure functions; database-kept parts on the
model metadata (no connection). scripts/smoke_course_library.py walks the
same numbers against the real database.
"""

import uuid

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint

from models.course import Course
from models.course_knowledge import CourseKnowledgeEdge, CourseKnowledgePoint
from models.course_syllabus import CourseChapter, CourseLesson, CourseUnit
from services.course_library.checks import knowledge_map_problems, syllabus_problems
from services.course_library.guards import CourseState, verdict
from services.course_library.point_ids import point_id
from tests.course_library.samples import edges, names, syllabus


def _constraints(model: type, kind: type) -> list:
    return [c for c in model.__table__.constraints if isinstance(c, kind)]


def _unique_column_sets(model: type) -> set[tuple[str, ...]]:
    return {tuple(col.name for col in c.columns) for c in _constraints(model, UniqueConstraint)}


def _fk_pairs(model: type) -> set[tuple[tuple[str, ...], str, tuple[str, ...]]]:
    return {
        (
            tuple(c.column_keys),
            c.elements[0].target_fullname.split(".")[0],
            tuple(e.target_fullname.split(".")[1] for e in c.elements),
        )
        for c in _constraints(model, ForeignKeyConstraint)
    }


def _checks(model: type) -> set[str]:
    return {str(c.sqltext) for c in _constraints(model, CheckConstraint)}


def test_1_ids_never_change() -> None:
    course = uuid.uuid4()
    assert point_id(course, "位移", length=8) == point_id(course, "位移", length=8)
    assert [c.name for c in CourseKnowledgePoint.__table__.primary_key.columns] == ["course_id", "id"]
    for model in (Course, CourseChapter, CourseUnit, CourseLesson):
        assert [c.name for c in model.__table__.primary_key.columns] == ["id"]


def test_2_point_names_present_and_unique() -> None:
    assert knowledge_map_problems(["甲", "", "甲"], []) == ["有一个知识点没有名称", "名称重复：「甲」"]
    assert ("course_id", "name") in _unique_column_sets(CourseKnowledgePoint)
    assert ("course_id", "map_index") in _unique_column_sets(CourseKnowledgePoint)
    assert "name <> ''" in _checks(CourseKnowledgePoint)
    assert CourseKnowledgePoint.__table__.c.name.nullable is False


def test_3_edges_inside_course_no_self_loop_no_repeat_no_cycle() -> None:
    assert knowledge_map_problems(["甲", "乙"], [("甲", "丙"), ("甲", "甲"), ("甲", "乙"), ("甲", "乙")]) == [
        "连线的一头不是这份地图里的知识点：甲 → 丙",
        "「甲」连到了自己",
        "连线重复：甲 → 乙",
    ]
    assert knowledge_map_problems(["甲", "乙"], [("甲", "乙"), ("乙", "甲")]) == ["连线绕圈了：甲 → 乙 → 甲"]
    fks = _fk_pairs(CourseKnowledgeEdge)
    assert (("course_id", "before_id"), "course_knowledge_points", ("course_id", "id")) in fks
    assert (("course_id", "after_id"), "course_knowledge_points", ("course_id", "id")) in fks
    assert "before_id <> after_id" in _checks(CourseKnowledgeEdge)
    assert [c.name for c in CourseKnowledgeEdge.__table__.primary_key.columns] == [
        "course_id",
        "before_id",
        "after_id",
    ]


def test_4_every_point_in_exactly_one_lesson() -> None:
    missing = syllabus(lambda _t, points: [p for p in points if p != "斜率"])
    assert "「斜率」没有位置" in syllabus_problems(missing, names(), edges())
    doubled = syllabus(lambda t, points: [*points, "质点"] if t == "自由落体" else points)
    assert "「质点」有 2 个位置" in syllabus_problems(doubled, names(), edges())
    # The position is a single (lesson_id, order_index) on the point row, kept
    # inside the same course by a composite FK.
    assert {"lesson_id", "order_index"} <= set(CourseKnowledgePoint.__table__.c.keys())
    assert ("lesson_id", "order_index") in _unique_column_sets(CourseKnowledgePoint)
    assert (("course_id", "lesson_id"), "course_lessons", ("course_id", "id")) in _fk_pairs(
        CourseKnowledgePoint
    )
    assert "(lesson_id is null) = (order_index is null)" in _checks(CourseKnowledgePoint)


def test_5_syllabus_order_respects_edges() -> None:
    swapped = syllabus(
        lambda t, points: ["位移公式", "面积表示位移", "速度位移关系"] if t == "位移与时间" else points
    )
    assert syllabus_problems(swapped, names(), edges()) == ["「面积表示位移」应该排在「位移公式」前面"]


def test_6_no_empty_or_nameless_chapter_unit_lesson() -> None:
    sample = syllabus()
    chapter = sample.chapters[0]
    emptied = sample.model_copy(
        update={
            "name": "",
            "chapters": [
                chapter.model_copy(update={"name": "", "units": []}),
                *sample.chapters[1:],
            ],
        }
    )
    problems = syllabus_problems(emptied, names(), edges())
    assert problems[:3] == ["课程没有名称", "有一个章节没有名称", "章节「」是空的"]
    assert "name <> ''" in _checks(CourseChapter)
    assert "name <> ''" in _checks(CourseUnit)
    assert {"title <> ''", "goal <> ''"} <= _checks(CourseLesson)
    # Parents stay inside the same course.
    assert (("course_id", "chapter_id"), "course_chapters", ("course_id", "id")) in _fk_pairs(CourseUnit)
    assert (("course_id", "unit_id"), "course_units", ("course_id", "id")) in _fk_pairs(CourseLesson)


def test_7_content_frozen_after_confirm() -> None:
    confirmed = CourseState(confirmed=True, deleted=False, has_map=True, has_syllabus=True)
    for action in ("write_qa_pairs", "write_knowledge_map", "write_syllabus"):
        assert verdict(action, confirmed).refuse == "course_confirmed"
    assert verdict("confirm", confirmed).noop
    assert verdict("delete", confirmed).refuse is None


def test_8_nothing_derived_or_foreign_is_stored() -> None:
    forbidden = {
        "status", "number", "lesson_number", "weight", "prerequisites",
        "progress", "planned_date", "mastery", "lesson_plan", "task_id",
    }
    for model in (Course, CourseKnowledgePoint, CourseKnowledgeEdge, CourseChapter, CourseUnit, CourseLesson):
        assert forbidden.isdisjoint(model.__table__.c.keys()), model.__tablename__
