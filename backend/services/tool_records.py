"""工具记录: Lemma's own record of the tools a turn called, and how the turns
after are shown it. Pure (no database).

Written when a tool runs — `recording` wraps the turn's handlers and notes
every call as it returns — so an interrupted turn has its record too. Kept
on the assistant message (ai_messages.tool_log_json):

    {"calls": [{"tool", "args", "result", "step", "at"}, ...],
     "silent": true}        # only when the model itself said nothing and the
                            # message's text is a card's fallback sentence

`args` are the model's, as given. `result` is what the handler chose to keep
of its return (ToolResult.record; the response itself when it kept all).
`step` / `at` place the call within the turn (ai.PastToolCall).

`history` turns stored messages into what the model is handed: text for
most, and for an assistant message with a record, the turn as it happened —
its calls and returns replayed in place (ai/conversion). A system message (a
系统通知 the program wrote for the model, e.g. a course build that finished)
takes the place of a user message: its text says it is the system's, and
the history keeps alternating. Two things are decided at that moment, not
stored:
- arguments too long to carry are replaced by a note;
- the return of a call that sent a questionnaire (any tool whose result
  carries a questionnaireId) says what became of it since: answered, or
  closed (the user typed instead).

The framework's serialized turn (raw_parts_json) is never the source: an
interrupted turn has none, and it carries whole skill texts and thinking.
"""

import json
from collections.abc import AsyncIterator, Sequence
from typing import Any, Protocol

from ai import (
    ChatMessage,
    PastToolCall,
    ToolBinding,
    ToolCall,
    ToolResult,
    render_template,
)
from services import questionnaire_service

# Longer arguments (a very large graph) are not shown again.
MAX_ARGS_CHARS = 3000


class StoredMessage(Protocol):
    """The columns of an ai_messages row this module reads."""

    role: str
    content_text: str
    tool_json: dict[str, Any] | None
    tool_log_json: dict[str, Any] | None


# ---------- writing ----------


def entry(call: ToolCall, result: ToolResult) -> dict[str, Any]:
    return {
        "tool": call.name,
        "args": call.args,
        "result": result.record if result.record is not None else result.response,
        "step": call.step,
        "at": call.at,
    }


def recording(bindings: Sequence[ToolBinding], calls: list[dict[str, Any]]) -> list[ToolBinding]:
    """The same tools, each call appended to `calls` the moment it returns."""

    def wrap(binding: ToolBinding) -> ToolBinding:
        async def handler(call: ToolCall) -> AsyncIterator[ToolResult]:
            async for result in binding.handler(call):
                calls.append(entry(call, result))
                yield result

        return ToolBinding(spec=binding.spec, handler=handler)

    return [wrap(binding) for binding in bindings]


def log_of(calls: Sequence[dict[str, Any]], *, silent: bool) -> dict[str, Any] | None:
    """What the assistant message keeps (None for a turn without calls).
    `silent`: the model said nothing itself; the message's text is a card's
    fallback sentence, which later turns are not shown as its words."""
    if not calls:
        return None
    return {"calls": list(calls), **({"silent": True} if silent else {})}


# ---------- reading ----------

# A replayed questionnaire is never open: the message this turn sends comes
# after it.
_QUESTIONNAIRE_NOW = {
    "answered": "tool_record_questionnaire_answered",
    "closed": "tool_record_questionnaire_closed",
}


def _questionnaire_status(tools: Sequence[dict[str, Any] | None]) -> dict[str, str]:
    """Questionnaire id -> its status among these messages."""
    return {
        tool["questionnaireId"]: tool["status"]
        for tool in questionnaire_service.annotate(tools)
        if isinstance(tool, dict) and tool.get("type") == questionnaire_service.CARD_TYPE
    }


def _past(call: dict[str, Any], status: dict[str, str]) -> PastToolCall:
    args = call.get("args") or {}
    if len(json.dumps(args, ensure_ascii=False)) > MAX_ARGS_CHARS:
        args = {"note": render_template("tool_record_args_dropped")}
    result = dict(call.get("result") or {})
    if "questionnaireId" in result:
        template = _QUESTIONNAIRE_NOW.get(status.get(result.pop("questionnaireId"), ""))
        if template is not None:
            result["now"] = render_template(template)
    return PastToolCall(
        tool=call["tool"], args=args, result=result, step=call.get("step", 1), at=call.get("at", 0)
    )


def history(
    rows: Sequence[StoredMessage], *, user_tool: dict[str, Any] | None = None
) -> list[ChatMessage]:
    """Stored messages, oldest first, as the model's history. The user
    message this turn is about to send (not stored yet) counts as coming
    after all of them; `user_tool` is its tool_json. A questionnaire it
    answers counts as answered; any other questionnaire it follows, closed."""
    status = _questionnaire_status([*(row.tool_json for row in rows), user_tool])
    out = []
    for row in rows:
        if row.role == "system":
            out.append(ChatMessage(role="user", content=row.content_text))
            continue
        log = row.tool_log_json if row.role == "assistant" else None
        calls = log.get("calls") if isinstance(log, dict) else None
        if not calls:
            out.append(ChatMessage(role=row.role, content=row.content_text))
            continue
        out.append(
            ChatMessage(
                role="assistant",
                content="" if log.get("silent") else row.content_text,
                tool_calls=[_past(call, status) for call in calls],
            )
        )
    return out
