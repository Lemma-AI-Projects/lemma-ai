"""过目 and 修改, the pure parts: the fixed questionnaires and how an answer is
read, two versions compared, the outline the course chat is told, and the
check a revision must pass. On the handoff doc's map and syllabus."""

import pytest

from services.course_builder import review
from services.course_builder.types import DrawOutput, MapEdge, ReviseOutput, SyllabusOutput
from services.course_library import EdgeInput, KnowledgeMapInput
from services.product_params import COURSE_BUILDER
from tests.course_builder import samples as s
from services.course_builder.syllabus_checks import to_syllabus_input

MEDIUM = COURSE_BUILDER.volume_point_ranges["medium"]
MAX_LESSONS = COURSE_BUILDER.max_lessons_per_unit
MAP = s.knowledge_map("checked")
SYLLABUS = to_syllabus_input(s.syllabus_output())
NO_MAP = DrawOutput(points=[], edges=[])


def as_draw(knowledge_map: KnowledgeMapInput) -> DrawOutput:
    return DrawOutput(points=list(knowledge_map.points), edges=[MapEdge(before=e.before, after=e.after) for e in knowledge_map.edges])


def without_free_fall() -> tuple[KnowledgeMapInput, SyllabusOutput]:
    """The doc's version with 自由落体 (its two points and its unit) taken out."""
    gone = {"自由落体模型", "重力加速度"}
    knowledge_map = KnowledgeMapInput(
        points=[p for p in MAP.points if p not in gone],
        edges=[e for e in MAP.edges if e.before not in gone and e.after not in gone],
    )
    syllabus = s.syllabus_output().model_copy(deep=True)
    last = syllabus.chapters[-1]
    last.units = [unit for unit in last.units if unit.name != "自由落体运动"]
    return knowledge_map, syllabus


# ---------- the questionnaires ----------


@pytest.mark.parametrize("kind", ["review", "retry", "revise_failed"])
def test_a_decision_questionnaire_is_one_fixed_single_choice_question(kind: str) -> None:
    args = review.decision_args(kind)  # type: ignore[arg-type]
    [question] = args["questions"]
    assert question["multiple"] is False and len(question["options"]) == 2
    assert question["title"] == review.DECISIONS[kind].title  # type: ignore[index]


@pytest.mark.parametrize(
    ("kind", "answer", "choice", "executes"),
    [
        ("review", "确认，就按这一版", "confirm", True),
        ("review", "先不确认，我再看看", "hold", False),
        ("retry", "再试一次", "retry", True),
        ("retry", "先不试了", "hold", False),
        ("revise_failed", "再试一次", "retry", True),
        ("revise_failed", "不改了，用上一版", "keep_previous", True),
    ],
)
def test_a_fixed_option_means_what_it_says(kind: str, answer: str, choice: str, executes: bool) -> None:
    decision = review.read_decision(kind, [answer])  # type: ignore[arg-type]
    assert (decision.choice, decision.executes, decision.option) == (choice, executes, answer)


def test_anything_else_is_the_users_own_words_and_makes_the_program_do_nothing() -> None:
    decision = review.read_decision("review", ["  自由落体那部分先不要  "])
    assert (decision.choice, decision.own_words, decision.executes) == ("own_words", "自由落体那部分先不要", False)
    # An option of another questionnaire is just words here.
    assert review.read_decision("review", ["再试一次"]).choice == "own_words"
    assert review.read_decision("retry", ["确认，就按这一版"]).choice == "own_words"
    assert review.read_decision("review", []).choice == "none"
    assert review.read_decision("review", ["  "]).choice == "none"


# ---------- two versions ----------


def test_the_same_version_in_another_order_is_the_same() -> None:
    shuffled = KnowledgeMapInput(points=list(reversed(MAP.points)), edges=list(reversed(MAP.edges)))
    assert review.same_map(MAP, shuffled)
    assert not review.same_map(MAP, KnowledgeMapInput(points=MAP.points[:-1], edges=MAP.edges))
    assert review.same_syllabus(SYLLABUS, to_syllabus_input(s.syllabus_output()))


def test_the_diff_names_what_went_and_what_came() -> None:
    new_map, new_syllabus = without_free_fall()
    diff = review.version_diff(MAP, SYLLABUS, new_map, to_syllabus_input(new_syllabus))
    assert diff.points_removed == ["自由落体模型", "重力加速度"] and diff.points_added == []
    assert (diff.points_now, diff.lessons_before, diff.lessons_after) == (14, 7, 6)
    assert diff.units_removed == ["自由落体运动"] and not diff.chapters_removed
    assert diff.titles_changed == 1 and not diff.order_changed
    assert review.diff_text(diff) == "\n".join(
        [
            "- 知识点：去掉了「自由落体模型」「重力加速度」；没有增加。现在 14 个。",
            "- 课数：7 节变成 6 节。",
            "- 章和单元：去掉了单元「自由落体运动」。",
            "- 课：原来的 7 节里有 1 节换了标题或去掉了。",
        ]
    )


