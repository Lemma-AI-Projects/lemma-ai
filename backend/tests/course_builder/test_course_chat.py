"""The course chat's pure parts, without database or network: which prompt,
model and tools each stage gets, the progress line and the slot table in the
SOP, how submitted answers get their 题号, the write_course_slots handler,
what a turn hands to persist_turn, and the hand-over refusal that needs no
database."""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from ai import AIUseCase, ToolCall
from services import course_conversation_service as ccs
from services.course_builder import BuildError, BuildView, CourseSettings, ScheduleChoice
from services.course_conversation_service import CourseTurn, SlotState
from tests.course_builder import samples as s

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


def answer_tool(who: str, questionnaire_id: str = "qn1") -> dict[str, Any]:
    """The doc's first round as a submitted questionnaire."""
    rows = s.rows(who, "② 第一轮")
    return {
        "type": "questionnaire_answer",
        "questionnaireId": questionnaire_id,
        "questions": [
            {"id": f"q{n}", "title": r["question"], "options": r["options"], "multiple": False}
            for n, r in enumerate(rows, start=1)
        ],
        "answers": {f"q{n}": [r["answer"]] for n, r in enumerate(rows, start=1)},
    }


def state(*answers: dict[str, Any]) -> SlotState:
    return SlotState(table={}, questions=ccs.submitted_questions(list(answers)))


def turn(stage: str, built: BuildView | None = None, slots: SlotState | None = None) -> CourseTurn:
    return CourseTurn(settings=LIN, stage=stage, course_id=COURSE if built else None, build=built, slots=slots)  # type: ignore[arg-type]


ASKING = ccs.new_course_turn(LIN)
DRAWING = turn("building", build("draw_map", "running"), state())
FAILED = turn("building", build("arrange_syllabus", "failed", "ai_timeout"), state())
REVIEW = turn("building", build("review", "waiting_user"), state())
CONFIRMED = turn("confirmed", build("done", "done"))


def tools(course_turn: CourseTurn, *, is_new: bool = False) -> dict[str, Any]:
    bindings = ccs.turn_tools(
        course_turn, user_id=uuid.uuid4(), conversation_id=uuid.uuid4(), is_new=is_new, user_tool=None, launch=lambda *_: None
    )
    return {binding.spec.name: binding for binding in bindings}


async def call(binding: Any, args: dict[str, Any]) -> Any:
    return [result async for result in binding.handler(ToolCall(name=binding.spec.name, args=args))][0]


def test_asking_and_building_get_the_course_chat_confirmed_gets_ordinary_chat() -> None:
    assert ccs.use_case(ASKING) == ccs.use_case(REVIEW) == AIUseCase.COURSE_CHAT
    assert ccs.use_case(CONFIRMED) == AIUseCase.TEXT_CHAT
    assert ccs.prompt_vars(CONFIRMED) is None
    variables = ccs.prompt_vars(ASKING)
    assert variables is not None
    assert variables["settings"] == "课程体量：中度（知识点 11 到 20 个）\n排期：每周一、周二、周三、周四、周五学；一共 1 个月"
    assert variables["slot_table"].endswith("还空着：主题、范围、目的、深度、起点、讲解风格")


@pytest.mark.parametrize(
    ("course_turn", "says"),
    [
        (ASKING, "还没有交接"),
        (DRAWING, "现在在「画知识地图」这一步"),
        (FAILED, "「排课」这一步生成失败了（原因代码：ai_timeout）"),
        (REVIEW, "课程已经生成好了"),
    ],
)
def test_the_progress_line(course_turn: CourseTurn, says: str) -> None:
    line = ccs.course_state(course_turn)
    assert says in line and "$" not in line


def test_tools_by_stage() -> None:
    asking = tools(ASKING)
    assert {"ask_questionnaire", "write_course_slots", "start_course_generation"} <= set(asking)
    assert "read_course_outline" not in asking
    # The questionnaire is the generic one: a question is a title, options, multiple.
    question = asking["ask_questionnaire"].spec.parameters["properties"]["questions"]["items"]["properties"]
    assert set(question) == {"title", "options", "multiple"}
    # The hand-over takes no arguments: it reads the slot table.
    assert asking["start_course_generation"].spec.parameters == {"type": "object", "properties": {}}
    slot = asking["write_course_slots"].spec.parameters["properties"]["slots"]["items"]["properties"]["slot"]
    assert slot["enum"] == ["主题", "范围", "目的", "深度", "起点", "讲解风格"]

    # Handed over: the table is closed.
    drawing = tools(DRAWING)
    assert "write_course_slots" not in drawing and "read_course_outline" not in drawing
    assert {"ask_questionnaire", "start_course_generation"} <= set(drawing)
    review = tools(REVIEW)
    assert {"start_course_generation", "read_course_outline"} <= set(review) and "write_course_slots" not in review
    confirmed = tools(CONFIRMED)
    assert "read_course_outline" in confirmed
    assert not {"start_course_generation", "write_course_slots"} & set(confirmed)
    assert "load_skill" in confirmed  # ordinary chat tools stay


