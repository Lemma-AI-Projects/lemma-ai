"""The builder's pure functions against the sentence-to-schedule handoff doc.

Expected values come from the doc's own code (run by node, see
scripts/export_handoff_samples.py). Where the builder deliberately differs —
the order of map problems (course library first, then the builder's own) and
the wording of library findings — the test says so.
"""

from datetime import date

import pytest

from services.course_builder import cross_check, map_checks, questionnaire, settings, syllabus_checks, texts
from services.course_builder.types import (
    AnswerInput,
    Questionnaire,
    RulingAnswer,
    ScheduleChoice,
)
from services.course_scheduling import PlanInput
from services.product_params import COURSE_BUILDER
from tests.course_builder import samples as s

RANGES = COURSE_BUILDER.volume_point_ranges
MEDIUM = RANGES["medium"]


# ---------- the doc's provisional numbers are ours ----------


def test_provisional_numbers_match_the_doc() -> None:
    doc = s.samples()
    assert {k: tuple(v) for k, v in doc["volume_points"].items()} == dict(RANGES)
    assert tuple(doc["round2_range"]) == COURSE_BUILDER.round2_question_range
    assert doc["retries"] == COURSE_BUILDER.check_retries
    assert doc["max_lessons_per_unit"] == COURSE_BUILDER.max_lessons_per_unit
    assert tuple(doc["slots"]) == questionnaire.SLOTS


# ---------- settings ----------


@pytest.mark.parametrize("who", ["lin", "zhou"])
def test_settings_lines(who: str) -> None:
    sample = s.samples()["settings"][who]
    choice = ScheduleChoice(weekdays=sample["weekdays"], period=sample["period"])
    plan = settings.plan_from_choice(choice)
    assert settings.settings_lines(sample["volume"], plan, RANGES) == sample["lines"]
    assert settings.volume_line(sample["volume"], RANGES) == sample["volume_line"]


def test_lin_plan_and_zhou_no_plan() -> None:
    lin = settings.plan_from_choice(ScheduleChoice(weekdays=[0, 1, 2, 3, 4], period="1m"))
    assert lin is not None
    assert (lin.study_weekdays, lin.period, lin.deadline) == ([0, 1, 2, 3, 4], "one_month", None)
    assert settings.plan_from_choice(ScheduleChoice(weekdays=[], period="none")) is None
    assert settings.plan_from_choice(None) is None


# ---------- questionnaire ----------


@pytest.mark.parametrize(("who", "round1", "round2", "pairs"), [("lin", 3, 1, 8), ("zhou", 3, 2, 9)])
def test_questionnaire_samples(who: str, round1: int, round2: int, pairs: int) -> None:
    doc = s.samples()["questionnaires"][who]
    intake = s.intake_output(who)
    assert questionnaire.missing_slots(intake) == doc["slots_missing"] == []
    assert questionnaire.intake_problems(intake) == []

    q = questionnaire.from_intake(intake)
    assert len(q.round1) == doc["round1_count"] == round1
    assert not q.round1_submitted
    answers = [
        AnswerInput(question_id=f"r1-{i}", answer=r["answer"])
        for i, r in enumerate(s.rows(who, "② 第一轮"), start=1)
    ]
    q = questionnaire.with_answers(q, 1, answers)
    assert questionnaire.unanswered(q, 1) == []

    followup = s.followup_output(who)
    assert questionnaire.followup_problems(followup, COURSE_BUILDER.round2_question_range) == []
    q = questionnaire.with_round2(q, followup)
    assert len(q.round2 or []) == doc["round2_count"] == round2
    answers = [
        AnswerInput(question_id=f"r2-{i}", answer=r["answer"])
        for i, r in enumerate(s.rows(who, "④ 第二轮"), start=1)
    ]
    q = questionnaire.with_answers(q, 2, answers)

    handed = questionnaire.qa_pairs(q)
    assert len(handed) == doc["qa_count"] == pairs
    assert texts.need_text(doc["words"], handed) == doc["need_text"]


def test_check_one_names_the_missing_slot() -> None:
    intake = s.intake_output("lin")
    intake.questions = [q for q in intake.questions if q.slot != "深度"]
    assert questionnaire.intake_problems(intake) == [
        "固定槽位「深度」没有着落：既没有写成问答对，也没有出题"
    ]


@pytest.mark.parametrize(("count", "ok"), [(0, False), (1, True), (4, True), (5, False)])
def test_check_two_counts_round2_questions(count: int, ok: bool) -> None:
    followup = s.followup_output("zhou")
    followup.questions = [followup.questions[0]] * count
    problems = questionnaire.followup_problems(followup, (1, 4))
    assert problems == ([] if ok else [f"第二轮的题有 {count} 道，不在 1 到 4 道之间"])


def test_round1_with_no_question_counts_as_submitted() -> None:
    intake = s.intake_output("lin")
    intake.questions = []
    q = questionnaire.from_intake(intake)
    assert q.round1_submitted and q.round1 == []


