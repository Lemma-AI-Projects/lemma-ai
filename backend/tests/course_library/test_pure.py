"""Point ids, canonical names and the action guards."""

import uuid

import pytest

from services.course_library import EdgeInput, KnowledgeMapInput
from services.course_library.checks import (
    canonical_syllabus,
    check_knowledge_map,
    find_cycle,
)
from services.course_library.guards import CourseState, verdict
from services.course_library.point_ids import (
    canonical_point_name,
    colliding_names,
    point_id,
    point_ids_for,
)
from tests.course_library.samples import syllabus

COURSE = uuid.UUID("00000000-0000-0000-0000-000000000001")


def test_point_id_is_stable_hex_of_requested_length() -> None:
    first = point_id(COURSE, "位移", length=8)
    assert first == point_id(COURSE, "  位移 ", length=8)
    assert len(first) == 8 and int(first, 16) >= 0
    assert point_id(COURSE, "位移", length=12).startswith(first)
    assert point_id(uuid.uuid4(), "位移", length=8) != first


def test_collisions_are_reported_in_groups() -> None:
    assert colliding_names(point_ids_for(COURSE, ["甲", "乙"], length=8)) == []
    # length 1 = 16 possible ids: 20 names must collide somewhere.
    groups = colliding_names(point_ids_for(COURSE, [f"点{i}" for i in range(20)], length=1))
    assert groups and all(len(group) > 1 for group in groups)


def test_canonical_forms() -> None:
    assert canonical_point_name("  斜率\n") == "斜率"
    messy = syllabus(lambda _t, points: [f" {p} " for p in points])
    clean = canonical_syllabus(messy)
    assert clean.chapters[0].units[0].lessons[0].points == ["一次函数图像", "斜率"]
    blank = canonical_syllabus(messy.model_copy(update={"name": "   "}))
    assert blank.name == ""


def test_check_knowledge_map_strips_names() -> None:
    km = KnowledgeMapInput(points=["甲", " 乙 "], edges=[EdgeInput(before="甲 ", after="乙")])
    assert check_knowledge_map(km) == []
    km = KnowledgeMapInput(points=["甲", "  "], edges=[EdgeInput(before="甲", after="甲")])
    assert check_knowledge_map(km) == ["有一个知识点没有名称", "「甲」连到了自己"]


def test_empty_map_is_refused() -> None:
    assert check_knowledge_map(KnowledgeMapInput(points=[], edges=[])) == ["知识地图里没有知识点"]
    assert check_knowledge_map(KnowledgeMapInput(points=["  "], edges=[])) == ["有一个知识点没有名称"]
    assert check_knowledge_map(
        KnowledgeMapInput(points=[], edges=[EdgeInput(before="甲", after="乙")])
    ) == ["知识地图里没有知识点", "连线的一头不是这份地图里的知识点：甲 → 乙"]


def test_empty_names_and_self_loops_add_no_spurious_cycle() -> None:
    """The handoff doc's code also reported 连线绕圈了 here (an empty cycle
    for an empty name, 甲 → 甲 for a self-loop); fixed by decision."""
    assert check_knowledge_map(KnowledgeMapInput(points=["甲", "", "甲"], edges=[])) == [
        "有一个知识点没有名称",
        "名称重复：「甲」",
    ]
    assert check_knowledge_map(
        KnowledgeMapInput(points=["甲"], edges=[EdgeInput(before="甲", after="甲")])
    ) == ["「甲」连到了自己"]
    # A real cycle next to an empty name is still found.
    km = KnowledgeMapInput(
        points=["", "甲", "乙"],
        edges=[EdgeInput(before="甲", after="乙"), EdgeInput(before="乙", after="甲")],
    )
    assert check_knowledge_map(km) == ["有一个知识点没有名称", "连线绕圈了：甲 → 乙 → 甲"]


def test_find_cycle() -> None:
    assert find_cycle(["a", "b", "c"], [("a", "b"), ("b", "c")]) is None
    assert find_cycle(["a", "b", "c"], [("a", "b"), ("b", "c"), ("c", "a")]) == ["a", "b", "c", "a"]


def _state(**changes: bool) -> CourseState:
    base = {"confirmed": False, "deleted": False, "has_map": True, "has_syllabus": True}
    return CourseState(**{**base, **changes})


@pytest.mark.parametrize(
    ("action", "state", "refuse", "noop"),
    [
        ("write_qa_pairs", _state(), None, False),
        ("write_qa_pairs", _state(confirmed=True), "course_confirmed", False),
        ("write_knowledge_map", _state(deleted=True), "course_deleted", False),
        ("write_knowledge_map", _state(confirmed=True, deleted=True), "course_deleted", False),
        ("write_syllabus", _state(has_map=False), "knowledge_map_missing", False),
        ("write_syllabus", _state(confirmed=True, has_map=False), "course_confirmed", False),
        ("confirm", _state(has_syllabus=False), "syllabus_missing", False),
        ("confirm", _state(confirmed=True), None, True),
        ("confirm", _state(deleted=True), "course_deleted", False),
        ("delete", _state(confirmed=True), None, False),
        ("delete", _state(deleted=True), None, True),
        ("check_syllabus", _state(has_map=False), "knowledge_map_missing", False),
        ("check_syllabus", _state(confirmed=True), None, False),
    ],
)
def test_guards(action, state: CourseState, refuse: str | None, noop: bool) -> None:  # noqa: ANN001
    result = verdict(action, state)
    assert (result.refuse, result.noop) == (refuse, noop)
