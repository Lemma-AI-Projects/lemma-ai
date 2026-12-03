"""Earlier turns' tool calls, replayed to the model: the history a ChatMessage
with tool_calls becomes, what a handler is told about its call (step, at),
and the order tools of one model response run in.

Scripted with the framework's FunctionModel: no network, no database.
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from ai import AIClient, AIUseCase, ChatMessage, PastToolCall, ToolBinding, ToolCall, ToolResult, ToolSpec
from ai.conversion import to_history
from tests.ai.test_tool_turn import QUESTIONNAIRE, binding, ledger, script  # noqa: F401 — fixture


def shape(history: list[Any]) -> list[tuple[str, list[tuple[str, Any]]]]:
    """Each message as (kind, [(part kind, content or tool name)])."""
    out = []
    for message in history:
        parts = []
        for part in message.parts:
            if isinstance(part, (TextPart, UserPromptPart)):
                parts.append((part.part_kind, part.content))
            else:
                parts.append((part.part_kind, part.tool_name))
        out.append((message.kind, parts))
    return out


WRITE = PastToolCall(tool="write_course_slots", args={"slots": [{"slot": "主题", "answer": "物理"}]}, result={"status": "ok"}, step=1, at=0)
ASK = PastToolCall(tool="ask_questionnaire", args={"questions": []}, result={"status": "sent"}, step=2, at=6)
START = PastToolCall(tool="start_course_generation", args={}, result={"status": "started"}, step=1, at=0)


def test_messages_without_tool_calls_become_what_they_always_did() -> None:
    history = to_history(
        [
            ChatMessage(role="system", content="dropped"),
            ChatMessage(role="user", content="你好"),
            ChatMessage(role="assistant", content="你好！"),
        ]
    )
    assert shape(history) == [("request", [("user-prompt", "你好")]), ("response", [("text", "你好！")])]


def test_a_turn_that_ended_on_a_tool_is_replayed_up_to_its_return() -> None:
    """Write alone, then a sentence and the questionnaire: the sentence sits
    in the response that asked, and nothing follows the last return."""
    history = to_history(
        [
            ChatMessage(role="user", content="想学物理"),
            ChatMessage(role="assistant", content="先问三件事。", tool_calls=[WRITE, ASK]),
        ]
    )
    assert shape(history) == [
        ("request", [("user-prompt", "想学物理")]),
        ("response", [("tool-call", "write_course_slots")]),
        ("request", [("tool-return", "write_course_slots")]),
        ("response", [("text", "先问三件事。"), ("tool-call", "ask_questionnaire")]),
        ("request", [("tool-return", "ask_questionnaire")]),
    ]


def test_text_said_after_the_last_call_closes_the_turn() -> None:
    history = to_history([ChatMessage(role="assistant", content="课程开始生成了。", tool_calls=[START])])
    assert shape(history) == [
        ("response", [("tool-call", "start_course_generation")]),
        ("request", [("tool-return", "start_course_generation")]),
        ("response", [("text", "课程开始生成了。")]),
    ]


def test_calls_keep_their_arguments_and_returns_and_pair_up_by_id() -> None:
    history = to_history(
        [
            ChatMessage(role="user", content="想学物理"),
            ChatMessage(role="assistant", content="先问三件事。", tool_calls=[WRITE, ASK]),
        ]
    )
    calls = [p for m in history if isinstance(m, ModelResponse) for p in m.parts if isinstance(p, ToolCallPart)]
    returns = [p for m in history if isinstance(m, ModelRequest) for p in m.parts if isinstance(p, ToolReturnPart)]
    assert [c.args for c in calls] == [WRITE.args, ASK.args]
    assert [r.content for r in returns] == [WRITE.result, ASK.result]
    assert [c.tool_call_id for c in calls] == [r.tool_call_id for r in returns]
    assert len({c.tool_call_id for c in calls}) == 2
    # The same history gives the same ids again.
    again = to_history(
        [
            ChatMessage(role="user", content="想学物理"),
            ChatMessage(role="assistant", content="先问三件事。", tool_calls=[WRITE, ASK]),
        ]
    )
    assert [p.tool_call_id for m in again if isinstance(m, ModelResponse) for p in m.parts if isinstance(p, ToolCallPart)] == [
        c.tool_call_id for c in calls
    ]


def test_calls_of_one_model_response_share_one_response_and_one_request() -> None:
    a = PastToolCall(tool="a", step=1, at=2)
    b = PastToolCall(tool="b", step=1, at=2)
    history = to_history([ChatMessage(role="assistant", content="好的，看完了。", tool_calls=[a, b])])
    assert shape(history) == [
        ("response", [("text", "好的"), ("tool-call", "a"), ("tool-call", "b")]),
        ("request", [("tool-return", "a"), ("tool-return", "b")]),
        ("response", [("text", "，看完了。")]),
    ]


def test_a_turn_where_the_model_said_nothing_has_no_text_part() -> None:
    history = to_history([ChatMessage(role="assistant", content="", tool_calls=[START])])
    assert shape(history) == [
        ("response", [("tool-call", "start_course_generation")]),
        ("request", [("tool-return", "start_course_generation")]),
    ]


async def test_the_replayed_history_reaches_the_model(monkeypatch, ledger):  # noqa: F811
    seen = script(monkeypatch, [["好的。"]])
    stream = AIClient().stream_chat(
        AIUseCase.TEXT_CHAT,
        [
            ChatMessage(role="user", content="想学物理"),
            ChatMessage(role="assistant", content="先问三件事。", tool_calls=[WRITE, ASK]),
            ChatMessage(role="user", content="【问卷回答】"),
        ],
        tools=[binding("ask", QUESTIONNAIRE)],
    )
    chunks = [chunk async for chunk in stream]
    assert chunks[-1].kind == "done"
    kinds = [(m.kind, [p.part_kind for p in m.parts]) for m in seen[0]]
    # The framework puts the questionnaire's return and the user's next
    # message into one request; on the wire: tool message, then user message.
    assert kinds == [
        ("request", ["user-prompt"]),
        ("response", ["tool-call"]),
        ("request", ["tool-return"]),
        ("response", ["text", "tool-call"]),
        ("request", ["tool-return", "user-prompt"]),
    ]


def noting(name: str, notes: list[tuple[str, int, int]], *, wait_s: float = 0) -> ToolBinding:
    async def handler(call: ToolCall) -> AsyncIterator[ToolResult]:
        await asyncio.sleep(wait_s)
        notes.append((call.name, call.step, call.at))
        yield ToolResult(response={"status": "ok"})

    return ToolBinding(spec=ToolSpec(name=name, description=name, parameters={"type": "object"}), handler=handler)


async def test_a_handler_is_told_which_response_called_it_and_how_much_was_said(monkeypatch, ledger):  # noqa: F811
    script(monkeypatch, [[("first", {})], ["说了五个字", ("second", {})], ["完。"]])
    notes: list[tuple[str, int, int]] = []
    stream = AIClient().stream_chat(
        AIUseCase.TEXT_CHAT, [ChatMessage(role="user", content="hi")], tools=[noting("first", notes), noting("second", notes)]
    )
    [chunk async for chunk in stream]
    assert notes == [("first", 1, 0), ("second", 2, 5)]


async def test_tools_of_one_response_run_one_after_another_in_the_order_written(monkeypatch, ledger):  # noqa: F811
    """The first call is the slow one; run at once, the second would finish first."""
    script(monkeypatch, [[("slow", {}), ("fast", {})], ["完。"]])
    notes: list[tuple[str, int, int]] = []
    stream = AIClient().stream_chat(
        AIUseCase.TEXT_CHAT,
        [ChatMessage(role="user", content="hi")],
        tools=[noting("slow", notes, wait_s=0.05), noting("fast", notes)],
    )
    [chunk async for chunk in stream]
    assert [name for name, _, _ in notes] == ["slow", "fast"]