def _answered(who: str, q: Questionnaire, round_number: int) -> Questionnaire:
    table = "② 第一轮" if round_number == 1 else "④ 第二轮"
    answers = [
        AnswerInput(question_id=f"r{round_number}-{i}", answer=r["answer"])
        for i, r in enumerate(s.rows(who, table), start=1)
    ]
    return questionnaire.with_answers(q, round_number, answers)


def test_submitted_rounds_as_the_page_shows_them() -> None:
    q = _answered("lin", questionnaire.from_intake(s.intake_output("lin")), 1)
    assert questionnaire.submitted_rounds(q, pairs_handed=False) == []

    q = q.model_copy(update={"round1_submitted": True})
    rounds = questionnaire.submitted_rounds(q, pairs_handed=False)
    assert [r.round for r in rounds] == [1]
    assert [x.answer for x in rounds[0].questions] == [r["answer"] for r in s.rows("lin", "② 第一轮")]
    assert rounds[0].questions[0].options == s.rows("lin", "② 第一轮")[0]["options"]

    q = _answered("lin", questionnaire.with_round2(q, s.followup_output("lin")), 2)
    assert [r.round for r in questionnaire.submitted_rounds(q, pairs_handed=False)] == [1]
    rounds = questionnaire.submitted_rounds(q, pairs_handed=True)
    assert [r.round for r in rounds] == [1, 2]
    assert [x.id for x in rounds[1].questions] == ["r2-1"]


def test_submitted_rounds_leave_out_a_round_with_no_question() -> None:
    intake = s.intake_output("lin")
    intake.questions = []
    q = questionnaire.with_round2(questionnaire.from_intake(intake), s.followup_output("lin"))
    q = _answered("lin", q, 2)
    assert [r.round for r in questionnaire.submitted_rounds(q, pairs_handed=True)] == [2]


def test_own_answer_is_kept_whole_and_blank_clears() -> None:
    q = questionnaire.from_intake(s.intake_output("zhou"))
    own = s.rows("zhou", "② 第一轮")[1]["answer"]
    q = questionnaire.with_answers(q, 1, [AnswerInput(question_id="r1-2", answer=f"  {own} ")])
    assert q.round1[1].answer == own
    q = questionnaire.with_answers(q, 1, [AnswerInput(question_id="r1-2", answer="  ")])
    assert q.round1[1].answer is None
    assert questionnaire.unknown_questions(q, 1, [AnswerInput(question_id="r2-1", answer="x")]) == ["r2-1"]


# ---------- knowledge map ----------


def test_lin_draft_problems_library_first_then_builder() -> None:
    doc = s.samples()["map_problems"]["draft"]
    ours = map_checks.map_problems(s.knowledge_map("draft"), MEDIUM)
    assert ours == ["连线绕圈了：速度公式 → v–t 图像 → 速度公式", "「质点」没有任何连线"]
    assert sorted(ours) == sorted(doc)


@pytest.mark.parametrize("which", ["one", "two", "checked"])
def test_maps_that_pass(which: str) -> None:
    assert s.samples()["map_problems"][which] == []
    assert map_checks.map_problems(s.knowledge_map(which), MEDIUM) == []


def test_point_count_outside_the_volume() -> None:
    light = RANGES["light"]
    assert map_checks.map_problems(s.knowledge_map("one"), light) == ["知识点有 16 个，不在 5 到 10 个之间"]


# ---------- cross check ----------


def _choice(gap: dict[str, object]) -> str:
    ruling = gap["ruling"]
    if ruling is None:
        return "C"
    return "A" if ruling == [gap["a"], gap["b"]] else "B"


def test_diff_and_settle_follow_the_doc() -> None:
    doc = s.samples()
    gaps = cross_check.diff(s.edges("one"), s.edges("two"))
    assert [(g.kind, g.a, g.b) for g in gaps] == [(g["kind"], g["a"], g["b"]) for g in doc["gaps"]]
    assert [(g.kind, g.a, g.b) for g in gaps] == [
        ("只有图一有", "斜率", "s–t 图像"),
        ("只有图二有", "斜率", "v–t 图像"),
        ("只有图二有", "质点", "参考系"),
    ]

    answers = [RulingAnswer(gap=i, choice=_choice(g)) for i, g in enumerate(doc["gaps"], start=1)]
    assert cross_check.ruling_problems(len(gaps), answers) == []
    settled = cross_check.settle(s.edges("one"), gaps, cross_check.rulings_from(gaps, answers))
    assert settled == s.edges("checked")
    assert len(settled) == 16
    assert settled[-2:] == [("自由落体模型", "重力加速度"), ("斜率", "v–t 图像")]
    settled_map = cross_check.with_edges(s.knowledge_map("one"), settled)
    assert map_checks.map_problems(settled_map, MEDIUM) == []


