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


def build(step: str, status: str, code: str | None = None, **more: Any) -> BuildView:
    return BuildView(
        course_id=COURSE,
        conversation_id=uuid.uuid4(),
        step=step,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        error=BuildError(code=code, problems=[]) if code else None,
        updated_at=datetime.now(UTC),
        **more,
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


def turn(stage: str, built: BuildView | None = None, slots: SlotState | None = None, **more: Any) -> CourseTurn:
    return CourseTurn(settings=LIN, stage=stage, course_id=COURSE if built else None, build=built, slots=slots, **more)  # type: ignore[arg-type]


ASKING = ccs.new_course_turn(LIN)
DRAWING = turn("building", build("draw_map", "running"), state())
FAILED = turn("failed", build("arrange_syllabus", "failed", "ai_timeout"), state())
REVIEW = turn("review", build("review", "waiting_user"), state())
REVISING = turn("building", build("revise", "running", revisions_done=1, revision_request="标题口语一点"), state())
REVISE_FAILED = turn("failed", build("revise", "failed", "ai_timeout", revision_request="标题口语一点"), state())
CLOSING = turn("building", build("review", "running"), state())
CONFIRMED = turn("confirmed", build("done", "done"))


def turn_tools(course_turn: CourseTurn, *, is_new: bool = False) -> tuple[dict[str, Any], ccs.TurnState]:
    bindings, turn_state = ccs.turn_tools(
        course_turn, user_id=uuid.uuid4(), conversation_id=uuid.uuid4(), is_new=is_new, user_tool=None, launch=lambda *_: None
    )
    return {binding.spec.name: binding for binding in bindings}, turn_state


def tools(course_turn: CourseTurn, *, is_new: bool = False) -> dict[str, Any]:
    return turn_tools(course_turn, is_new=is_new)[0]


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
    ("course_turn", "part"),
    [(ASKING, "【六项】"), (DRAWING, "【现在：系统正在生成或修改课程】"), (CLOSING, "【现在：系统正在生成或修改课程】"),
     (REVIEW, "【现在：课程生成好了，等用户过目】"), (FAILED, "【现在：生成或修改没有成功】")],
)
def test_the_sop_gets_the_part_of_the_stage(course_turn: CourseTurn, part: str) -> None:
    variables = ccs.prompt_vars(course_turn)
    assert variables is not None and variables["stage_guide"].startswith(part)


@pytest.mark.parametrize(
    ("course_turn", "says"),
    [
        (ASKING, "还没有交接"),
        (DRAWING, "现在在「画知识地图」这一步"),
        (CLOSING, "课程内容已经生成好了，系统正在准备"),
        (REVISING, "这是第 2 次修改，最多可以改 5 次。\n修改意见（原文）：标题口语一点"),
        (FAILED, "停在「排课」这一步，原因代码 ai_timeout"),
        (REVISE_FAILED, "按修改意见修改没有成功（原因代码 ai_timeout），课程还是上一版。"),
        (REVIEW, "课程生成好了，等用户过目。还没有改过，最多可以改 5 次。"),
    ],
)
def test_the_progress_line(course_turn: CourseTurn, says: str) -> None:
    line = ccs.course_state(course_turn)
    assert says in line and "$" not in line


def test_the_progress_says_what_the_program_just_did() -> None:
    kept = turn(
        "review", build("review", "waiting_user"), state(), decision=ccs.course_builder.read_decision("revise_failed", ["不改了，用上一版"])
    )
    assert ccs.course_state(kept).endswith("用户刚在问卷里选了「不改了，用上一版」。这次修改不做了，课程还是上一版。")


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

    # Handed over: no slot table, no generic questionnaire, no hand-over.
    course_tools = {"ask_questionnaire", "write_course_slots", "start_course_generation"}
    drawing = tools(DRAWING)
    assert not course_tools & set(drawing) and not {"read_course_outline", "ask_course_decision"} & set(drawing)
    assert "read_course_outline" in tools(REVISING) and "ask_course_decision" not in tools(REVISING)
    review = tools(REVIEW)
    assert {"read_course_outline", "ask_course_decision"} <= set(review) and not course_tools & set(review)
    assert "revise_course" not in review  # nothing the user wrote himself on this turn
    typed = tools(turn("review", build("review", "waiting_user"), state(), words="标题口语一点"))
    assert "revise_course" in typed
    failed = tools(FAILED)
    assert "ask_course_decision" in failed and not {"revise_course", "read_course_outline"} & set(failed)
    assert {"ask_course_decision", "read_course_outline"} <= set(tools(REVISE_FAILED))
    confirmed = tools(CONFIRMED)
    assert "read_course_outline" in confirmed
    assert not course_tools & set(confirmed) and "ask_course_decision" not in confirmed
    assert "load_skill" in confirmed  # ordinary chat tools stay


