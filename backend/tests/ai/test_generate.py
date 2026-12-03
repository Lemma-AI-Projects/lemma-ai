"""ai/ generate extension: history, check + redo, retries, course_id ledger.

Scripted with the framework's FunctionModel: no network. The ledger's
database write is swapped for a list, so no database either.
"""

import asyncio
import json
import uuid
from typing import Any

import pytest
from pydantic import BaseModel
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    TextPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

import ai.client as client_module
import ai.usage as usage_module
from ai import AIClient, AIOutputRejectedError, AIUseCase, ChatMessage
from ai.config import get_routes, routes_for, validate_routes
from ai.errors import OUTPUT_UNREADABLE, AIConfigError
from core.config import settings

USE_CASE = AIUseCase.COURSE_MAP_DRAW
COURSE_ID = str(uuid.uuid4())


class Answer(BaseModel):
    n: int


@pytest.fixture
def ledger(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    async def fake_persist(record: dict[str, Any], **ids: Any) -> None:
        rows.append({**record, **ids})

    monkeypatch.setattr(usage_module, "_persist", fake_persist)
    monkeypatch.setattr(client_module, "render_system_prompt", lambda uc, v=None: "SYS")
    return rows


def reply(info: AgentInfo, args: dict[str, Any]) -> ModelResponse:
    """The structured answer in whichever output mode the run asked for."""
    if info.output_tools:
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])
    return ModelResponse(parts=[TextPart(content=json.dumps(args, ensure_ascii=False))])


def script(monkeypatch: pytest.MonkeyPatch, answers: list[Any]) -> list[list[ModelMessage]]:
    """Each call answers the next item (dict -> the structured output)."""
    seen: list[list[ModelMessage]] = []

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(list(messages))
        assert info.model_request_parameters.output_mode == "native"
        args = answers[min(len(seen), len(answers)) - 1]
        return reply(info, args)

    monkeypatch.setattr(client_module, "resolve", lambda use_case: FunctionModel(respond))
    return seen


def retry_texts(messages: list[ModelMessage]) -> list[str]:
    return [
        part.model_response()
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, RetryPromptPart)
    ]


def at_least_three(answer: Answer) -> list[str]:
    return [] if answer.n >= 3 else [f"n 是 {answer.n}，小于 3"]


async def test_failed_check_sends_the_problems_back_and_the_redo_passes(monkeypatch, ledger):
    seen = script(monkeypatch, [{"n": 1}, {"n": 3}])
    out = await AIClient().generate(
        USE_CASE, "draw", Answer, check=at_least_three, retries=2, course_id=COURSE_ID
    )
    assert out == Answer(n=3)
    assert len(seen) == 2
    assert retry_texts(seen[0]) == []
    second = retry_texts(seen[1])
    assert len(second) == 1
    assert "n 是 1，小于 3" in second[0]
    assert "没有通过检查" in second[0]


async def test_exhausted_redos_raise_with_the_last_problems(monkeypatch, ledger):
    seen = script(monkeypatch, [{"n": 0}, {"n": 1}, {"n": 2}])
    with pytest.raises(AIOutputRejectedError) as caught:
        await AIClient().generate(
            USE_CASE, "draw", Answer, check=at_least_three, retries=2, course_id=COURSE_ID
        )
    assert len(seen) == 3
    assert caught.value.problems == ["n 是 2，小于 3"]
    assert caught.value.code == "ai_output_rejected"


async def test_unreadable_output_counts_as_one_redo(monkeypatch, ledger):
    seen = script(monkeypatch, [{"n": "not a number"}, {"n": 5}])
    out = await AIClient().generate(USE_CASE, "draw", Answer, check=at_least_three, retries=1)
    assert out == Answer(n=5)
    assert len(seen) == 2

    seen = script(monkeypatch, [{"n": "x"}, {"n": "y"}])
    with pytest.raises(AIOutputRejectedError) as caught:
        await AIClient().generate(USE_CASE, "draw", Answer, check=at_least_three, retries=1)
    assert len(seen) == 2
    assert caught.value.problems == [OUTPUT_UNREADABLE]


async def test_history_goes_before_the_prompt(monkeypatch, ledger):
    seen = script(monkeypatch, [{"n": 4}])
    history = [
        ChatMessage(role="user", content="画一张图"),
        ChatMessage(role="assistant", content='{"points": ["a"]}'),
    ]
    await AIClient().generate(USE_CASE, "改一下", Answer, history=history)
    first = seen[0]
    assert isinstance(first[0], ModelRequest)
    assert isinstance(first[0].parts[-1], UserPromptPart)
    assert first[0].parts[-1].content == "画一张图"
    assert isinstance(first[1], ModelResponse)
    assert isinstance(first[1].parts[0], TextPart)
    assert first[1].parts[0].content == '{"points": ["a"]}'
    last_prompts = [p for p in first[2].parts if isinstance(p, UserPromptPart)]
    assert last_prompts[-1].content == "改一下"