def test_submitted_questions_get_their_numbers_across_questionnaires() -> None:
    second = {
        "type": "questionnaire_answer",
        "questionnaireId": "qn2",
        "questions": [
            {"id": "q1", "title": "想练哪几类？", "options": ["a", "b"], "multiple": True},
            {"id": "q2", "title": "还有别的吗？", "options": ["a", "b"], "multiple": False},
        ],
        "answers": {"q1": ["a", "b"], "q2": []},
    }
    questions = ccs.submitted_questions([answer_tool("lin"), second])
    assert [q.ref for q in questions] == ["1.1", "1.2", "1.3", "2.1", "2.2"]
    assert [q.key for q in questions][-2:] == ["qn2:q1", "qn2:q2"]
    assert (questions[0].title, questions[0].answers) == ("学到什么程度算够？", ("会做课本上的常规题",))
    assert questions[3].answers == ("a", "b") and questions[4].answers == ()


async def test_writing_slots_edits_the_turns_state_and_returns_the_whole_table() -> None:
    slots = state(answer_tool("lin"))
    handler = tools(turn("asking", slots=slots))["write_course_slots"]

    first = await call(handler, s.stated("lin"))
    assert first.response["status"] == "ok" and first.response["missing"] == ["深度", "起点", "讲解风格"]
    assert "主题：高中物理（用户自己说的）" in first.response["table"]
    # Later turns are shown the status and what was missing, not the table.
    assert first.record == {"status": "ok", "missing": ["深度", "起点", "讲解风格"]}
    assert first.card is None and not first.end_turn

    second = await call(handler, s.from_questions("lin"))
    assert second.response["missing"] == [] and slots.missing() == []
    assert "深度：学到什么程度算够？ → 会做课本上的常规题（问卷 1.1）" in slots.text()
    # Nothing was written to a row: the edits wait on the turn's state.
    assert slots.table == {} and set(slots.changes.put) >= {"slot:主题", "slot:深度", "used:qn1:q1"}


async def test_a_refused_write_changes_nothing_and_says_why() -> None:
    slots = state(answer_tool("lin"))
    handler = tools(turn("asking", slots=slots))["write_course_slots"]
    refused = await call(handler, {"slots": [{"slot": "主题", "answer": "物理"}, {"slot": "深度", "from_question": "9.9"}]})
    assert refused.response["status"] == "invalid" and "没有 9.9 这道题" in refused.response["errors"][0]["msg"]
    assert "instruction" in refused.response and "instruction" not in refused.record
    assert not slots.changes and slots.missing() == list(ccs.course_builder.SLOTS)


async def test_what_a_turn_hands_to_the_write() -> None:
    assert ccs.slot_changes(None) == (None, [])
    assert ccs.slot_changes(CONFIRMED) == (None, [])
    assert ccs.slot_changes(turn("asking", slots=state())) == (None, [])  # nothing edited: the table is left alone

    slots = SlotState(
        table={"slot:主题": {"answer": "物理"}, "slot:深度": {"answer": "会做题"}},
        questions=ccs.submitted_questions([answer_tool("lin")]),
    )
    handler = tools(turn("asking", slots=slots))["write_course_slots"]
    await call(handler, {"clear": ["深度"], "slots": [{"slot": "起点", "from_question": "1.2"}]})
    put, remove = ccs.slot_changes(turn("asking", slots=slots))
    # Only what this turn touched: the row's other keys are not in it.
    assert put == {"slot:起点": {"from": "qn1:q2"}, "used:qn1:q2": True}
    assert remove == ["slot:深度"]


async def test_no_hand_over_on_the_first_turn() -> None:
    first = await call(tools(ASKING, is_new=True)["start_course_generation"], {})
    assert first.response["status"] == "rejected" and first.card is None
    assert "第一轮" in first.response["instruction"]