def held(stage: str, built: BuildView, kind: str, option: str) -> CourseTurn:
    return turn(stage, built, state(), decision=ccs.course_builder.read_decision(kind, [option]))  # type: ignore[arg-type]


def test_no_decision_tool_right_after_the_user_said_not_yet() -> None:
    not_yet = tools(held("review", build("review", "waiting_user"), "review", "先不确认，我再看看"))
    assert "read_course_outline" in not_yet and not {"ask_course_decision", "revise_course"} & set(not_yet)
    no_retry = tools(held("failed", build("draw_map", "failed", "ai_timeout"), "retry", "先不试了"))
    assert not {"ask_course_decision", "revise_course", "read_course_outline"} & set(no_retry)


def test_the_fallback_after_trying_again_says_what_started() -> None:
    read = ccs.course_builder.read_decision
    assert ccs.executed_text("retry", read("retry", ["再试一次"]), LIN) == "已经重新开始生成。"
    assert ccs.executed_text("revise_failed", read("revise_failed", ["再试一次"]), LIN) == "已经重新开始修改。"
    assert ccs.executed_text("revise_failed", read("revise_failed", ["不改了，用上一版"]), LIN) == "好的，这次不改了，课程还是上一版。"


def test_the_revision_takes_what_the_user_wrote_himself() -> None:
    read = ccs.course_builder.read_decision
    assert ccs.words_of(typed="自由落体那部分先不要，开学不讲。", decision=None) == ("自由落体那部分先不要，开学不讲。", "typed")
    assert ccs.words_of(typed=None, decision=read("review", [" 标题口语一点 "])) == ("标题口语一点", "questionnaire")
    assert ccs.words_of(typed=None, decision=read("review", ["确认，就按这一版"])) == (None, "questionnaire")
    assert ccs.words_of(typed=None, decision=read("review", ["先不确认，我再看看"])) == (None, "questionnaire")


SENT_BY_COURSE = {"tool": "ask_course_decision", "args": {}, "result": {"status": "sent", "kind": "review", "questionnaireId": "q-1"}}
SENT_GENERIC = {"tool": "ask_questionnaire", "args": {"questions": []}, "result": {"status": "sent", "questionnaireId": "q-1"}}
REVIEW_CARD = {"questionnaireId": "q-1", "questions": [{"id": "q1", "title": "这版课程可以吗？", "options": ["确认，就按这一版", "先不确认，我再看看"]}]}


def test_only_the_course_tools_questionnaire_is_a_decision() -> None:
    assert ccs.decision_of(SENT_BY_COURSE) == "review"
    assert ccs.decision_of(SENT_GENERIC) is None  # same options, sent by the generic tool
    assert ccs.decision_of(None) is None
    assert ccs.decision_of({**SENT_BY_COURSE, "result": {"status": "sent", "kind": "nonsense"}}) is None


async def test_answers_that_make_the_program_do_nothing() -> None:
    """No database is touched: nothing is carried out for these."""

    async def answer(call: dict[str, Any], value: str) -> Any:
        return await ccs.take_decision(
            None,  # type: ignore[arg-type]
            user_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            settings_json={"volume": "medium"},
            card=REVIEW_CARD,
            call=call,
            answers={"q1": [value]},
            launch=None,
        )

    assert await answer(SENT_GENERIC, "确认，就按这一版") is None
    own = await answer(SENT_BY_COURSE, "把标题改得口语一点")
    assert own.decision.choice == "own_words" and own.fallback_text is None and own.note is None
    held = await answer(SENT_BY_COURSE, "先不确认，我再看看")
    assert held.decision.choice == "hold" and held.fallback_text is None


