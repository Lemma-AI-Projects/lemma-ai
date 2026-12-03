"""The two AI calls with a scripted model: what each call sends, which check
it runs (and that a failed check goes back for a redo), what it returns,
and how a failure surfaces."""

import logging
import uuid

import pytest
from pydantic_ai.exceptions import ModelHTTPError

from ai import AIUseCase
from services.course_builder import ai_steps, settings, texts
from services.course_builder.errors import AIStepFailed
from services.course_builder.syllabus_checks import to_syllabus_input
from services.course_builder.types import DrawOutput, MapEdge, ReviseOutput
from services.product_params import COURSE_BUILDER
from tests.course_builder import samples as s
from tests.course_builder.fake_ai import Script

CALL = ai_steps.Call(course_id=uuid.uuid4(), user_id=uuid.uuid4(), retries=2)
RANGES = COURSE_BUILDER.volume_point_ranges
MEDIUM = RANGES["medium"]
LIN = s.samples()["questionnaires"]["lin"]
VOLUME_LINE = settings.volume_line("medium", RANGES)
NEED = LIN["need_text"]


def draw(which: str) -> DrawOutput:
    return DrawOutput(points=s.names(), edges=[MapEdge(before=a, after=b) for a, b in s.edges(which)])


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> Script:
    return Script(monkeypatch)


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
    script.answer(AIUseCase.COURSE_MAP_DRAW, ModelHTTPError(status_code=400, model_name="m", body="bad"))
    with pytest.raises(AIStepFailed) as caught:
        await ai_steps.draw_map(CALL, need=NEED, volume_line=VOLUME_LINE, point_range=MEDIUM)
    assert caught.value.code == "ai_provider_error"
    assert caught.value.problems == []


# ---------- 按意见修改 ----------

CURRENT_MAP = s.knowledge_map("checked")
CURRENT = to_syllabus_input(s.syllabus_output())


def merged_lessons() -> ReviseOutput:
    """The doc's syllabus with its two 匀变速 lessons merged; the map left alone."""
    syllabus = s.syllabus_output().model_copy(deep=True)
    unit = syllabus.chapters[2].units[0]
    first, second = unit.lessons
    first.points = [*first.points, *second.points]
    unit.lessons = [first]
    return ReviseOutput(map=DrawOutput(points=[], edges=[]), syllabus=syllabus, unmet=[])


async def test_revise_sends_the_version_and_the_words_and_redoes_an_unchanged_answer(script: Script) -> None:
    unchanged = ReviseOutput(map=DrawOutput(points=[], edges=[]), syllabus=s.syllabus_output(), unmet=[])
    script.answer(AIUseCase.COURSE_REVISE, unchanged, merged_lessons())

    revision = await ai_steps.revise(
        CALL,
        need=NEED,
        volume_line=VOLUME_LINE,
        point_range=MEDIUM,
        max_lessons=5,
        knowledge_map=CURRENT_MAP,
        syllabus=CURRENT,
        request="把速度与时间、位移与时间两节合成一节",
    )

    assert revision.changed and not revision.map_changed and revision.knowledge_map == CURRENT_MAP
    assert sum(len(u.lessons) for c in revision.syllabus.chapters for u in c.units) == 6
    prompt = script.prompt(AIUseCase.COURSE_REVISE)
    assert NEED in prompt and texts.map_text(CURRENT_MAP) in prompt and texts.syllabus_text(CURRENT) in prompt
    assert "把速度与时间、位移与时间两节合成一节" in prompt
    assert "每个单元最多 5 节课" in script.instructions(AIUseCase.COURSE_REVISE)
    assert "没有照修改意见改" in script.retry_texts(AIUseCase.COURSE_REVISE, 1)[0]


async def test_revise_that_cannot_be_done_comes_back_unchanged_with_why(script: Script) -> None:
    script.answer(
        AIUseCase.COURSE_REVISE,
        ReviseOutput(map=DrawOutput(points=[], edges=[]), syllabus=s.syllabus_output(), unmet=["中度体量至少 11 个知识点"]),
    )
    revision = await ai_steps.revise(
        CALL, need=NEED, volume_line=VOLUME_LINE, point_range=MEDIUM, max_lessons=5,
        knowledge_map=CURRENT_MAP, syllabus=CURRENT, request="砍到 5 个知识点",
    )
    assert not revision.changed and revision.unmet == ["中度体量至少 11 个知识点"]
    assert script.requests(AIUseCase.COURSE_REVISE) == 1