def test_a_reordered_syllabus_is_told_as_such() -> None:
    moved = s.syllabus_output().model_copy(deep=True)
    moved.chapters = [moved.chapters[1], moved.chapters[0], moved.chapters[2]]
    diff = review.version_diff(MAP, SYLLABUS, MAP, to_syllabus_input(moved))
    assert diff.order_changed and diff.titles_changed == 0
    assert "课的先后有调整" in review.diff_text(diff) and "还是 7 节" in review.diff_text(diff)


def test_the_outline_the_course_chat_is_told() -> None:
    text = review.outline_text(SYLLABUS, len(MAP.points))
    assert text.splitlines()[:5] == [
        "课程名：高一物理 · 必修第一册（前两章）",
        "规模：3 章，6 个单元，7 节课，16 个知识点",
        "第 1 章「预备知识」：2 节课",
        "  单元「数学工具」：1 节课",
        f"    第 1 课「{SYLLABUS.chapters[0].units[0].lessons[0].title}」",
    ]
    assert "  单元「匀变速直线运动的规律」：2 节课" in text
    assert text.splitlines()[-1] == f"    第 7 课「{SYLLABUS.chapters[-1].units[-1].lessons[-1].title}」"


# ---------- a revision ----------


def test_a_revision_that_leaves_the_map_alone_is_checked_against_the_current_map() -> None:
    merged = s.syllabus_output().model_copy(deep=True)
    unit = merged.chapters[2].units[0]
    first, second = unit.lessons
    first.points = [*first.points, *second.points]
    unit.lessons = [first]
    output = ReviseOutput(map=NO_MAP, syllabus=merged, unmet=[])
    revision = review.revision_of(output, MAP, SYLLABUS)
    assert not revision.map_changed and revision.changed and revision.knowledge_map is MAP
    assert review.revision_problems(output, MAP, SYLLABUS, MEDIUM, MAX_LESSONS) == []


def test_a_new_map_is_structure_checked_and_the_syllabus_must_fit_it() -> None:
    new_map, new_syllabus = without_free_fall()
    good = ReviseOutput(map=as_draw(new_map), syllabus=new_syllabus, unmet=[])
    revision = review.revision_of(good, MAP, SYLLABUS)
    assert revision.map_changed and revision.knowledge_map == new_map
    assert review.revision_problems(good, MAP, SYLLABUS, MEDIUM, MAX_LESSONS) == []
    # The new map, the old syllabus: the syllabus has points the map lost.
    stale = ReviseOutput(map=as_draw(new_map), syllabus=s.syllabus_output(), unmet=[])
    assert review.revision_problems(stale, MAP, SYLLABUS, MEDIUM, MAX_LESSONS)


def test_the_volume_holds_whatever_was_asked() -> None:
    few = KnowledgeMapInput(points=MAP.points[:5], edges=[EdgeInput(before="一次函数图像", after="斜率")])
    output = ReviseOutput(map=as_draw(few), syllabus=s.syllabus_output(), unmet=[])
    problems = review.revision_problems(output, MAP, SYLLABUS, MEDIUM, MAX_LESSONS)
    assert "知识点有 5 个，不在 11 到 20 个之间" in problems


def test_a_map_given_unchanged_counts_as_the_map_left_alone() -> None:
    output = ReviseOutput(map=as_draw(MAP), syllabus=s.syllabus_output(), unmet=["做不到：体量不允许"])
    revision = review.revision_of(output, MAP, SYLLABUS)
    assert not revision.map_changed and not revision.changed and revision.unmet == ["做不到：体量不允许"]


def test_nothing_changed_needs_a_reason_and_with_one_it_is_a_revision_without_changes() -> None:
    unchanged = ReviseOutput(map=NO_MAP, syllabus=s.syllabus_output(), unmet=[" "])
    assert review.revision_problems(unchanged, MAP, SYLLABUS, MEDIUM, MAX_LESSONS) == [review.UNCHANGED_WITHOUT_REASON]
    explained = ReviseOutput(map=NO_MAP, syllabus=s.syllabus_output(), unmet=["中度体量至少 11 个知识点，砍不到 5 个"])
    assert review.revision_problems(explained, MAP, SYLLABUS, MEDIUM, MAX_LESSONS) == []
    revision = review.revision_of(explained, MAP, SYLLABUS)
    assert not revision.changed and revision.unmet == ["中度体量至少 11 个知识点，砍不到 5 个"]
