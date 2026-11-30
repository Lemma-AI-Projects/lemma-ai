"""The course library handoff doc's computed samples, reproduced in Python."""

import uuid

from services.course_library import EdgeInput, KnowledgeMapInput, check_syllabus_with_map
from services.course_library.checks import knowledge_map_problems, syllabus_problems
from services.course_library.derived import lesson_weight, number_lessons
from services.course_library.guards import CourseState, verdict
from services.course_library.prerequisites import lesson_prerequisites
from tests.course_library.samples import edges, names, samples, syllabus


def _reorder(title: str, points: list[str]) -> list[str]:
    return ["位移公式", "面积表示位移", "速度位移关系"] if title == "位移与时间" else points


def _drop_slope(_title: str, points: list[str]) -> list[str]:
    return [p for p in points if p != "斜率"]


def _map_cases() -> dict[str, list[str]]:
    return {
        "ok": knowledge_map_problems(names(), edges()),
        "extra_reverse_edge": knowledge_map_problems(names(), [*edges(), ("v–t 图像", "速度公式")]),
        "extra_isolated_point": knowledge_map_problems([*names(), "打点计时器"], edges()),
    }


def _syllabus_cases() -> dict[str, list[str]]:
    return {
        "ok": syllabus_problems(syllabus(), names(), edges()),
        "missing_slope": syllabus_problems(syllabus(_drop_slope), names(), edges()),
        "swapped_in_lesson_6": syllabus_problems(syllabus(_reorder), names(), edges()),
    }


def test_map_checks_match_doc() -> None:
    assert _map_cases() == samples()["map_cases"]


def test_syllabus_checks_match_doc() -> None:
    assert _syllabus_cases() == samples()["syllabus_cases"]


def test_pure_syllabus_entry_gives_the_same_findings() -> None:
    """check_syllabus_with_map (no database) runs the same check as
    check_syllabus / write_syllabus against the stored map."""
    knowledge_map = KnowledgeMapInput(
        points=[f"  {name} " for name in names()],
        edges=[EdgeInput(before=a, after=b) for a, b in edges()],
    )
    pure = {
        "ok": check_syllabus_with_map(syllabus(), knowledge_map),
        "missing_slope": check_syllabus_with_map(syllabus(_drop_slope), knowledge_map),
        "swapped_in_lesson_6": check_syllabus_with_map(syllabus(_reorder), knowledge_map),
    }
    assert pure == _syllabus_cases() == samples()["syllabus_cases"]


def _reply(problems: list[str]) -> str:
    return "通过，写入" if not problems else f"拒绝：{'；'.join(problems)}"


def test_trial_replies_match_doc() -> None:
    computed = [*_map_cases().values(), *_syllabus_cases().values()]
    trials = samples()["trials"]
    for (_action, _given, expected), problems in zip(trials[:6], computed, strict=True):
        assert expected.startswith(_reply(problems))
    # 「确认之后再写一次」 -> 拒绝：这门课已经确认
    assert trials[6][2] == "拒绝：这门课已经确认"
    confirmed = CourseState(confirmed=True, deleted=False, has_map=True, has_syllabus=True)
    assert verdict("write_syllabus", confirmed).refuse == "course_confirmed"


def test_cycle_wording() -> None:
    assert samples()["map_cases"]["extra_reverse_edge"] == [
        "连线绕圈了：速度公式 → v–t 图像 → 速度公式"
    ]


def test_lesson_numbers_weights_and_prerequisites_match_doc() -> None:
    tree_input = syllabus()
    ids = [
        [[uuid.uuid4() for _ in unit.lessons] for unit in chapter.units]
        for chapter in tree_input.chapters
    ]
    numbers = number_lessons(ids)
    lessons = [
        (numbers[lid], lesson)
        for chapter, chapter_ids in zip(tree_input.chapters, ids)
        for unit, unit_ids in zip(chapter.units, chapter_ids)
        for lesson, lid in zip(unit.lessons, unit_ids)
    ]
    lesson_of = {point: number for number, lesson in lessons for point in lesson.points}
    computed = []
    for number, lesson in lessons:
        direct, every = lesson_prerequisites(lesson.points, edges(), map_order=names())
        computed.append(
            {
                "number": number,
                "title": lesson.title,
                "weight": lesson_weight(lesson.points),
                "points": lesson.points,
                "direct": [{"name": p, "lesson_number": lesson_of[p]} for p in direct],
                "all": every,
            }
        )
    assert computed == samples()["lessons"]


def test_counts_match_doc() -> None:
    tree_input = syllabus()
    counts = {
        "chapters": len(tree_input.chapters),
        "units": sum(len(c.units) for c in tree_input.chapters),
        "lessons": sum(len(u.lessons) for c in tree_input.chapters for u in c.units),
        "points": len(names()),
        "edges": len(edges()),
    }
    assert counts == samples()["counts"]
