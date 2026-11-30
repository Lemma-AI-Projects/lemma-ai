"""The six AI calls with a scripted model: what each call sends, which check
it runs (and that a failed check goes back for a redo), what it returns,
and how a failure surfaces."""

import json
import logging
import uuid

import pytest
from pydantic_ai.exceptions import ModelHTTPError

from ai import AIUseCase
from services.course_builder import ai_steps, cross_check, settings, texts
from services.course_builder.errors import AIStepFailed
from services.course_builder.types import (
    DrawOutput,
    FollowupOutput,
    MapEdge,
    RedrawOutput,
    RulingAnswer,
    RulingOutput,
    ScheduleChoice,
)
from services.course_library import QAPair
from services.product_params import COURSE_BUILDER
from tests.course_builder import samples as s
from tests.course_builder.fake_ai import Script

CALL = ai_steps.Call(course_id=uuid.uuid4(), user_id=uuid.uuid4(), retries=2)
RANGES = COURSE_BUILDER.volume_point_ranges
MEDIUM = RANGES["medium"]
LIN = s.samples()["questionnaires"]["lin"]
LIN_LINES = settings.settings_lines(
    "medium", settings.plan_from_choice(ScheduleChoice(weekdays=[0, 1, 2, 3, 4], period="1m")), RANGES
)
VOLUME_LINE = settings.volume_line("medium", RANGES)
NEED = LIN["need_text"]


def draw(which: str) -> DrawOutput:
    return DrawOutput(points=s.names(), edges=[MapEdge(before=a, after=b) for a, b in s.edges(which)])


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> Script:
    return Script(monkeypatch)


async def test_intake_sends_the_words_and_settings_and_redoes_a_missing_slot(script: Script) -> None:
    incomplete = s.intake_output("lin")
    incomplete.questions = [q for q in incomplete.questions if q.slot != "起点"]
    script.answer(AIUseCase.COURSE_INTAKE, incomplete, s.intake_output("lin"))

    out = await ai_steps.intake(CALL, original=LIN["words"], settings_text=LIN_LINES)

    assert out == s.intake_output("lin")
    assert script.requests(AIUseCase.COURSE_INTAKE) == 2
    prompt = script.prompt(AIUseCase.COURSE_INTAKE)
    assert json.dumps(LIN["words"], ensure_ascii=False) in prompt
    assert LIN_LINES in prompt
    assert "6 个固定槽位" in script.instructions(AIUseCase.COURSE_INTAKE)
    retry = script.retry_texts(AIUseCase.COURSE_INTAKE, 1)
    assert len(retry) == 1 and "固定槽位「起点」没有着落" in retry[0]
    assert script.ledger[-1]["course_id"] == str(CALL.course_id)
    assert script.ledger[-1]["use_case"] == "course_intake"


async def test_followup_reads_every_pair_so_far_and_checks_the_count(script: Script) -> None:
    script.answer(AIUseCase.COURSE_FOLLOWUP, FollowupOutput(questions=[]), s.followup_output("lin"))
    pairs = [QAPair(question=r["question"], answer=r["answer"]) for r in LIN["rows"] if r["step"] != "④ 第二轮"]

    out = await ai_steps.followup(
        CALL, original=LIN["words"], pairs=pairs, settings_text=LIN_LINES, count_range=(1, 4)
    )

    assert out == s.followup_output("lin")
    assert texts.need_text(LIN["words"], pairs) in script.prompt(AIUseCase.COURSE_FOLLOWUP)
    assert "写 1 到 4 道题" in script.instructions(AIUseCase.COURSE_FOLLOWUP)
    assert "第二轮的题有 0 道，不在 1 到 4 道之间" in script.retry_texts(AIUseCase.COURSE_FOLLOWUP, 1)[0]


async def test_draw_map_redraws_until_the_structure_check_passes(
    script: Script, caplog: pytest.LogCaptureFixture
) -> None:
    script.answer(AIUseCase.COURSE_MAP_DRAW, draw("draft"), draw("one"))

    with caplog.at_level(logging.INFO, logger="lemma.course_builder.ai_steps"):
        out = await ai_steps.draw_map(CALL, need=NEED, volume_line=VOLUME_LINE, point_range=MEDIUM)

    logged = [r.getMessage() for r in caplog.records if r.name == "lemma.course_builder.ai_steps"]
    assert logged == [
        f"course {CALL.course_id}: course_map_draw output failed the check: "
        '["连线绕圈了：速度公式 → v–t 图像 → 速度公式", "「质点」没有任何连线"]'
    ]

    assert out == s.knowledge_map("one")
    prompt = script.prompt(AIUseCase.COURSE_MAP_DRAW)
    assert NEED in prompt and VOLUME_LINE in prompt
    retry = script.retry_texts(AIUseCase.COURSE_MAP_DRAW, 1)[0]
    assert "连线绕圈了：速度公式 → v–t 图像 → 速度公式" in retry
    assert "「质点」没有任何连线" in retry


