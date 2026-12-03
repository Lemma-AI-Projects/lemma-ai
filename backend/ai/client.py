"""AIClient — the only door services/ may use to reach any LLM (rules 第八章).

chat()        -> AIResponse                      (non-streaming text)
stream_chat() -> AsyncIterator[AIChunk]          (typed streaming events)
generate()    -> T                               (structured output)

One flow for everything: render prompt -> resolve route -> convert types ->
run engine -> map errors -> account usage. Framework objects never escape.

stream_chat yields typed AIChunk events so services/ can subscribe (e.g.
persist the finished turn) without parsing wire bytes; the API layer encodes
chunks to SSE via ai/streaming.encode_chunk. Protocol ownership stays here.

The facade signature matches the all-self-built design (终稿 2.2 退路边界):
if the framework ever has to go, only the inside of this package changes.
"""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from typing import Any

from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models import Model

from pydantic_ai.usage import RunUsage, UsageLimits

from ai.agents import LemmaDeps, agent_for, structured_agent_for
from ai.config import routes_for
from ai.conversion import (
    ToolLoopState,
    deltas_from_stream_event,
    extract_reasoning_text,
    response_cost_usd,
    response_metadata,
    serialize_turn,
    split_history_and_prompt,
    stream_response_deltas,
    structured_output,
    to_history,
    to_pydantic_toolset,
    to_token_usage,
)
from ai.errors import (
    OUTPUT_UNREADABLE,
    AIOutputRejectedError,
    is_output_retries_exhausted,
    map_framework_error,
)
from ai.prompts.registry import render_check_failed, render_system_prompt
from ai.routing import resolve
from ai.tools.types import ToolBinding
from ai.types import (
    AIChunk,
    AIResponse,
    AIStructuredResponse,
    AIUseCase,
    ChatMessage,
    ModelRoute,
    StructuredStreamEvent,
)
from core import aio
from ai.usage import (
    ensure_failure_recorded,
    finalize_stream,
    record_success,
    start_tracking,
)

# Request budget for a tool-enabled text turn: up to 4 tool rounds + the
# closing answer.
_TOOL_REQUEST_LIMIT = 5


