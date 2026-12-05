"""What a chat turn writes besides its two messages, without database or
network: the record of the tools it called (an interrupted turn's too), and
a course conversation's edits to its slot table. The facade is a stand-in
that runs the turn's real tool handlers; persist_turn is swapped for a list.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest

from ai import AIChunk, ToolCall
from core.config import settings
from services import chat_service, conversation_service
from services import course_conversation_service as ccs
from services.chat_service import TurnContext
from services.course_builder import BuildView, CourseSettings
from services.course_conversation_service import CourseTurn, SlotState

Step = list[str | tuple[str, dict[str, Any]]]  # text pieces and (tool, args) calls of one model response


class Facade:
    """Plays the scripted model responses against the tools bound for the
    turn, as the real facade does: text as deltas, then the tool calls one
    after another; a card goes out as a `tool` chunk, and a tool that ends
    the turn stops it."""

    def __init__(self, steps: list[Step], *, fails: bool = False) -> None:
        self.steps = steps
        self.fails = fails  # the model fails after the scripted steps
        self.messages: list[Any] = []

    async def stream_chat(self, _use_case: Any, messages: list[Any], **kwargs: Any) -> AsyncIterator[AIChunk]:
        self.messages = messages
        tools = {binding.spec.name: binding for binding in kwargs["tools"]}
        said = 0
        ended = False
        for number, step in enumerate(self.steps, start=1):
            for item in step:
                if isinstance(item, str):
                    said += len(item)
                    yield AIChunk(kind="delta", text=item)
                    continue
                name, args = item
                async for result in tools[name].handler(ToolCall(name=name, args=args, step=number, at=said)):
                    if result.card is not None:
                        yield AIChunk(kind="tool", tool=result.card, fallback_text=result.fallback_text)
                    ended = ended or result.end_turn
            if ended:
                break
        if self.fails and not ended:
            yield AIChunk(kind="error", error_code="ai_timeout")
            return
        yield AIChunk(kind="done", raw_parts={"m": 1})


@pytest.fixture
def persisted(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    async def persist_turn(**kwargs: Any) -> None:
        rows.append(kwargs)

    monkeypatch.setattr(conversation_service, "persist_turn", persist_turn)
    return rows


def context(**extra: Any) -> TurnContext:
    return TurnContext(
        conversation_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        user_content="想学点东西",
        user_sent_at=datetime.now(UTC),
        history=[],
        **extra,
    )


async def run(monkeypatch: pytest.MonkeyPatch, steps: list[Step], turn: TurnContext, *, fails: bool = False) -> list[AIChunk]:
    monkeypatch.setattr(chat_service, "ai_client", Facade(steps, fails=fails))
    return [chunk async for chunk in chat_service.stream_turn(turn)]


ASK = ("ask_questionnaire", {"questions": [{"title": "掌握到什么程度？", "options": ["刚入门", "很熟"]}]})


async def test_a_turn_without_tools_writes_no_record_and_leaves_the_table_alone(monkeypatch, persisted) -> None:
    await run(monkeypatch, [["你好。"]], context())
    assert persisted[0]["tool_log"] is None
    assert persisted[0]["requirements_put"] is None and persisted[0]["requirements_remove"] == []


async def test_every_call_is_written_with_what_later_turns_are_shown(monkeypatch, persisted) -> None:
    await run(monkeypatch, [[("load_skill", {"skill": "desmos-graphing"})], ["说明看过了，", ("load_skill", {"skill": "nope"})], ["就这样。"]], context())
    log = persisted[0]["tool_log"]
    assert set(log) == {"calls"}
    first, second = log["calls"]
    assert (first["tool"], first["args"], first["step"], first["at"]) == ("load_skill", {"skill": "desmos-graphing"}, 1, 0)
    # The skill's full text went to this turn's model, not into the record.
    assert first["result"]["status"] == "loaded" and "skill" not in first["result"] and "note" in first["result"]
    assert (second["step"], second["at"], second["result"]["status"]) == (2, 6, "unknown_skill")
    assert persisted[0]["assistant_content"] == "说明看过了，就这样。"


async def test_a_turn_that_only_sent_a_card_is_marked_silent(monkeypatch, persisted) -> None:
    monkeypatch.setattr(settings, "chat_questionnaire_enabled", True)
    out = await run(monkeypatch, [[ASK], ["不该出现"]], context())
    assert [c.kind for c in out] == ["tool", "delta", "done"]
    assert persisted[0]["assistant_content"] == "请先回答下面几个问题。"
    log = persisted[0]["tool_log"]
    # The fallback sentence is the message's text, not the model's words.
    assert log["silent"] is True and [c["tool"] for c in log["calls"]] == ["ask_questionnaire"]
    assert log["calls"][0]["result"] == {"status": "sent", "questionnaireId": persisted[0]["tool_ref"]["questionnaireId"]}


async def test_text_before_the_card_is_the_models_own(monkeypatch, persisted) -> None:
    monkeypatch.setattr(settings, "chat_questionnaire_enabled", True)
    await run(monkeypatch, [["先问一件事。", ASK]], context())
    log = persisted[0]["tool_log"]
    assert "silent" not in log and log["calls"][0]["at"] == 6


async def test_an_interrupted_turn_keeps_the_record_of_what_already_ran(monkeypatch, persisted) -> None:
    monkeypatch.setattr(chat_service, "ai_client", Facade([[("load_skill", {"skill": "desmos-graphing"})], ["说到一半", "就停了"]]))
    stream = chat_service.stream_turn(context())
    assert (await anext(stream)).text == "说到一半"
    await stream.aclose()
    assert persisted[0]["assistant_content"] == "说到一半"
    assert [c["tool"] for c in persisted[0]["tool_log"]["calls"]] == ["load_skill"]


# ---------- the slot table of a course conversation ----------

LIN = CourseSettings(volume="medium")
WRITE = ("write_course_slots", {"slots": [{"slot": "范围", "answer": "必修一"}], "clear": ["深度"]})


async def test_an_existing_conversation_hands_over_only_this_turns_edits(monkeypatch, persisted) -> None:
    row_table = {"slot:主题": {"answer": "物理"}, "slot:深度": {"answer": "会做题"}}
    course = CourseTurn(settings=LIN, stage="asking", course_id=None, build=None, slots=SlotState(table=row_table, questions=[]))
    await run(monkeypatch, [[WRITE], ["记下了。"]], context(course=course))
    # Keys to put and keys to remove; 主题, which the turn did not touch, is
    # not in it: the database merges these onto whatever the row holds then.
    assert persisted[0]["requirements_put"] == {"slot:范围": {"answer": "必修一"}}
    assert persisted[0]["requirements_remove"] == ["slot:深度"]
    record = persisted[0]["tool_log"]["calls"][0]
    assert record["result"] == {"status": "ok", "missing": ["目的", "深度", "起点", "讲解风格"]}


async def test_a_new_conversation_is_written_with_the_table_its_first_turn_made(monkeypatch, persisted) -> None:
    course = ccs.new_course_turn(LIN)
    turn = context(course=course, new_conversation_title="想学物理", new_conversation_course_settings=LIN.model_dump(mode="json"))
    await run(monkeypatch, [[("write_course_slots", {"slots": [{"slot": "主题", "answer": "物理"}]})], ["还要问几件事。"]], turn)
    assert persisted[0]["requirements_put"] == {"slot:主题": {"answer": "物理"}}
    assert persisted[0]["new_conversation_title"] == "想学物理"


async def test_a_course_turn_that_wrote_nothing_leaves_the_table_alone(monkeypatch, persisted) -> None:
    course = CourseTurn(settings=LIN, stage="asking", course_id=None, build=None, slots=SlotState(table={"slot:主题": {"answer": "物理"}}, questions=[]))
    await run(monkeypatch, [["随便聊聊。"]], context(course=course))
    assert persisted[0]["requirements_put"] is None and persisted[0]["requirements_remove"] == []
    refused = context(course=CourseTurn(settings=LIN, stage="asking", course_id=None, build=None, slots=SlotState(table={}, questions=[])))
    await run(monkeypatch, [[("write_course_slots", {"slots": [{"slot": "兴趣", "answer": "x"}]})], ["填错了。"]], refused)
    assert persisted[1]["requirements_put"] is None
    assert persisted[1]["tool_log"]["calls"][0]["result"]["status"] == "invalid"


# ---------- a course conversation after the hand-over ----------

COURSE = uuid.uuid4()
REVISE = ("revise_course", {})
WORDS = "把标题改得口语一点"


def built(step: str, status: str) -> BuildView:
    return BuildView(course_id=COURSE, conversation_id=uuid.uuid4(), step=step, status=status, error=None, updated_at=datetime.now(UTC))  # type: ignore[arg-type]


def course_turn(stage: str, build: BuildView, **more: Any) -> TurnContext:
    course = CourseTurn(settings=LIN, stage=stage, course_id=COURSE, build=build, slots=SlotState(table={}, questions=[]), **more)  # type: ignore[arg-type]
    return context(course=course, launch=lambda *_: None)


RUN = uuid.uuid4()
REVISE_CARD = ccs.course_card(COURSE, run_id=RUN, kind="revise")


def revision_starts(monkeypatch: pytest.MonkeyPatch, code: str | None = None) -> list[str]:
    """revise_course against a stand-in for the build: `code` None starts
    it (the run's course card comes back)."""
    started: list[str] = []

    async def start(*, words: str, **_: Any) -> dict[str, Any] | str:
        started.append(words)
        return code if code is not None else REVISE_CARD

    monkeypatch.setattr(ccs, "_start_revision", start)
    return started


def build_reads_as(monkeypatch: pytest.MonkeyPatch, build: BuildView | None) -> None:
    async def build_now(**_: Any) -> BuildView | None:
        return build

    monkeypatch.setattr(ccs, "build_now", build_now)


@pytest.mark.parametrize("fails", [True, False])
async def test_a_turn_that_started_a_revision_is_written_whatever_the_model_does_next(monkeypatch, persisted, fails: bool) -> None:
    """The model fails after revise_course, or ends without a word: the
    user's words, the run's course card and a fallback sentence are in the
    conversation, and the turn ends with done."""
    started = revision_starts(monkeypatch)
    turn = course_turn("review", built("review", "waiting_user"), words=WORDS)
    out = await run(monkeypatch, [[REVISE]], turn, fails=fails)

    assert started == [WORDS]
    assert [c.kind for c in out] == ["tool", "delta", "done"]
    assert out[0].tool == REVISE_CARD and out[1].text == ccs.REVISION_STARTED_TEXT
    assert len(persisted) == 1 and persisted[0]["user_content"] == turn.user_content
    assert persisted[0]["assistant_content"] == ccs.REVISION_STARTED_TEXT and persisted[0]["tool_ref"] == REVISE_CARD
    log = persisted[0]["tool_log"]
    assert log["silent"] is True and [(c["tool"], c["result"]["status"]) for c in log["calls"]] == [("revise_course", "started")]


async def test_a_started_revision_keeps_what_the_model_said_before_it_failed(monkeypatch, persisted) -> None:
    revision_starts(monkeypatch)
    out = await run(monkeypatch, [[REVISE], ["好，开始"]], course_turn("review", built("review", "waiting_user"), words=WORDS), fails=True)
    assert [c.kind for c in out] == ["tool", "delta", "done"] and out[1].text == "好，开始"
    assert persisted[0]["assistant_content"] == "好，开始" and "silent" not in persisted[0]["tool_log"]
    assert persisted[0]["tool_ref"] == REVISE_CARD


async def test_a_revision_turn_ends_without_the_questionnaire(monkeypatch, persisted) -> None:
    """The run's card is the turn's one card: the program adds no questionnaire."""
    revision_starts(monkeypatch)
    build_reads_as(monkeypatch, built("review", "waiting_user"))
    out = await run(monkeypatch, [[REVISE], ["好，开始改了。"]], course_turn("review", built("review", "waiting_user"), words=WORDS))
    assert [c.kind for c in out] == ["tool", "delta", "done"] and persisted[0]["tool_ref"] == REVISE_CARD


# ---------- 再试一次: the program sends the run's card before the model speaks ----------

RETRY_CARD = ccs.course_card(COURSE, run_id=uuid.uuid4(), kind="retry")


def retried(**more: Any) -> TurnContext:
    """The turn after the user picked 再试一次: the run started before it."""
    turn = course_turn("building", built("draw_map", "running"))
    turn.executed_text = "已经重新开始生成。"
    turn.leading_card = RETRY_CARD
    return turn


async def test_the_retry_turn_starts_with_the_runs_course_card(monkeypatch, persisted) -> None:
    build_reads_as(monkeypatch, built("draw_map", "running"))
    out = await run(monkeypatch, [["好，重新开始了。"]], retried())
    assert [c.kind for c in out] == ["tool", "delta", "done"] and out[0].tool == RETRY_CARD
    assert persisted[0]["tool_ref"] == RETRY_CARD and persisted[0]["assistant_content"] == "好，重新开始了。"
    assert persisted[0]["tool_log"] is None  # the program's card: no tool call of the model's


async def test_the_retry_turn_is_written_with_its_card_when_the_model_fails(monkeypatch, persisted) -> None:
    out = await run(monkeypatch, [], retried(), fails=True)
    assert [c.kind for c in out] == ["tool", "delta", "done"]
    assert out[0].tool == RETRY_CARD and out[1].text == "已经重新开始生成。"
    assert persisted[0]["tool_ref"] == RETRY_CARD and persisted[0]["assistant_content"] == "已经重新开始生成。"


async def test_the_programs_card_is_the_turns_one_card(monkeypatch, persisted) -> None:
    """Whatever else would send a card on that turn is refused."""
    build_reads_as(monkeypatch, built("draw_map", "running"))
    graph = ("render_desmos_graph", {"expressions": [{"latex": "y=x"}]})
    # The first call is handed the drawing spec; the second would draw.
    await run(monkeypatch, [[graph], [graph], ["图这一轮发不了。"]], retried())
    calls = persisted[0]["tool_log"]["calls"]
    assert [(c["tool"], c["result"]["status"]) for c in calls] == [("render_desmos_graph", "spec_required"), ("render_desmos_graph", "rejected")]
    assert persisted[0]["tool_ref"] == RETRY_CARD


async def test_a_revision_that_did_not_start_changes_nothing_about_a_failed_turn(monkeypatch, persisted) -> None:
    revision_starts(monkeypatch, "resource_busy")
    out = await run(monkeypatch, [[REVISE]], course_turn("review", built("review", "waiting_user"), words=WORDS), fails=True)
    assert out[-1].kind == "error" and persisted == []


async def test_a_run_that_ended_during_the_turn_gets_its_questionnaire_from_this_turn(monkeypatch, persisted) -> None:
    """The turn started while the course was being drawn (no decision tool);
    by its end the closing turn is written. The build is read again, and the
    questionnaire goes out with this turn's answer."""
    build_reads_as(monkeypatch, built("review", "waiting_user"))
    out = await run(monkeypatch, [["还在生成，稍等一下。"]], course_turn("building", built("draw_map", "running")))
    assert [c.kind for c in out] == ["delta", "tool", "done"]
    card = persisted[0]["tool_ref"]
    assert card["questions"][0]["options"] == ["确认，就按这一版", "先不确认，我再看看"]
    call = persisted[0]["tool_log"]["calls"][-1]
    assert (call["tool"], call["result"]["kind"], call["result"]["questionnaireId"]) == ("ask_course_decision", "review", card["questionnaireId"])
    assert call["at"] == len("还在生成，稍等一下。") and persisted[0]["assistant_content"] == "还在生成，稍等一下。"


async def test_a_turn_that_ends_while_a_run_is_going_on_sends_no_questionnaire(monkeypatch, persisted) -> None:
    build_reads_as(monkeypatch, built("revise", "running"))  # started at review; a revision runs by its end
    out = await run(monkeypatch, [["好的。"]], course_turn("review", built("review", "waiting_user")))
    assert [c.kind for c in out] == ["delta", "done"] and persisted[0]["tool_ref"] is None