def test_ruling_must_answer_each_gap_exactly_once() -> None:
    answers = [
        RulingAnswer(gap=1, choice="A"),
        RulingAnswer(gap=1, choice="B"),
        RulingAnswer(gap=4, choice="C"),
    ]
    assert cross_check.ruling_problems(3, answers) == [
        "没有第 4 条分歧（一共 3 条）",
        "第 1 条分歧回答了 2 次",
        "第 2 条分歧没有回答",
        "第 3 条分歧没有回答",
    ]


def test_direction_gap_and_its_choices() -> None:
    gaps = cross_check.diff([("a", "b")], [("b", "a")])
    assert [(g.kind, g.a, g.b) for g in gaps] == [("方向相反", "a", "b")]
    assert texts.gaps_text(gaps) == "第 1 条：方向相反：a、b\n  A. a → b\n  B. b → a\n  C. 不连"
    keep_b = cross_check.settle([("a", "b")], gaps, {0: ("b", "a")})
    assert keep_b == [("b", "a")]
    assert cross_check.settle([("a", "b")], gaps, {0: None}) == []


# ---------- syllabus ----------


def test_syllabus_samples() -> None:
    doc = s.samples()["syllabus_problems"]
    checked = s.knowledge_map("checked")
    ok = syllabus_checks.to_syllabus_input(s.syllabus_output())
    assert syllabus_checks.syllabus_problems(ok, checked, 5) == doc["ok"] == []

    draft = syllabus_checks.to_syllabus_input(s.syllabus_output("syllabus_draft"))
    ours = syllabus_checks.syllabus_problems(draft, checked, 5)
    # The course library's sentence; the doc prefixes it with 第 6 课排反了：.
    assert ours == ["「面积表示位移」应该排在「位移公式」前面"]
    assert doc["draft"] == ["第 6 课排反了：「面积表示位移」应该排在「位移公式」前面"]


def test_lessons_per_unit() -> None:
    syllabus = syllabus_checks.to_syllabus_input(s.syllabus_output())
    assert syllabus_checks.unit_size_problems(syllabus, 1) == ["单元「匀变速直线运动的规律」有 2 节课，超过了 1 节"]


# ---------- settings checks ----------


def test_deadline_must_be_after_today() -> None:
    today = date(2026, 11, 30)
    late = ScheduleChoice(weekdays=[0], period="date", end_date="2026-12-01")
    same = ScheduleChoice(weekdays=[0], period="date", end_date="2026-11-30")
    blank = ScheduleChoice(weekdays=[0], period="date", end_date="")
    off = ScheduleChoice(weekdays=[], period="date", end_date="2026-01-01")
    assert not settings.deadline_not_after_today(late, today=today)
    assert settings.deadline_not_after_today(same, today=today)
    assert not settings.deadline_not_after_today(blank, today=today)
    assert not settings.deadline_not_after_today(off, today=today)
    blank_plan = settings.plan_from_choice(blank)
    assert blank_plan is not None and blank_plan.period == "unlimited"
    late_plan = settings.plan_from_choice(late)
    assert late_plan is not None and (late_plan.period, late_plan.deadline) == ("until_date", date(2026, 12, 1))
    assert settings.plan_line(late_plan) == "每周一学；到 2026-12-01 为止"
    assert settings.plan_line(blank_plan) == "每周一学；不限多久"


def test_schedule_choice_shape() -> None:
    with pytest.raises(ValueError):
        ScheduleChoice(weekdays=[1, 1], period="2w")
    with pytest.raises(ValueError):
        ScheduleChoice(weekdays=[7], period="2w")
    with pytest.raises(ValueError):
        ScheduleChoice(weekdays=[1], period="date", end_date="12/01")
    assert ScheduleChoice(weekdays=[4, 0], period="2w").weekdays == [0, 4]


@pytest.mark.parametrize(
    "plan",
    [
        PlanInput(study_weekdays=[0, 1, 2, 3, 4], period="one_month"),
        PlanInput(study_weekdays=[5, 6], period="two_weeks"),
        PlanInput(study_weekdays=[2], period="unlimited"),
        PlanInput(study_weekdays=[0, 3], period="until_date", deadline=date(2026, 12, 31)),
    ],
)
def test_stored_plan_back_in_the_pages_shape(plan: PlanInput) -> None:
    choice = settings.choice_from_plan(plan)
    assert choice is not None
    assert settings.plan_from_choice(choice) == plan


def test_page_shapes_of_stored_plans() -> None:
    lin = settings.plan_from_choice(ScheduleChoice(weekdays=[0, 1, 2, 3, 4], period="1m"))
    assert settings.choice_from_plan(lin) == ScheduleChoice(weekdays=[0, 1, 2, 3, 4], period="1m", end_date="")
    dated = PlanInput(study_weekdays=[0], period="until_date", deadline=date(2026, 12, 31))
    assert settings.choice_from_plan(dated) == ScheduleChoice(weekdays=[0], period="date", end_date="2026-12-31")
    undated = settings.plan_from_choice(ScheduleChoice(weekdays=[0], period="date", end_date=""))
    assert settings.choice_from_plan(undated) == ScheduleChoice(weekdays=[0], period="none", end_date="")
    assert settings.choice_from_plan(None) is None
