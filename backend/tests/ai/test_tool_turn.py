"""ai/ tool turns: a tool that ends the turn, a card that stands on its own,
self-correction inside the turn, and the empty-response error that stays.

Scripted with the framework's FunctionModel (streamed): no network. The
ledger's database write is swapped for a list, so no database either.
"""

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from pydantic_ai.messages import ModelMessage, ModelRequest, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

import ai.client as client_module
import ai.usage as usage_module
from ai import AIChunk, AIClient, AIUseCase, ChatMessage, ToolBinding, ToolCall, ToolResult, ToolSpec

Step = list[str | tuple[str, dict[str, Any]]]  # text pieces and (tool, args) calls


@pytest.fixture
def ledger(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    async def fake_persist(record: dict[str, Any], **ids: Any) -> None:
        rows.append({**record, **ids})

    monkeypatch.setattr(usage_module, "_persist", fake_persist)
    monkeypatch.setattr(client_module, "render_system_prompt", lambda uc, v=None: "SYS")
    return rows


def script(monkeypatch: pytest.MonkeyPatch, steps: list[Step]) -> list[list[ModelMessage]]:
    """Model request n answers steps[n]: text pieces stream first, then the
    tool calls."""
    seen: list[list[ModelMessage]] = []

    async def stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[Any]:
        seen.append(list(messages))
        step = steps[len(seen) - 1]
        for item in step:
            if isinstance(item, str):
                yield item
        calls = [item for item in step if isinstance(item, tuple)]
        for index, (name, args) in enumerate(calls):
            yield {index: DeltaToolCall(name=name, json_args=json.dumps(args), tool_call_id=f"c{len(seen)}{index}")}

    monkeypatch.setattr(client_module, "resolve", lambda use_case: FunctionModel(stream_function=stream))
    return seen


def binding(name: str, result: ToolResult | None = None, *, invalid_until: int = 0) -> ToolBinding:
    calls = {"n": 0}

    async def handler(call: ToolCall) -> AsyncIterator[ToolResult]:
        calls["n"] += 1
        if calls["n"] <= invalid_until:
            yield ToolResult(response={"status": "invalid", "errors": [{"loc": "x", "msg": "bad"}]})
            return
        yield result or ToolResult(response={"status": "ok"})

    return ToolBinding(spec=ToolSpec(name=name, description=name, parameters={"type": "object"}), handler=handler)


QUESTIONNAIRE = ToolResult(
    response={"status": "sent"},
    card={"type": "questionnaire", "questionnaireId": "q-1"},
    end_turn=True,
    fallback_text="请先回答下面几个问题。",
)


async def turn(tools: list[ToolBinding]) -> list[AIChunk]:
    stream = AIClient().stream_chat(
        AIUseCase.TEXT_CHAT, [ChatMessage(role="user", content="hi")], tools=tools
    )
    return [chunk async for chunk in stream]


def kinds(chunks: list[AIChunk]) -> list[str]:
    return [chunk.kind for chunk in chunks]


async def test_end_turn_stops_after_the_tool_without_asking_the_model_again(monkeypatch, ledger):
    seen = script(monkeypatch, [["先问几件事。", ("ask", {})], ["不该出现"]])
    chunks = await turn([binding("ask", QUESTIONNAIRE)])

    assert len(seen) == 1
    assert kinds(chunks) == ["delta", "tool", "usage", "done"]
    assert chunks[0].text == "先问几件事。"
    assert chunks[1].tool == QUESTIONNAIRE.card
    assert chunks[1].fallback_text == "请先回答下面几个问题。"
    messages = chunks[-1].raw_parts["messages"]
    # The unsent request with the tool's return is kept: every call has its return.
    assert messages[-1]["kind"] == "request"
    assert messages[-1]["parts"][0]["part_kind"] == "tool-return"
    assert [row["success"] for row in ledger] == [True]


async def test_a_standalone_card_without_text_is_a_finished_turn(monkeypatch, ledger):
    script(monkeypatch, [[("ask", {})]])
    chunks = await turn([binding("ask", QUESTIONNAIRE)])

    assert kinds(chunks) == ["tool", "usage", "done"]
    assert chunks[-1].raw_parts is not None
    assert [row["success"] for row in ledger] == [True]


async def test_an_invalid_call_goes_back_to_the_model_within_the_turn(monkeypatch, ledger):
    seen = script(monkeypatch, [["我问一下。", ("ask", {})], [("ask", {})], ["不该出现"]])
    chunks = await turn([binding("ask", QUESTIONNAIRE, invalid_until=1)])

    assert len(seen) == 2
    returns = [
        part
        for message in seen[1]
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    ]
    assert returns and returns[-1].content["status"] == "invalid"
    assert kinds(chunks) == ["delta", "tool", "usage", "done"]


async def test_a_tool_that_does_not_end_the_turn_lets_the_model_answer(monkeypatch, ledger):
    seen = script(monkeypatch, [[("look", {})], ["看完了。"]])
    chunks = await turn([binding("look")])

    assert len(seen) == 2
    assert kinds(chunks) == ["delta", "usage", "done"]


async def test_no_tool_and_no_text_is_still_an_error(monkeypatch, ledger):
    script(monkeypatch, [[""]])
    chunks = await turn([binding("ask", QUESTIONNAIRE)])

    assert kinds(chunks)[-1] == "error"
    assert chunks[-1].error_code == "ai_provider_error"


async def test_a_card_that_needs_text_and_got_none_is_still_an_error(monkeypatch, ledger):
    graph = ToolResult(response={"status": "created"}, card={"type": "desmos_graph", "graphId": "g"})
    script(monkeypatch, [[("draw", {})], [""]])
    chunks = await turn([binding("draw", graph)])

    assert kinds(chunks) == ["tool", "error"]
    assert chunks[0].fallback_text is None


async def test_a_disconnect_right_at_the_card_unwinds_here_and_books_the_attempt(monkeypatch, ledger):
    script(monkeypatch, [["先问几件事。", ("ask", {})]])
    stream = AIClient().stream_chat(
        AIUseCase.TEXT_CHAT, [ChatMessage(role="user", content="hi")], tools=[binding("ask", QUESTIONNAIRE)]
    )
    async for chunk in stream:
        if chunk.kind == "tool":
            break
    await stream.aclose()
    assert [row["error_type"] for row in ledger] == ["stream_interrupted"]


async def test_extra_instructions_follow_the_system_prompt(monkeypatch, ledger):
    seen = script(monkeypatch, [["好的。"]])
    stream = AIClient().stream_chat(
        AIUseCase.TEXT_CHAT,
        [ChatMessage(role="user", content="hi")],
        tools=[binding("ask", QUESTIONNAIRE)],
        extra_instructions="还有一份问卷没交。",
    )
    [chunk async for chunk in stream]
    request = [m for m in seen[0] if isinstance(m, ModelRequest)][-1]
    assert request.instructions == "SYS\n\n还有一份问卷没交。"
