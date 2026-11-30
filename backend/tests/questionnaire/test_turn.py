"""The questionnaire inside a chat turn, without database or network: the
tool binding and its switch, the one-card rule, and stream_turn's fallback
sentence and persistence (persist_turn swapped for a list)."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest

from ai import AIChunk, ToolCall
from core.config import settings
from services import chat_service, conversation_service
from services.chat_service import TurnContext
from services.conversation_tool_service import TurnToolContext, build_global_tools

SLOTS = ("主题", "范围", "目的", "深度", "起点", "讲解风格")
ARGS = {"questions": [{"title": "掌握到什么程度？", "options": ["刚入门", "很熟"]}]}


def names(bindings: list) -> list[str]:
    return [b.spec.name for b in bindings]


async def call(binding: Any, args: dict) -> Any:
    return [result async for result in binding.handler(ToolCall(name=binding.spec.name, args=args))][0]


def test_the_switch_decides_in_ordinary_chat_and_the_course_chat_always_has_it(monkeypatch) -> None:
    monkeypatch.setattr(settings, "chat_questionnaire_enabled", False)
    assert "ask_questionnaire" not in names(build_global_tools(user_id=uuid.uuid4(), conversation_id=None))
    course = build_global_tools(user_id=uuid.uuid4(), conversation_id=None, questionnaire_slots=SLOTS)
    spec = course[-1].spec
    assert spec.name == "ask_questionnaire"
    assert spec.parameters["properties"]["questions"]["items"]["properties"]["slot"]["enum"] == list(SLOTS)

    monkeypatch.setattr(settings, "chat_questionnaire_enabled", True)
    plain = build_global_tools(user_id=uuid.uuid4(), conversation_id=None)
    assert names(plain)[-1] == "ask_questionnaire"
    assert "slot" not in plain[-1].spec.parameters["properties"]["questions"]["items"]["properties"]


async def test_the_handler_sends_one_card_and_ends_the_turn(monkeypatch) -> None:
    monkeypatch.setattr(settings, "chat_questionnaire_enabled", True)
    ctx = TurnToolContext()
    tool = build_global_tools(user_id=uuid.uuid4(), conversation_id=None, ctx=ctx)[-1]

    invalid = await call(tool, {"questions": []})
    assert invalid.response["status"] == "invalid" and invalid.card is None and not ctx.card_emitted

    sent = await call(tool, ARGS)
    assert sent.end_turn and sent.fallback_text == "请先回答下面几个问题。"
    assert sent.card["type"] == "questionnaire" and sent.card["questions"][0]["id"] == "q1"
    assert sent.response == {"status": "sent", "questionnaireId": sent.card["questionnaireId"]}
    assert ctx.card_emitted

    again = await call(tool, ARGS)
    assert again.response["status"] == "rejected" and again.card is None


# ---------- stream_turn ----------


class FakeFacade:
    def __init__(self, chunks: list[AIChunk]) -> None:
        self.chunks = chunks
        self.kwargs: dict[str, Any] = {}

    async def stream_chat(self, *_args: Any, **kwargs: Any) -> AsyncIterator[AIChunk]:
        self.kwargs = kwargs
        for chunk in self.chunks:
            yield chunk


CARD = {"type": "questionnaire", "questionnaireId": "x", "questions": []}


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


def tool_chunk(fallback: str | None = "请先回答下面几个问题。") -> AIChunk:
    return AIChunk(kind="tool", tool=CARD, fallback_text=fallback)


async def test_a_silent_card_turn_gets_the_fallback_sentence(monkeypatch, persisted) -> None:
    facade = FakeFacade([tool_chunk(), AIChunk(kind="usage"), AIChunk(kind="done", raw_parts={"m": 1})])
    monkeypatch.setattr(chat_service, "ai_client", facade)
    out = [chunk async for chunk in chat_service.stream_turn(context())]

    assert [c.kind for c in out] == ["tool", "usage", "delta", "done"]
    assert out[2].text == "请先回答下面几个问题。"
    assert len(persisted) == 1
    assert persisted[0]["assistant_content"] == "请先回答下面几个问题。"
    assert persisted[0]["tool_ref"] == CARD and persisted[0]["raw_parts"] == {"m": 1}


async def test_text_before_the_card_is_kept_and_no_sentence_is_added(monkeypatch, persisted) -> None:
    facade = FakeFacade([AIChunk(kind="delta", text="先问几件事。"), tool_chunk(), AIChunk(kind="done")])
    monkeypatch.setattr(chat_service, "ai_client", facade)
    out = [chunk async for chunk in chat_service.stream_turn(context())]

    assert [c.kind for c in out] == ["delta", "tool", "done"]
    assert persisted[0]["assistant_content"] == "先问几件事。"


async def test_a_stop_after_the_card_still_keeps_the_turn(monkeypatch, persisted) -> None:
    facade = FakeFacade([tool_chunk(), AIChunk(kind="done")])
    monkeypatch.setattr(chat_service, "ai_client", facade)
    stream = chat_service.stream_turn(context())
    assert (await anext(stream)).kind == "tool"
    await stream.aclose()

    assert len(persisted) == 1
    assert persisted[0]["assistant_content"] == "请先回答下面几个问题。"
    assert persisted[0]["tool_ref"] == CARD


async def test_a_card_without_fallback_and_no_text_is_not_kept(monkeypatch, persisted) -> None:
    graph = AIChunk(kind="tool", tool={"type": "desmos_graph", "graphId": "g"})
    facade = FakeFacade([graph, AIChunk(kind="error", error_code="ai_provider_error")])
    monkeypatch.setattr(chat_service, "ai_client", facade)
    [chunk async for chunk in chat_service.stream_turn(context())]
    assert persisted == []


async def test_the_answer_and_the_open_questionnaire_note_reach_the_turn(monkeypatch, persisted) -> None:
    facade = FakeFacade([AIChunk(kind="delta", text="收到。"), AIChunk(kind="done")])
    monkeypatch.setattr(chat_service, "ai_client", facade)
    answer = {"type": "questionnaire_answer", "questionnaireId": "x", "questions": [], "answers": {}}
    turn = context(user_tool=answer, extra_instructions="还有一份问卷没交。")
    [chunk async for chunk in chat_service.stream_turn(turn)]

    assert persisted[0]["user_tool_ref"] == answer
    assert facade.kwargs["extra_instructions"] == "还有一份问卷没交。"
