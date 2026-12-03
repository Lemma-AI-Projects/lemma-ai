"""工具记录: what a turn keeps of its tool calls and what later turns are
shown. Pure: no network, no database."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from ai import ChatMessage, ToolBinding, ToolCall, ToolResult, ToolSpec, render_template
from services import tool_records


@dataclass
class Row:
    role: str
    content_text: str
    tool_json: dict[str, Any] | None = None
    tool_log_json: dict[str, Any] | None = None


def card(questionnaire_id: str) -> dict[str, Any]:
    return {"type": "questionnaire", "questionnaireId": questionnaire_id, "questions": []}


def answer(questionnaire_id: str) -> dict[str, Any]:
    return {"type": "questionnaire_answer", "questionnaireId": questionnaire_id, "questions": [], "answers": {}}


def asked(questionnaire_id: str, text: str = "先问几件事。") -> Row:
    return Row(
        "assistant",
        text,
        card(questionnaire_id),
        {
            "calls": [
                {
                    "tool": "ask_questionnaire",
                    "args": {"questions": [{"title": "学到哪？", "options": ["a", "b"]}]},
                    "result": {"status": "sent", "questionnaireId": questionnaire_id},
                    "step": 1,
                    "at": len(text),
                }
            ]
        },
    )


def tool(name: str, result: ToolResult) -> ToolBinding:
    async def handler(call: ToolCall) -> AsyncIterator[ToolResult]:
        yield result

    return ToolBinding(spec=ToolSpec(name=name, description=name), handler=handler)


async def test_every_call_is_noted_when_it_returns_with_what_the_handler_keeps() -> None:
    calls: list[dict[str, Any]] = []
    full = tool("full", ToolResult(response={"status": "ok", "n": 1}))
    trimmed = tool("trimmed", ToolResult(response={"status": "ok", "table": "整张表"}, record={"status": "ok"}))
    wrapped = tool_records.recording([full, trimmed], calls)

    assert [b.spec.name for b in wrapped] == ["full", "trimmed"]
    results = [r async for r in wrapped[0].handler(ToolCall(name="full", args={"a": 1}, step=1, at=0))]
    results += [r async for r in wrapped[1].handler(ToolCall(name="trimmed", args={}, step=2, at=7))]

    # The model of this turn still gets the whole response.
    assert [r.response for r in results] == [{"status": "ok", "n": 1}, {"status": "ok", "table": "整张表"}]
    assert calls == [
        {"tool": "full", "args": {"a": 1}, "result": {"status": "ok", "n": 1}, "step": 1, "at": 0},
        {"tool": "trimmed", "args": {}, "result": {"status": "ok"}, "step": 2, "at": 7},
    ]


def test_a_turn_without_calls_keeps_no_log() -> None:
    assert tool_records.log_of([], silent=False) is None
    assert tool_records.log_of([{"tool": "x"}], silent=False) == {"calls": [{"tool": "x"}]}
    assert tool_records.log_of([{"tool": "x"}], silent=True) == {"calls": [{"tool": "x"}], "silent": True}


def test_messages_without_a_log_are_handed_over_as_text_only() -> None:
    rows = [Row("user", "你好"), Row("assistant", "你好！", {"type": "desmos_graph", "graphId": "g"})]
    assert tool_records.history(rows) == [
        ChatMessage(role="user", content="你好"),
        ChatMessage(role="assistant", content="你好！"),
    ]


def test_arguments_are_replayed_as_given_and_the_result_as_kept() -> None:
    log = {"calls": [{"tool": "write_course_slots", "args": {"slots": [{"slot": "主题", "answer": "物理"}]}, "result": {"status": "ok", "missing": ["深度"]}, "step": 1, "at": 0}]}
    [message] = tool_records.history([Row("assistant", "记下了。", None, log)])
    assert message.content == "记下了。"
    [call] = message.tool_calls
    assert (call.tool, call.args, call.result, call.step, call.at) == (
        "write_course_slots",
        {"slots": [{"slot": "主题", "answer": "物理"}]},
        {"status": "ok", "missing": ["深度"]},
        1,
        0,
    )


def test_a_questionnaires_return_says_what_became_of_it() -> None:
    def now(rows: list[Row], index: int, **extra: Any) -> str:
        return tool_records.history(rows, **extra)[index].tool_calls[0].result["now"]

    answered = [Row("user", "想学物理"), asked("q-1"), Row("user", "【问卷回答】", answer("q-1"))]
    assert now(answered, 1).startswith("用户已交")
    # The message this turn sends isn't stored yet; it counts: typed, the
    # questionnaire it follows is closed; the answer to it, answered.
    last_is_card = [Row("user", "想学物理"), asked("q-1")]
    assert now(last_is_card, 1).startswith("已关闭")
    assert now(last_is_card, 1, user_tool=answer("q-1")).startswith("用户已交")
    typed_then_asked = [Row("user", "想学物理"), asked("q-1"), Row("user", "换个问法"), asked("q-2")]
    assert now(typed_then_asked, 1).startswith("已关闭")
    assert now(typed_then_asked, 3).startswith("已关闭")
    # No replayed questionnaire is ever "still open".
    for rows in (answered, last_is_card, typed_then_asked):
        assert all("还没交" not in c.result.get("now", "") for m in tool_records.history(rows) for c in m.tool_calls)
    # The id is the program's business, not the model's.
    assert "questionnaireId" not in tool_records.history(answered)[1].tool_calls[0].result


def test_a_silent_turn_is_not_shown_the_fallback_sentence_as_the_models_words() -> None:
    row = asked("q-1", text="")
    row.content_text = "请先回答下面几个问题。"
    row.tool_log_json = {**(row.tool_log_json or {}), "silent": True}
    [message] = tool_records.history([row])
    assert message.content == "" and len(message.tool_calls) == 1


def test_arguments_too_long_to_carry_are_replaced_by_a_note() -> None:
    big = {"expressions": [{"latex": "x" * 400} for _ in range(10)]}
    log = {"calls": [{"tool": "render_desmos_graph", "args": big, "result": {"status": "created"}, "step": 1, "at": 0}]}
    [message] = tool_records.history([Row("assistant", "画好了。", None, log)])
    assert list(message.tool_calls[0].args) == ["note"]
    assert message.tool_calls[0].result == {"status": "created"}


def test_a_users_message_never_carries_calls() -> None:
    rows = [Row("user", "你好", None, {"calls": [{"tool": "x", "args": {}, "result": {}, "step": 1, "at": 0}]})]
    assert tool_records.history(rows)[0].tool_calls == []


def test_a_system_notification_takes_the_place_of_a_user_message() -> None:
    rows = [
        Row("user", "想学物理"),
        Row("assistant", "开始生成了。"),
        Row("system", "【系统通知】课程生成好了。", {"type": "course_event", "courseId": "c", "event": "ready"}),
        Row(
            "assistant",
            "好了，请过目。",
            {"type": "questionnaire", "questionnaireId": "q-9", "questions": []},
            {"calls": [{"tool": "ask_course_decision", "args": {}, "result": {"status": "sent", "kind": "review", "questionnaireId": "q-9"}, "step": 1, "at": 7}]},
        ),
    ]
    history = tool_records.history(rows)
    assert [m.role for m in history] == ["user", "assistant", "user", "assistant"]
    assert history[2].content == "【系统通知】课程生成好了。"
    # The course's own questionnaire tool is told what became of its card too.
    assert history[3].tool_calls[0].result == {"status": "sent", "kind": "review", "now": render_template("tool_record_questionnaire_closed")}