@pytest.mark.parametrize(
    ("course_turn", "kind"),
    [(REVIEW, "review"), (FAILED, "retry"), (REVISE_FAILED, "revise_failed"), (DRAWING, None), (CLOSING, None), (CONFIRMED, None)],
)
def test_the_questionnaire_a_stage_asks(course_turn: CourseTurn, kind: str | None) -> None:
    assert course_turn.decision_kind == kind


def build_is(monkeypatch: pytest.MonkeyPatch, built: BuildView | None) -> list[int]:
    """What the build reads as when a turn ends; the list counts the reads."""
    reads: list[int] = []

    async def build_now(**_: Any) -> BuildView | None:
        reads.append(1)
        return built

    monkeypatch.setattr(ccs, "build_now", build_now)
    return reads


async def test_the_program_sends_the_questionnaire_when_the_turn_did_not(monkeypatch: pytest.MonkeyPatch) -> None:
    build_is(monkeypatch, REVIEW.build)
    _, review = turn_tools(REVIEW)
    sent = await ccs.program_card(review, step=2, at=10)
    assert sent is not None
    card, entry, fallback = sent
    assert card["questions"][0]["options"] == ["确认，就按这一版", "先不确认，我再看看"]
    assert entry == {"tool": "ask_course_decision", "args": {}, "result": {"status": "sent", "kind": "review", "questionnaireId": card["questionnaireId"]}, "step": 2, "at": 10}
    assert fallback.startswith("课程好了")
    assert await ccs.program_card(review, step=3, at=0) is None  # one card a turn
    build_is(monkeypatch, FAILED.build)
    _, failed = turn_tools(FAILED)
    sent = await ccs.program_card(failed, step=1, at=0)
    assert sent is not None and "停在「排课」这一步" in sent[2]


async def test_where_the_course_stands_is_read_again_when_the_turn_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    """The turn's start does not decide: a run may end while the turn goes on."""
    # Started while drawing; the closing turn was written meanwhile.
    build_is(monkeypatch, REVIEW.build)
    _, drawing = turn_tools(DRAWING)
    sent = await ccs.program_card(drawing, step=1, at=0)
    assert sent is not None and sent[1]["result"]["kind"] == "review"
    # Started while drawing; the run failed meanwhile.
    build_is(monkeypatch, FAILED.build)
    _, drawing = turn_tools(DRAWING)
    sent = await ccs.program_card(drawing, step=1, at=0)
    assert sent is not None and sent[1]["result"]["kind"] == "retry" and "停在「排课」这一步" in sent[2]
    # Started at review; a revision is running now (started elsewhere).
    build_is(monkeypatch, REVISING.build)
    _, review = turn_tools(REVIEW)
    assert await ccs.program_card(review, step=1, at=0) is None
    # Confirmed meanwhile, or the course gone.
    for now in (CONFIRMED.build, None):
        build_is(monkeypatch, now)
        _, review = turn_tools(REVIEW)
        assert await ccs.program_card(review, step=1, at=0) is None


async def test_no_program_questionnaire_when_it_is_not_due(monkeypatch: pytest.MonkeyPatch) -> None:
    build_is(monkeypatch, DRAWING.build)
    _, drawing = turn_tools(DRAWING)
    assert await ccs.program_card(drawing, step=1, at=0) is None  # still running: nothing to decide
    reads = build_is(monkeypatch, REVIEW.build)
    _, holding = turn_tools(held("review", build("review", "waiting_user"), "review", "先不确认，我再看看"))
    assert await ccs.program_card(holding, step=1, at=0) is None  # he just said not yet
    _, revising = turn_tools(REVIEW)
    revising.revision_started = True
    assert await ccs.program_card(revising, step=1, at=0) is None  # a revision started
    _, sent = turn_tools(REVIEW)
    sent.ctx.card_emitted = True
    assert await ccs.program_card(sent, step=1, at=0) is None  # the course chat sent it
    # Before the hand-over and after confirming there is nothing to watch.
    for settled in (ASKING, CONFIRMED):
        _, other = turn_tools(settled)
        assert await ccs.program_card(other, step=1, at=0) is None
    assert reads == []  # none of these read the build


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
