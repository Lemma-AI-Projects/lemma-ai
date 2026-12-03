"""Boundary types for the function-calling tool foundation (决策⑩-a).

These are Lemma boundary types — NO framework (pydantic_ai) tool types appear
here or anywhere outside ai/conversion.py. services/ provide tool HANDLERS
(closures over db / request context) bound to a ToolSpec; the AIClient facade
runs the tool loop and translates to/from the framework via conversion.

Adding a tool ≈ adding a use case: register a ToolSpec (declarations.py) + write
a service handler + bind them for the turn. The core loop never changes.
"""

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field


class ToolSpec(BaseModel):
    """A function declaration the model may call. `parameters` is a JSON schema."""

    name: str
    description: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class ToolCall(BaseModel):
    """A model-issued call: tool name + parsed args (translated from the frame).

    `step`: which of this turn's model responses issued it (from 1).
    `at`: how many characters of text the turn had said when it ran.
    Both are for the caller's record of the call (ai.types.PastToolCall).
    """

    name: str
    args: dict[str, Any] = Field(default_factory=dict)
    step: int = 1
    at: int = 0


class ToolResult(BaseModel):
    """A handler's terminal result.

    `response` is the JSON payload handed back as the function_response (always).
    `card` is a wire-ready (camelCase) payload for the FRONTEND: the tool loop
    relays it as AIChunk(kind="tool") -> SSE `tool` event, attaching an
    interactive card to the turn (e.g. {"type": "desmos_graph", "graphId": ...}).
    Two audiences, two channels: `response` goes to the model, `card` to the
    user — a card never rides inside the function_response.

    `end_turn`: the turn ends once this batch of tool calls has run; the
    results are not sent back to the model (a questionnaire: what comes next
    is the user's answer, not more model output).
    `fallback_text`: the card stands on its own. When the turn has no text of
    its own (the model said nothing, or the stream broke off), the caller uses
    this sentence as the assistant's text, so the turn still counts and the
    card is kept. Without it, a card with no text is an empty response.
    `record`: what later turns' model is shown as this call's return, when
    that differs from `response` — large content left out (a skill's full
    text, a whole table), a note saying so in its place. None = `response`.
    Three audiences: `response` this turn's model, `card` the user, `record`
    the model of the turns after.
    """

    response: dict[str, Any] = Field(default_factory=dict)
    card: dict[str, Any] | None = None
    end_turn: bool = False
    fallback_text: str | None = None
    record: dict[str, Any] | None = None


# A handler runs a tool call and yields exactly one ToolResult. Provided by
# services (closure over db/context); ai/ only invokes it.
ToolHandler = Callable[[ToolCall], AsyncIterator[ToolResult]]


@dataclass
class ToolBinding:
    """A tool made available for one turn: its declaration + an injected handler."""

    spec: ToolSpec
    handler: ToolHandler
