"""Boundary types <-> framework types. The only bilingual file (终稿 4.2).

Stateless thin functions; nothing here talks to the network or the database.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic_ai import ModelRetry
from pydantic_ai.messages import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    ThinkingPart,
    ThinkingPartDelta,
    TextPart,
    TextPartDelta,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.output import NativeOutput
from pydantic_ai.tools import Tool as PydanticTool
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.usage import RunUsage

from ai.errors import UnsupportedCapabilityError
from ai.tools.types import ToolBinding, ToolCall, ToolResult
from ai.types import ChatMessage, PastToolCall, TokenUsage


def split_history_and_prompt(
    messages: list[ChatMessage],
) -> tuple[list[ModelMessage], str]:
    """Split boundary messages into framework history + the current user prompt.

    System messages are dropped on purpose: the system prompt is injected via
    Agent instructions (prompts/registry), so keeping them in the history would
    send a duplicate system prompt.
    """
    if not messages or messages[-1].role != "user":
        raise ValueError("conversation must end with a user message")
    return to_history(messages[:-1]), _text_content(messages[-1])


def to_history(messages: list[ChatMessage]) -> list[ModelMessage]:
    """Boundary messages -> framework history (system messages dropped, see
    split_history_and_prompt). An assistant message with tool_calls becomes
    the turn as it happened (_replayed_turn)."""
    history: list[ModelMessage] = []
    for index, message in enumerate(messages):
        if message.role == "system":
            continue
        text = _text_content(message)
        if message.role == "user":
            history.append(ModelRequest(parts=[UserPromptPart(content=text)]))
        elif message.tool_calls:
            history.extend(_replayed_turn(index, text, message.tool_calls))
        else:
            history.append(ModelResponse(parts=[TextPart(content=text)]))
    return history


def _replayed_turn(
    index: int, text: str, calls: list[PastToolCall]
) -> list[ModelMessage]:
    """An earlier turn with tool calls, rebuilt from Lemma's record of it
    (never from a serialized framework turn): per model response that called
    tools, the text it said and its calls, then the returns; the text said
    after the last call closes the turn. A turn that ended on a tool (a
    questionnaire) ends on the returns, and the next user message follows.

    Call ids are made here, from the positions, so the same history gives
    the same ids every time. No thinking is replayed.
    """
    out: list[ModelMessage] = []
    said = 0
    for step in sorted({call.step for call in calls}):
        group = [call for call in calls if call.step == step]
        upto = min(max(said, *(call.at for call in group)), len(text))
        parts: list[Any] = []
        if text[said:upto].strip():
            parts.append(TextPart(content=text[said:upto]))
        said = upto
        returns: list[Any] = []
        for number, call in enumerate(group):
            call_id = f"call_{index}_{step}_{number}"
            parts.append(
                ToolCallPart(tool_name=call.tool, args=call.args, tool_call_id=call_id)
            )
            returns.append(
                ToolReturnPart(
                    tool_name=call.tool, content=call.result, tool_call_id=call_id
                )
            )
        out.append(ModelResponse(parts=parts))
        out.append(ModelRequest(parts=returns))
    if text[said:].strip():
        out.append(ModelResponse(parts=[TextPart(content=text[said:])]))
    return out


def structured_output(
    output_type: type[Any],
    check: Callable[[Any], list[str]] | None,
    *,
    last_problems: list[str],
    retry_message: Callable[[list[str]], str],
) -> NativeOutput[Any]:
    """The caller's output structure (plus its check) for one structured run.

    Native mode — the provider's JSON-schema response format — not a tool
    call: through AiHubMix's OpenAI-compatible endpoint Gemini answers the
    output tool with empty arguments ({}) whenever the schema nests objects
    (verified 2026-11-30, also with $defs inlined), while the response
    format comes back complete.

    With a check, the structure is wrapped in an output function: a
    non-empty check result raises ModelRetry, so the framework hands the
    findings back to the model within the same run (counted against the
    run's output retries). The latest findings are kept in last_problems for
    the caller's error once the budget runs out."""
    if check is None:
        return NativeOutput(output_type, name="final_result")

    def finish(value: Any) -> Any:
        problems = list(check(value))
        last_problems[:] = problems
        if problems:
            raise ModelRetry(retry_message(problems))
        return value

    finish.__annotations__ = {"value": output_type, "return": output_type}
    return NativeOutput(finish, name="final_result")


def _text_content(message: ChatMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    raise UnsupportedCapabilityError(
        "structured message content is not supported yet (multimodal lands in Phase 2)"
    )


def to_token_usage(run_usage: RunUsage) -> TokenUsage:
    raw: dict[str, Any] = dict(run_usage.details)
    if run_usage.cache_read_tokens:
        raw["cache_read_tokens"] = run_usage.cache_read_tokens
    if run_usage.cache_write_tokens:
        raw["cache_write_tokens"] = run_usage.cache_write_tokens
    reasoning_tokens = _extract_reasoning_tokens(raw)
    return TokenUsage(
        input_tokens=run_usage.input_tokens,
        output_tokens=run_usage.output_tokens,
        total_tokens=run_usage.total_tokens,
        reasoning_tokens=reasoning_tokens,
        raw=raw,
    )


def response_metadata(
    messages: list[ModelMessage],
) -> tuple[str | None, str | None]:
    """(actual_model, provider_response_id) from the last model response.

    After a fallback the routing table no longer knows which model answered;
    the response metadata is the truth.
    """
    for message in reversed(messages):
        if isinstance(message, ModelResponse):
            return message.model_name, message.provider_response_id
    return None, None


def extract_reasoning_text(messages: list[ModelMessage]) -> str | None:
    """ThinkingPart text from the last framework model response.

    pydantic-ai 1.106.0 does not expose `ModelResponse.thinking`; provider
    reasoning is normalized into ThinkingPart entries inside `parts`.
    """
    for message in reversed(messages):
        if isinstance(message, ModelResponse):
            _, reasoning_text = response_text_and_reasoning(message)
            return reasoning_text or None
    return None


def response_text_and_reasoning(response: ModelResponse) -> tuple[str, str]:
    """Visible text and thinking text from a ModelResponse snapshot.

    Stream snapshots are cumulative. Callers can diff the returned strings
    without depending on part ordering or provider-specific raw fields.
    """
    text_parts: list[str] = []
    reasoning_parts: list[str] = []
    for part in response.parts:
        content = getattr(part, "content", None)
        if not isinstance(content, str):
            continue
        if isinstance(part, TextPart):
            text_parts.append(content)
        elif isinstance(part, ThinkingPart):
            reasoning_parts.append(content)
    return "".join(text_parts), "".join(reasoning_parts)


def stream_response_deltas(
    response: ModelResponse,
    *,
    previous_text: str,
    previous_reasoning_text: str,
) -> tuple[str, str, str, str]:
    """Return (text_delta, reasoning_delta, full_text, full_reasoning_text)."""
    full_text, full_reasoning_text = response_text_and_reasoning(response)
    return (
        _append_only_delta(previous_text, full_text),
        _append_only_delta(previous_reasoning_text, full_reasoning_text),
        full_text,
        full_reasoning_text,
    )


def _append_only_delta(previous: str, current: str) -> str:
    if current == previous:
        return ""
    if current.startswith(previous):
        return current[len(previous) :]
    # Providers should stream append-only snapshots. If a provider rewrites a
    # snapshot, prefer surfacing the current content over silently dropping it.
    return current


def _extract_reasoning_tokens(raw: dict[str, Any]) -> int | None:
    keys = (
        "reasoning_tokens",
        "thoughts_tokens",
        "thoughts_token_count",
        "completion_tokens_details.reasoning_tokens",
    )
    for key in keys:
        value = raw.get(key)
        if isinstance(value, int) and value > 0:
            return value
    completion_details = raw.get("completion_tokens_details")
    if isinstance(completion_details, dict):
        value = completion_details.get("reasoning_tokens")
        if isinstance(value, int) and value > 0:
            return value
    return None


def serialize_turn(messages: list[ModelMessage]) -> dict[str, Any]:
    """Framework messages -> JSON-safe attachment for ai_messages.raw_parts_json.

    Dual-track storage (终稿第十一章): content_text stays the source of truth;
    this blob is the optional exact-rebuild attachment. The schema tag lets a
    future framework swap recognize and migrate (or ignore) old blobs.
    """
    return {
        "schema": "pydantic_ai/v1",
        "messages": ModelMessagesTypeAdapter.dump_python(messages, mode="json"),
    }


def response_cost_usd(messages: list[ModelMessage]) -> Decimal | None:
    """Money the platform itself reported for this call, if any.

    OpenRouter puts a `cost` field in provider_details when the route demands
    usage accounting (openrouter_usage include — 终稿 6.2 纪律 3). Platforms
    that report nothing yield None: the ledger stores NULL, never a guess.
    """
    for message in reversed(messages):
        if isinstance(message, ModelResponse):
            cost = (message.provider_details or {}).get("cost")
            if cost is None:
                return None
            try:
                # str() first: Decimal(0.0000319) would inherit float noise.
                return Decimal(str(cost))
            except (InvalidOperation, ValueError):
                return None
    return None


@dataclass
class ToolLoopState:
    """What the tool handlers of one run hand to the client besides their
    responses to the model."""

    # (card, fallback_text) in the order the tools produced them; the client
    # pops them and relays each as AIChunk(kind="tool").
    cards: list[tuple[dict[str, Any], str | None]] = field(default_factory=list)
    # A tool asked for the turn to end after the current batch of calls.
    end_turn: bool = False
    # A card that stands on its own was produced (ToolResult.fallback_text).
    standalone_card: bool = False
    # Kept by the client as the run goes, handed to handlers on ToolCall:
    # the model response now being answered (from 1), and the characters of
    # text the turn has said so far.
    step: int = 0
    said: int = 0


def to_pydantic_toolset(
    bindings: list[ToolBinding], state: ToolLoopState
) -> FunctionToolset:
    """ToolBindings -> a per-run FunctionToolset (pydantic-ai channel dispatch).

    Each wrapped function drains its handler and returns `response` to the
    framework (which feeds it back to the model); a `card` payload is pushed
    into `state.cards` for the client to relay as AIChunk(kind="tool"), and
    `end_turn` / `fallback_text` are noted on `state`.

    Tool.from_schema skips framework-side argument validation — args reach the
    handler as-is (Pydantic in the service is the verdict).
    """
    return FunctionToolset(
        tools=[_binding_to_pydantic_tool(binding, state) for binding in bindings]
    )


def _binding_to_pydantic_tool(
    binding: ToolBinding, state: ToolLoopState
) -> PydanticTool:
    spec = binding.spec
    handler = binding.handler

    async def call_tool(**kwargs: Any) -> dict[str, Any]:
        result: ToolResult | None = None
        call = ToolCall(name=spec.name, args=kwargs, step=state.step, at=state.said)
        async for event in handler(call):
            if isinstance(event, ToolResult):
                result = event
        if result is None:
            return {"status": "error"}
        if result.card is not None:
            state.cards.append((result.card, result.fallback_text))
            if result.fallback_text is not None:
                state.standalone_card = True
        if result.end_turn:
            state.end_turn = True
        return result.response

    # sequential: when one model response calls several tools, they run one
    # after another in the order written (the framework's default is all at
    # once). Handlers share per-turn state (one card per turn, the skill
    # gate), and a later call may depend on an earlier one's effect.
    return PydanticTool.from_schema(
        call_tool,
        name=spec.name,
        description=spec.description,
        json_schema=spec.parameters or {"type": "object", "properties": {}},
        sequential=True,
    )


def deltas_from_stream_event(event: Any) -> tuple[str, str]:
    """(text_delta, reasoning_delta) from one model-request stream event.

    agent.iter() node streams emit PartStartEvent (which may already carry
    initial content) followed by PartDeltaEvents; both must be counted or the
    first chunk of a part is silently dropped.
    """
    kind = getattr(event, "event_kind", "")
    if kind == "part_start":
        part = event.part
        content = getattr(part, "content", None)
        if isinstance(part, TextPart) and isinstance(content, str):
            return content, ""
        if isinstance(part, ThinkingPart) and isinstance(content, str):
            return "", content
    elif kind == "part_delta":
        delta = event.delta
        content = getattr(delta, "content_delta", None)
        if isinstance(delta, TextPartDelta) and isinstance(content, str):
            return content, ""
        if isinstance(delta, ThinkingPartDelta) and isinstance(content, str):
            return "", content
    return "", ""
