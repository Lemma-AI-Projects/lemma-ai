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
from services.course_builder import CourseSettings
from services.course_conversation_service import CourseTurn, SlotState

Step = list[str | tuple[str, dict[str, Any]]]  # text pieces and (tool, args) calls of one model response


class Facade:
    """Plays the scripted model responses against the tools bound for the
    turn, as the real facade does: text as deltas, then the tool calls one
    after another; a card goes out as a `tool` chunk, and a tool that ends
    the turn stops it."""

    def __init__(self, steps: list[Step]) -> None:
        self.steps = steps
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


async def run(monkeypatch: pytest.MonkeyPatch, steps: list[Step], turn: TurnContext) -> list[AIChunk]:
    monkeypatch.setattr(chat_service, "ai_client", Facade(steps))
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