async def test_redraw_gets_only_the_names(script: Script) -> None:
    two = RedrawOutput(edges=[MapEdge(before=a, after=b) for a, b in s.edges("two")])
    script.answer(AIUseCase.COURSE_MAP_REDRAW, two)

    out = await ai_steps.redraw_edges(CALL, need=NEED, points=s.names(), point_range=MEDIUM)

    assert out == s.knowledge_map("two")
    prompt = script.prompt(AIUseCase.COURSE_MAP_REDRAW)
    assert texts.names_text(s.names()) in prompt
    assert "→" not in prompt and VOLUME_LINE not in prompt  # no edges, no volume


async def test_ruling_is_handed_back_to_the_drawing_conversation(script: Script) -> None:
    gaps = cross_check.diff(s.edges("one"), s.edges("two"))
    missing_one = RulingOutput(answers=[RulingAnswer(gap=1, choice="A"), RulingAnswer(gap=2, choice="A")])
    complete = RulingOutput(answers=[*missing_one.answers, RulingAnswer(gap=3, choice="C")])
    script.answer(AIUseCase.COURSE_MAP_RULING, missing_one, complete)

    out = await ai_steps.rule_gaps(
        CALL,
        need=NEED,
        volume_line=VOLUME_LINE,
        point_range=MEDIUM,
        map_one=s.knowledge_map("one"),
        gaps=gaps,
    )

    assert out == s.knowledge_map("checked")
    history = script.history(AIUseCase.COURSE_MAP_RULING)
    assert history == [
        ("user", ai_steps.draw_prompt(NEED, VOLUME_LINE)),
        ("assistant", texts.map_answer_json(s.knowledge_map("one"))),
    ]
    prompt = script.prompt(AIUseCase.COURSE_MAP_RULING)
    assert "一共有 3 条分歧" in prompt
    assert "第 1 条：只有图一有：斜率 → s–t 图像" in prompt
    assert "第 3 条分歧没有回答" in script.retry_texts(AIUseCase.COURSE_MAP_RULING, 1)[0]


async def test_ruling_that_leaves_a_point_alone_is_redone(script: Script) -> None:
    # Ruling 不连 on 只有图一有 质点 → 位移 (made up here) would orphan 质点.
    one = s.knowledge_map("one")
    gaps = [cross_check.Gap("只有图一有", "质点", "位移")]
    script.answer(
        AIUseCase.COURSE_MAP_RULING,
        RulingOutput(answers=[RulingAnswer(gap=1, choice="C")]),
        RulingOutput(answers=[RulingAnswer(gap=1, choice="A")]),
    )
    out = await ai_steps.rule_gaps(
        CALL, need=NEED, volume_line=VOLUME_LINE, point_range=MEDIUM, map_one=one, gaps=gaps
    )
    assert out == one
    assert "「质点」没有任何连线" in script.retry_texts(AIUseCase.COURSE_MAP_RULING, 1)[0]


async def test_syllabus_is_checked_against_the_map_read_before(script: Script) -> None:
    script.answer(AIUseCase.COURSE_SYLLABUS, s.syllabus_output("syllabus_draft"), s.syllabus_output())

    out = await ai_steps.arrange_syllabus(
        CALL, need=NEED, volume_line=VOLUME_LINE, knowledge_map=s.knowledge_map("checked"), max_lessons=5
    )

    doc = s.samples()["syllabus"]
    assert out.name == doc["name"]
    assert [l.points for c in out.chapters for u in c.units for l in u.lessons] == [
        l["kps"] for c in doc["chapters"] for u in c["units"] for l in u["lessons"]
    ]
    prompt = script.prompt(AIUseCase.COURSE_SYLLABUS)
    assert texts.map_text(s.knowledge_map("checked")) in prompt
    assert "每个单元最多 5 节课" in script.instructions(AIUseCase.COURSE_SYLLABUS)
    assert "「面积表示位移」应该排在「位移公式」前面" in script.retry_texts(AIUseCase.COURSE_SYLLABUS, 1)[0]


async def test_exhausted_redos_fail_the_step_with_the_last_problems(script: Script) -> None:
    script.answer(AIUseCase.COURSE_MAP_DRAW, draw("draft"), draw("draft"), draw("draft"))
    with pytest.raises(AIStepFailed) as caught:
        await ai_steps.draw_map(CALL, need=NEED, volume_line=VOLUME_LINE, point_range=MEDIUM)
    assert caught.value.code == "ai_output_rejected"
    assert caught.value.problems == ["连线绕圈了：速度公式 → v–t 图像 → 速度公式", "「质点」没有任何连线"]
    assert script.requests(AIUseCase.COURSE_MAP_DRAW) == 3
    assert script.ledger[-1]["success"] is False


async def test_provider_error_fails_the_step_with_its_code(script: Script) -> None:
    script.answer(AIUseCase.COURSE_INTAKE, ModelHTTPError(status_code=400, model_name="m", body="bad"))
    with pytest.raises(AIStepFailed) as caught:
        await ai_steps.intake(CALL, original="想学", settings_text=LIN_LINES)
    assert caught.value.code == "ai_provider_error"
    assert caught.value.problems == []
