"""The course chat's pure parts, without database or network: which prompt,
model and tools each stage gets, the progress line in the SOP, how answers
become what the builder reads, and the hand-over refusals that need no
database."""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from ai import AIUseCase, ToolCall
from services import course_conversation_service as ccs
from services.course_builder import BuildError, BuildView, CourseSettings, ScheduleChoice
from services.course_conversation_service import CourseTurn

LIN = CourseSettings(volume="medium", schedule=ScheduleChoice(weekdays=[0, 1, 2, 3, 4], period="1m"))
COURSE = uuid.uuid4()


def build(step: str, status: str, code: str | None = None) -> BuildView:
    return BuildView(
        course_id=COURSE,
        conversation_id=uuid.uuid4(),
        step=step,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        error=BuildError(code=code, problems=[]) if code else None,
        updated_at=datetime.now(UTC),
    )


ASKING = ccs.new_course_turn(LIN)
DRAWING = CourseTurn(settings=LIN, stage="building", course_id=COURSE, build=build("draw_map", "running"))
FAILED = CourseTurn(settings=LIN, stage="building", course_id=COURSE, build=build("cross_check_map", "failed", "ai_timeout"))
REVIEW = CourseTurn(settings=LIN, stage="building", course_id=COURSE, build=build("review", "waiting_user"))
CONFIRMED = CourseTurn(settings=LIN, stage="confirmed", course_id=COURSE, build=build("done", "done"))


def tools(turn: CourseTurn, *, is_new: bool = False) -> dict[str, Any]:
    bindings = ccs.turn_tools(
        turn, user_id=uuid.uuid4(), conversation_id=uuid.uuid4(), is_new=is_new, user_tool=None, launch=lambda *_: None
    )
    return {binding.spec.name: binding for binding in bindings}


def test_asking_and_building_get_the_course_chat_confirmed_gets_ordinary_chat() -> None:
    assert ccs.use_case(ASKING) == ccs.use_case(REVIEW) == AIUseCase.COURSE_CHAT
    assert ccs.use_case(CONFIRMED) == AIUseCase.TEXT_CHAT
    assert ccs.prompt_vars(CONFIRMED) is None
    variables = ccs.prompt_vars(ASKING)
    assert variables is not None
    assert variables["settings"] == "课程体量：中度（知识点 11 到 20 个）\n排期：每周一、周二、周三、周四、周五学；一共 1 个月"


@pytest.mark.parametrize(
    ("turn", "says"),
    [
        (ASKING, "还没有交接"),
        (DRAWING, "现在在「画知识地图」这一步"),
        (FAILED, "「核对知识地图」这一步生成失败了（原因代码：ai_timeout）"),
        (REVIEW, "课程已经生成好了"),
    ],
)
def test_the_progress_line(turn: CourseTurn, says: str) -> None:
    line = ccs.course_state(turn)
    assert says in line and "$" not in line


def test_tools_by_stage() -> None:
    asking = tools(ASKING)
    assert {"ask_questionnaire", "start_course_generation"} <= set(asking)
    assert "read_course_outline" not in asking
    slot = asking["ask_questionnaire"].spec.parameters["properties"]["questions"]["items"]["properties"]["slot"]
    assert slot["enum"] == ["主题", "范围", "目的", "深度", "起点", "讲解风格"]
    assert "read_course_outline" not in tools(DRAWING)
    assert {"start_course_generation", "read_course_outline"} <= set(tools(REVIEW))
    confirmed = tools(CONFIRMED)
    assert "read_course_outline" in confirmed and "start_course_generation" not in confirmed
    assert "load_skill" in confirmed  # ordinary chat tools stay


def test_answers_become_what_the_builder_reads() -> None:
    tool = {
        "type": "questionnaire_answer",
        "questionnaireId": "x",
        "questions": [
            {"id": "q1", "title": "学到什么程度？", "options": ["a", "b"], "multiple": False, "slot": "深度"},
            {"id": "q2", "title": "想练哪几类？", "options": ["a", "b"], "multiple": True},
        ],
        "answers": {"q1": ["a"], "q2": []},
    }
    answered = ccs.answered_questions([tool])
    assert [(q.title, q.answers, q.slot) for q in answered] == [("学到什么程度？", ["a"], "深度"), ("想练哪几类？", [], None)]


async def call(binding: Any, args: dict[str, Any]) -> Any:
    return [result async for result in binding.handler(ToolCall(name=binding.spec.name, args=args))][0]


async def test_no_hand_over_on_the_first_turn_or_with_bad_pairs() -> None:
    first = await call(tools(ASKING, is_new=True)["start_course_generation"], {"written": []})
    assert first.response["status"] == "rejected" and first.card is None
    assert "第一轮" in first.response["instruction"]
    invalid = await call(tools(ASKING)["start_course_generation"], {"written": [{"question": "主题", "answer": " "}]})
    assert invalid.response["status"] == "invalid" and invalid.card is None