class AIClient:
    async def chat(
        self,
        use_case: AIUseCase,
        messages: list[ChatMessage],
        *,
        user_id: str | None = None,
        conversation_id: str | None = None,
        prompt_vars: dict[str, str] | None = None,
    ) -> AIResponse:
        agent, deps, history, prompt, model, routes = self._prepare(
            use_case, messages, user_id, prompt_vars
        )
        tracker = start_tracking(
            use_case, routes, user_id=user_id, conversation_id=conversation_id
        )
        try:
            result = await agent.run(
                prompt, model=model, deps=deps, message_history=history
            )
        except Exception as exc:
            await ensure_failure_recorded(tracker, error=exc)
            raise map_framework_error(exc) from exc

        token_usage = to_token_usage(result.usage)
        new_messages = result.new_messages()
        actual_model, request_id = response_metadata(new_messages)
        reasoning_text = extract_reasoning_text(new_messages)
        route = tracker.current_route
        await record_success(
            tracker,
            usage=token_usage,
            actual_model=actual_model,
            request_id=request_id,
            output_chars=len(result.output),
            cost_usd=response_cost_usd(new_messages),
        )
        return AIResponse(
            text=result.output,
            reasoning_text=reasoning_text,
            platform=route.platform,
            model=actual_model or route.model,
            usage=token_usage,
        )

    async def stream_chat(
        self,
        use_case: AIUseCase,
        messages: list[ChatMessage],
        *,
        user_id: str | None = None,
        conversation_id: str | None = None,
        prompt_vars: dict[str, str] | None = None,
        tools: list[ToolBinding] | None = None,
        extra_instructions: str | None = None,
    ) -> AsyncIterator[AIChunk]:
        """Yield typed AIChunk events. Errors end the stream with an `error`
        chunk: once the first token is out there is no silent model switching
        (终稿 5.3), the caller decides whether to retry.

        `tools` binds channel-agnostic plugin tools (决策⑩-a 修订) for this
        turn: the framework runs the FC loop (tools survive FallbackModel
        platform failover), handlers are service-injected closures, and a
        handler's `card` payload surfaces as AIChunk(kind="tool").

        `extra_instructions` (already rendered from a template) is appended
        to the use case's system prompt for this turn only."""
        if tools:
            # Closed explicitly: on a consumer disconnect the inner generator
            # must unwind in this task, not in a garbage-collector finalizer
            # task where the framework's cancel scopes no longer belong.
            inner = self._stream_chat_with_tools(
                use_case,
                messages,
                tools,
                user_id=user_id,
                conversation_id=conversation_id,
                prompt_vars=prompt_vars,
                extra_instructions=extra_instructions,
            )
            try:
                async for chunk in inner:
                    yield chunk
            finally:
                await inner.aclose()
            return
        tracker = None
        emitted_chars = 0
        full_reasoning_text = ""
        try:
            agent, deps, history, prompt, model, routes = self._prepare(
                use_case, messages, user_id, prompt_vars, extra_instructions
            )
            tracker = start_tracking(
                use_case, routes, user_id=user_id, conversation_id=conversation_id
            )
            # Entered manually instead of `async with`: when the consumer
            # disconnects, a GeneratorExit would otherwise unwind THROUGH the
            # framework's context manager and trip its internals ("coroutine
            # ignored GeneratorExit" cascade — found by smoke test). Instead we
            # cancel via the official API, exit the context cleanly, and only
            # then re-raise the interruption.
            stream_cm = agent.run_stream(
                prompt, model=model, deps=deps, message_history=history
            )
            stream = await stream_cm.__aenter__()
            interrupted: BaseException | None = None
            empty_response = False
            raw_parts = None
            previous_text = ""
            previous_reasoning_text = ""
            try:
                try:
                    async for response in stream.stream_response():
                        (
                            text_delta,
                            reasoning_delta,
                            previous_text,
                            previous_reasoning_text,
                        ) = stream_response_deltas(
                            response,
                            previous_text=previous_text,
                            previous_reasoning_text=previous_reasoning_text,
                        )
                        if reasoning_delta:
                            yield AIChunk(
                                kind="reasoning",
                                reasoning_text=reasoning_delta,
                            )
                        if text_delta:
                            emitted_chars += len(text_delta)
                            yield AIChunk(kind="delta", text=text_delta)
                    token_usage = to_token_usage(stream.usage)
                    all_messages = stream.all_messages()
                    actual_model, request_id = response_metadata(all_messages)
                    full_reasoning_text = (
                        extract_reasoning_text(stream.new_messages())
                        or previous_reasoning_text
                    )
                    reasoning_tail = ""
                    if full_reasoning_text.startswith(previous_reasoning_text):
                        reasoning_tail = full_reasoning_text[
                            len(previous_reasoning_text) :
                        ]
                    elif full_reasoning_text != previous_reasoning_text:
                        reasoning_tail = full_reasoning_text
                    if reasoning_tail:
                        yield AIChunk(
                            kind="reasoning",
                            reasoning_text=reasoning_tail,
                        )
                    # Ledger row regardless of output: the provider call
                    # happened and is billed even if it produced no text.
                    # Internal accounting — off the user's critical path
                    # (tracker state flips synchronously inside).
                    aio.spawn_protected(
                        record_success(
                            tracker,
                            usage=token_usage,
                            actual_model=actual_model,
                            request_id=request_id,
                            output_chars=emitted_chars,
                            cost_usd=response_cost_usd(all_messages),
                        )
                    )
                    if emitted_chars > 0:
                        yield AIChunk(kind="usage", usage=token_usage)
                        raw_parts = serialize_turn(stream.new_messages())
                    else:
                        empty_response = True
                except (GeneratorExit, asyncio.CancelledError) as exc:
                    # Client disconnect / stop button: stop token generation
                    # and close the provider connection cleanly.
                    await stream.cancel()
                    interrupted = exc
            finally:
                await stream_cm.__aexit__(None, None, None)
            if interrupted is not None:
                raise interrupted
            if empty_response:
                # Contract invariant: `done` means the turn produced content
                # (and the pair persists). A provider quirk returning zero
                # output must not look like success — the consumer would adopt
                # a conversation id that never materializes. End as an error;
                # the frontend's pre-first-token failure path handles it.
                yield AIChunk(
                    kind="error",
                    error_code="ai_provider_error",
                    error_message="model returned an empty response",
                )
                return
            yield AIChunk(
                kind="done",
                raw_parts=raw_parts,
                reasoning_text=full_reasoning_text or None,
            )
        except Exception as exc:
            error = map_framework_error(exc)
            if tracker is not None:
                await ensure_failure_recorded(tracker, error=exc)
            yield AIChunk(
                kind="error", error_code=error.code, error_message=error.message
            )
        finally:
            # Client disconnects (CancelledError/GeneratorExit) skip the except
            # block above but always land here: book the interrupted attempt.
            # spawn_protected: under anyio-style re-cancellation a plain await
            # would die instantly and the ledger row would be lost.
            if tracker is not None:
                task = aio.spawn_protected(
                    finalize_stream(tracker, emitted_chars=emitted_chars)
                )
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.shield(task)

    async def _stream_chat_with_tools(
        self,
        use_case: AIUseCase,
        messages: list[ChatMessage],
        tools: list[ToolBinding],
        *,
        user_id: str | None,
        conversation_id: str | None,
        prompt_vars: dict[str, str] | None,
        extra_instructions: str | None = None,
    ) -> AsyncIterator[AIChunk]:
        """Tool-enabled streaming turn on the framework channel (agent.iter).

        The framework owns the FC loop (model -> tool -> feed-back -> continue)
        and FallbackModel keeps working, so tools survive a platform failover.
        We iterate graph nodes: model-request nodes stream delta/reasoning
        chunks; tool cards pushed by handlers into the loop state are flushed
        as AIChunk(kind="tool") as soon as the producing tool has run. Ledger,
        cancellation and empty-response discipline mirror the plain path.

        A handler's `end_turn` stops the loop after its batch of tool calls:
        the next node is the request carrying the tool results, which is not
        sent; it is kept only in the serialized turn (raw_parts), so every
        call there has its return. A turn whose only output is a card that
        stands on its own (ToolResult.fallback_text) ends with `done`, not
        with the empty-response error.
        """
        tracker = None
        emitted_chars = 0
        streamed_reasoning = ""
        full_reasoning_text = ""
        loop = ToolLoopState()
        try:
            agent, deps, history, prompt, model, routes = self._prepare(
                use_case, messages, user_id, prompt_vars, extra_instructions
            )
            toolset = to_pydantic_toolset(tools, loop)
            tracker = start_tracking(
                use_case, routes, user_id=user_id, conversation_id=conversation_id
            )
            # Entered manually for the same reason stream_chat does it: a
            # consumer disconnect must not unwind THROUGH the framework's
            # context manager (GeneratorExit cascade).
            run_cm = agent.iter(
                prompt,
                model=model,
                deps=deps,
                message_history=history,
                toolsets=[toolset],
                usage_limits=UsageLimits(request_limit=_TOOL_REQUEST_LIMIT),
            )
            run = await run_cm.__aenter__()
            interrupted: BaseException | None = None
            empty_response = False
            raw_parts = None
            unsent: list[ModelMessage] = []
            try:
                try:
                    async for node in run:
                        if loop.end_turn:
                            if Agent.is_model_request_node(node):
                                unsent.append(node.request)
                            break
                        if Agent.is_model_request_node(node):
                            loop.step += 1
                            async with node.stream(run.ctx) as node_stream:
                                async for event in node_stream:
                                    text_delta, reasoning_delta = (
                                        deltas_from_stream_event(event)
                                    )
                                    if reasoning_delta:
                                        streamed_reasoning += reasoning_delta
                                        yield AIChunk(
                                            kind="reasoning",
                                            reasoning_text=reasoning_delta,
                                        )
                                    if text_delta:
                                        emitted_chars += len(text_delta)
                                        loop.said = emitted_chars
                                        yield AIChunk(kind="delta", text=text_delta)
                        elif Agent.is_call_tools_node(node):
                            # Tools execute while this stream is consumed.
                            # Cards go out once the batch has run, with the
                            # framework's tool stream closed: a disconnect at
                            # that yield then never strands the tool stream
                            # (it runs in task groups), and the card still
                            # reaches the frontend before the closing answer.
                            async with node.stream(run.ctx) as node_stream:
                                async for _event in node_stream:
                                    pass
                        while loop.cards:
                            yield _card_chunk(loop.cards.pop(0))

                    token_usage = to_token_usage(run.usage)
                    result = run.result
                    if result is not None:
                        all_messages = result.all_messages()
                        new_messages = result.new_messages()
                    else:
                        # Stopped by end_turn: the run never reached End.
                        all_messages = [*run.all_messages(), *unsent]
                        new_messages = [*run.new_messages(), *unsent]
                    actual_model, request_id = response_metadata(all_messages)
                    full_reasoning_text = (
                        extract_reasoning_text(new_messages) or streamed_reasoning
                    )
                    reasoning_tail = ""
                    if full_reasoning_text.startswith(streamed_reasoning):
                        reasoning_tail = full_reasoning_text[
                            len(streamed_reasoning) :
                        ]
                    elif full_reasoning_text != streamed_reasoning:
                        reasoning_tail = full_reasoning_text
                    if reasoning_tail:
                        yield AIChunk(
                            kind="reasoning", reasoning_text=reasoning_tail
                        )
                    aio.spawn_protected(
                        record_success(
                            tracker,
                            usage=token_usage,
                            actual_model=actual_model,
                            request_id=request_id,
                            output_chars=emitted_chars,
                            cost_usd=response_cost_usd(all_messages),
                        )
                    )
                    if emitted_chars > 0 or loop.standalone_card:
                        yield AIChunk(kind="usage", usage=token_usage)
                        raw_parts = serialize_turn(new_messages)
                    else:
                        empty_response = True
                except (GeneratorExit, asyncio.CancelledError) as exc:
                    interrupted = exc
            finally:
                await run_cm.__aexit__(None, None, None)
            if interrupted is not None:
                raise interrupted
            if empty_response:
                yield AIChunk(
                    kind="error",
                    error_code="ai_provider_error",
                    error_message="model returned an empty response",
                )
                return
            yield AIChunk(
                kind="done",
                raw_parts=raw_parts,
                reasoning_text=full_reasoning_text or None,
            )
        except Exception as exc:
            error = map_framework_error(exc)
            if tracker is not None:
                await ensure_failure_recorded(tracker, error=exc)
            yield AIChunk(
                kind="error", error_code=error.code, error_message=error.message
            )
        finally:
            if tracker is not None:
                task = aio.spawn_protected(
                    finalize_stream(tracker, emitted_chars=emitted_chars)
                )
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.shield(task)

    async def generate[T](
        self,
        use_case: AIUseCase,
        prompt: str,
        output_type: type[T],
        *,
        user_id: str | None = None,
        prompt_vars: dict[str, str] | None = None,
        history: list[ChatMessage] | None = None,
        check: Callable[[T], list[str]] | None = None,
        retries: int | None = None,
        course_id: str | None = None,
    ) -> T:
        """Structured generation: one-shot prompt -> a validated pydantic model.

        Same facade discipline as chat — render prompt, resolve route,
        run, map errors, account usage (ai_usage_logs) — but the framework's
        structured output is handed back as our own model.

        history:  earlier turns placed before `prompt` (e.g. handing a draft
                  back to the model that drew it).
        check:    pure function over the parsed output returning problem
                  texts; non-empty -> the problems go back to the model and it
                  redoes the output. Must not touch the database (the call
                  holds no connection while the model runs).
        retries:  how many redos (failed check or unreadable output) before
                  giving up with AIOutputRejectedError carrying the last
                  problems. None = the framework default.
        course_id: written to the usage ledger with every attempt.
        """
        response = await self.generate_with_response(
            use_case,
            prompt,
            output_type,
            user_id=user_id,
            prompt_vars=prompt_vars,
            history=history,
            check=check,
            retries=retries,
            course_id=course_id,
        )
        return response.output

    async def generate_with_response[T](
        self,
        use_case: AIUseCase,
        prompt: str,
        output_type: type[T],
        *,
        user_id: str | None = None,
        prompt_vars: dict[str, str] | None = None,
        history: list[ChatMessage] | None = None,
        check: Callable[[T], list[str]] | None = None,
        retries: int | None = None,
        course_id: str | None = None,
    ) -> AIStructuredResponse[T]:
        """Structured generation with boundary metadata for opt-in callers.
        Keyword arguments as in generate()."""
        agent = structured_agent_for(use_case)
        routes = routes_for(use_case)
        deps = LemmaDeps(
            system_prompt=render_system_prompt(use_case, prompt_vars),
            user_id=user_id,
        )
        model = resolve(use_case)
        tracker = start_tracking(
            use_case, routes, user_id=user_id, course_id=course_id
        )
        last_problems: list[str] = []
        run_output = structured_output(
            output_type,
            check,
            last_problems=last_problems,
            retry_message=render_check_failed,
        )
        # Passed in so tokens spent by redone attempts are known on failure.
        run_usage = RunUsage()
        try:
            result = await agent.run(
                prompt,
                output_type=run_output,
                model=model,
                deps=deps,
                message_history=to_history(history) if history else None,
                retries=retries,
                usage=run_usage,
            )
        except asyncio.CancelledError as exc:
            # Task timeout / worker shutdown: the attempt was still billed.
            # spawn_protected for the same reason as the stream finalizers.
            aio.spawn_protected(
                ensure_failure_recorded(
                    tracker, error=exc, usage=to_token_usage(run_usage)
                )
            )
            raise
        except Exception as exc:
            await ensure_failure_recorded(
                tracker, error=exc, usage=to_token_usage(run_usage)
            )
            if is_output_retries_exhausted(exc):
                raise AIOutputRejectedError(
                    f"{use_case.value}: output rejected after all redos",
                    problems=list(last_problems) or [OUTPUT_UNREADABLE],
                    raw=exc,
                ) from exc
            raise map_framework_error(exc) from exc

        token_usage = to_token_usage(result.usage)
        new_messages = result.new_messages()
        actual_model, request_id = response_metadata(new_messages)
        reasoning_text = extract_reasoning_text(new_messages)
        route = tracker.current_route
        await record_success(
            tracker,
            usage=token_usage,
            actual_model=actual_model,
            request_id=request_id,
            output_chars=len(str(result.output)),
            cost_usd=response_cost_usd(new_messages),
        )
        return AIStructuredResponse(
            output=result.output,
            reasoning_text=reasoning_text,
            platform=route.platform,
            model=actual_model or route.model,
            usage=token_usage,
        )

    async def stream_generate[T](
        self,
        use_case: AIUseCase,
        prompt: str,
        output_type: type[T],
        *,
        user_id: str | None = None,
        prompt_vars: dict[str, str] | None = None,
    ) -> AsyncIterator[StructuredStreamEvent[T]]:
        """Structured generation, STREAMED: yield reasoning deltas as the model
        thinks, then exactly one terminal `result` (validated output) or `error`.

        Same facade discipline as generate(), but the answer streams: the visible
        thinking track is surfaced live while
        the structured output is assembled, then handed back validated via
        get_output(). Lifecycle mirrors stream_chat — entered manually so a
        consumer disconnect cancels via the official API instead of unwinding
        through the framework context manager, and the ledger is finalized on a
        protected task so an interrupted attempt is still booked.
        """
        tracker = None
        reasoning_chars = 0
        try:
            agent = structured_agent_for(use_case)
            routes = routes_for(use_case)
            deps = LemmaDeps(
                system_prompt=render_system_prompt(use_case, prompt_vars),
                user_id=user_id,
            )
            model = resolve(use_case)
            tracker = start_tracking(use_case, routes, user_id=user_id)
            stream_cm = agent.run_stream(
                prompt, output_type=output_type, model=model, deps=deps
            )
            stream = await stream_cm.__aenter__()
            interrupted: BaseException | None = None
            output: T | None = None
            result_usage = None
            previous_reasoning_text = ""
            try:
                try:
                    async for response in stream.stream_response():
                        (
                            _text_delta,
                            reasoning_delta,
                            _full_text,
                            previous_reasoning_text,
                        ) = stream_response_deltas(
                            response,
                            previous_text="",
                            previous_reasoning_text=previous_reasoning_text,
                        )
                        if reasoning_delta:
                            reasoning_chars += len(reasoning_delta)
                            yield StructuredStreamEvent(
                                kind="reasoning", reasoning_text=reasoning_delta
                            )
                    # First output matching output_type is the final result.
                    output = await stream.get_output()
                    # A reasoning tail can land in the final messages after the
                    # last streamed snapshot (same correction stream_chat makes).
                    full_reasoning_text = (
                        extract_reasoning_text(stream.new_messages())
                        or previous_reasoning_text
                    )
                    if full_reasoning_text.startswith(previous_reasoning_text):
                        reasoning_tail = full_reasoning_text[
                            len(previous_reasoning_text) :
                        ]
                        if reasoning_tail:
                            reasoning_chars += len(reasoning_tail)
                            yield StructuredStreamEvent(
                                kind="reasoning", reasoning_text=reasoning_tail
                            )
                    result_usage = to_token_usage(stream.usage)
                    all_messages = stream.all_messages()
                    actual_model, request_id = response_metadata(all_messages)
                    aio.spawn_protected(
                        record_success(
                            tracker,
                            usage=result_usage,
                            actual_model=actual_model,
                            request_id=request_id,
                            output_chars=len(str(output)),
                            cost_usd=response_cost_usd(all_messages),
                        )
                    )
                except (GeneratorExit, asyncio.CancelledError) as exc:
                    await stream.cancel()
                    interrupted = exc
            finally:
                await stream_cm.__aexit__(None, None, None)
            if interrupted is not None:
                raise interrupted
            yield StructuredStreamEvent(
                kind="result", result=output, usage=result_usage
            )
        except Exception as exc:
            error = map_framework_error(exc)
            if tracker is not None:
                await ensure_failure_recorded(tracker, error=exc)
            yield StructuredStreamEvent(
                kind="error", error_code=error.code, error_message=error.message
            )
        finally:
            if tracker is not None:
                task = aio.spawn_protected(
                    finalize_stream(tracker, emitted_chars=reasoning_chars)
                )
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.shield(task)

    def _prepare(
        self,
        use_case: AIUseCase,
        messages: list[ChatMessage],
        user_id: str | None,
        prompt_vars: dict[str, str] | None,
        extra_instructions: str | None = None,
    ) -> tuple[
        Agent[LemmaDeps, str],
        LemmaDeps,
        list[ModelMessage],
        str,
        Model,
        tuple[ModelRoute, ...],
    ]:
        agent = agent_for(use_case)
        routes = routes_for(use_case)
        system_prompt = render_system_prompt(use_case, prompt_vars)
        if extra_instructions:
            system_prompt = f"{system_prompt}\n\n{extra_instructions}"
        deps = LemmaDeps(system_prompt=system_prompt, user_id=user_id)
        history, prompt = split_history_and_prompt(messages)
        model = resolve(use_case)
        return agent, deps, history, prompt, model, routes


def _card_chunk(card: tuple[dict[str, Any], str | None]) -> AIChunk:
    payload, fallback_text = card
    return AIChunk(kind="tool", tool=payload, fallback_text=fallback_text)


ai_client = AIClient()