async def test_ledger_row_carries_course_id_and_all_tokens(monkeypatch, ledger):
    script(monkeypatch, [{"n": 1}, {"n": 9}])
    response = await AIClient().generate_with_response(
        USE_CASE, "draw", Answer, check=at_least_three, retries=1, course_id=COURSE_ID
    )
    assert len(ledger) == 1
    row = ledger[0]
    assert row["success"] is True
    assert row["course_id"] == COURSE_ID
    assert row["use_case"] == "course_map_draw"
    assert row["total_tokens"] == response.usage.total_tokens > 0


async def test_rejected_run_still_books_the_spent_tokens(monkeypatch, ledger):
    script(monkeypatch, [{"n": 0}])
    with pytest.raises(AIOutputRejectedError):
        await AIClient().generate(
            USE_CASE, "draw", Answer, check=at_least_three, retries=1, course_id=COURSE_ID
        )
    assert len(ledger) == 1
    row = ledger[0]
    assert row["success"] is False
    assert row["course_id"] == COURSE_ID
    assert row["error_type"] == "UnexpectedModelBehavior"
    assert row["total_tokens"] and row["total_tokens"] > 0
    assert row["usage_missing"] is False


async def test_cancelled_call_is_still_booked(monkeypatch, ledger):
    async def slow(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        await asyncio.sleep(5)
        return reply(info, {"n": 1})

    monkeypatch.setattr(client_module, "resolve", lambda use_case: FunctionModel(slow))
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            await AIClient().generate(USE_CASE, "draw", Answer, course_id=COURSE_ID)
    await asyncio.sleep(0.05)
    assert len(ledger) == 1
    assert ledger[0]["success"] is False
    assert ledger[0]["error_type"] == "CancelledError"
    assert ledger[0]["course_id"] == COURSE_ID


async def test_without_check_the_plain_output_type_is_used(monkeypatch, ledger):
    script(monkeypatch, [{"n": 1}])
    assert await AIClient().generate(USE_CASE, "draw", Answer) == Answer(n=1)


def test_default_routes_one_tested_line_per_use_case(monkeypatch):
    monkeypatch.setattr(settings, "ai_routes_json", "")
    get_routes.cache_clear()
    try:
        # The ordinary chat and the course chat: one model, so a conversation
        # never changes models; one platform, the one tested with replayed
        # tool history.
        for use_case in (AIUseCase.TEXT_CHAT, AIUseCase.COURSE_CHAT):
            assert [(r.platform, r.model, r.timeout_s) for r in routes_for(use_case)] == [
                ("aihubmix", "deepseek-v4.1-flash-1017", 60),
            ]
        # The two 建课 calls: AiHubMix only, with room for long structured answers.
        build = {AIUseCase.COURSE_MAP_DRAW: 180, AIUseCase.COURSE_SYLLABUS: 180, AIUseCase.COURSE_REVISE: 180}
        assert {use_case for use_case in AIUseCase if use_case.value.startswith("course_")} == {
            AIUseCase.COURSE_CHAT,
            *build,
        }
        for use_case, timeout in build.items():
            assert [(r.platform, r.model, r.timeout_s) for r in routes_for(use_case)] == [
                ("aihubmix", "deepseek-v4.1-flash-1017", timeout)
            ]
        validate_routes()
    finally:
        get_routes.cache_clear()


@pytest.mark.parametrize(
    "route",
    [
        # OpenRouter put back by hand: never tested with replayed tool history.
        {"platform": "openrouter", "adapter": "openrouter", "model": "deepseek/deepseek-v4.1-flash-1017"},
        # Another model on the tested platform is another line.
        {"platform": "aihubmix", "adapter": "openai_compatible", "model": "gemini-3.1-flash-lite"},
    ],
)
@pytest.mark.parametrize("use_case", ["text_chat", "course_chat"])
def test_a_chat_route_not_tested_with_tool_history_stops_the_startup(monkeypatch, use_case, route):
    tested = {"platform": "aihubmix", "adapter": "openai_compatible", "model": "deepseek-v4.1-flash-1017", "priority": 0}
    monkeypatch.setattr(settings, "ai_routes_json", json.dumps({use_case: [tested, {**route, "priority": 1}]}))
    get_routes.cache_clear()
    try:
        with pytest.raises(AIConfigError, match="replayed tool-call history"):
            validate_routes()
    finally:
        get_routes.cache_clear()


def test_a_builder_route_is_not_held_to_the_tool_history_list(monkeypatch):
    other = {"platform": "aihubmix", "adapter": "openai_compatible", "model": "some-other-model", "priority": 0}
    monkeypatch.setattr(settings, "ai_routes_json", json.dumps({"course_syllabus": [other]}))
    get_routes.cache_clear()
    try:
        validate_routes()
    finally:
        get_routes.cache_clear()


def test_env_override_replaces_only_the_named_use_case(monkeypatch):
    monkeypatch.setattr(
        settings,
        "ai_routes_json",
        '{"text_chat": [{"platform": "openrouter", "adapter": "openrouter",'
        ' "model": "x/y", "priority": 0, "timeout_s": 12}]}',
    )
    get_routes.cache_clear()
    try:
        assert [(r.model, r.timeout_s) for r in routes_for(AIUseCase.TEXT_CHAT)] == [("x/y", 12)]
        assert routes_for(AIUseCase.COURSE_SYLLABUS)[0].timeout_s == 180
    finally:
        get_routes.cache_clear()
