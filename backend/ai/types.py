"""Boundary types shared with services/, schemas/ and models/.

This module is the only AI vocabulary the rest of the backend is allowed to
see. Framework types (ModelMessage, RunUsage, AgentRunResult, ...) must never
leak out of ai/ — conversion.py translates at the boundary.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class AIUseCase(StrEnum):
    TEXT_CHAT = "text_chat"
    VISION_CHAT = "vision_chat"
    VIDEO_QA = "video_qa"
    VIDEO_SUMMARY = "video_summary"
    VIDEO_LOCATE = "video_locate"
    # Course generation. Each value doubles as its prompt template name
    # (ai/prompts/templates/<value>.system.txt).
    COURSE_INTAKE = "course_intake"
    # 搜索前置: TOPIC_SEARCH expands broad queries from the USER REQUEST;
    # COURSE_COMPOSE selects from the real candidate pool and organizes the
    # chosen videos into modules -> lessons -> points.
    TOPIC_SEARCH = "topic_search"
    COURSE_COMPOSE = "course_compose"
    # Short conversational acknowledgement streamed BEFORE the course-planning
    # tool card is attached to a chat turn (the "AI replies first" beat). A
    # plain text agent like TEXT_CHAT, but with its own prompt so it stays a
    # tight intro instead of answering the topic itself.
    COURSE_PLAN_INTRO = "course_plan_intro"
    # AI 伴学: grounded video Q&A while watching a learning point — the model
    # sees the point's re-hosted video via the Gemini Files API and explains it.
    # A video use case (gemini_video channel), streamed with reasoning.
    COURSE_COMPANION = "course_companion"
    # Free Course: one use case per pipeline step, so the routing table can point
    # a step at its own model. Each value doubles as its prompt template name
    # (ai/prompts/templates/<value>.system.txt).
    FREE_COURSE_INTAKE = "free_course_intake"
    FREE_COURSE_MAP = "free_course_map"
    FREE_COURSE_GAP = "free_course_gap"
    FREE_COURSE_BLUEPRINT = "free_course_blueprint"
    FREE_COURSE_LESSON = "free_course_lesson"
    FREE_COURSE_FEEDBACK = "free_course_feedback"
    # Teaching session (Hyperknow-style: voice + board, step by step). Two cases
    # because the opening plan is one thinking call while every later turn happens
    # live in front of the learner — different latency budgets.
    FREE_COURSE_SESSION = "free_course_session"
    FREE_COURSE_SESSION_TURN = "free_course_session_turn"
    # Personal profile (`/me`): read one page the learner pointed at and draft
    # their background from it. Its own use case so the page's only model call
    # can be routed and priced on its own, and so its prompt
    # (`user_profile_extract`) can never be reached by a course step.
    USER_PROFILE_EXTRACT = "user_profile_extract"
    # Space Goal: read one sentence the learner just said and say whether it
    # contains a goal for this space. Its own use case because the honest answer
    # is usually "no goal here" — routing it apart makes "is this model
    # over-eager?" a question somebody can actually answer.
    SPACE_GOAL_EXTRACT = "space_goal_extract"
    # Seria P1/P2/P3: structured Rolling Horizon, real-time detour & offline replan planners.
    # Kept strictly inside ai/ so backend/seria/ remains 100% LLM-free.
    SERIA_INIT = "seria_init"
    SERIA_EXPAND = "seria_expand"
    SERIA_DETOUR = "seria_detour"
    SERIA_REPLAN = "seria_replan"


class VideoInputKind(StrEnum):
    YOUTUBE_URL = "youtube_url"
    PUBLIC_URL = "public_url"
    BASE64 = "base64"
    PROVIDER_FILE_ID = "provider_file_id"



class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str | list[dict[str, Any]]


class VideoInput(BaseModel):
    kind: VideoInputKind
    # For PROVIDER_FILE_ID this carries the provider file URI (genai File.uri);
    # for URL kinds it is the public video URL.
    url: str | None = None
    base64_data: str | None = None
    file_id: str | None = None
    # file_id is platform-private: a Gemini Files API id means nothing to
    # OpenRouter. Resolution must refuse cross-platform reuse.
    file_platform: str | None = None
    mime_type: str | None = None
    # Provider files auto-delete (~48h on Gemini Files API); reuse must check
    # this before sending (终稿 8.3).
    expires_at: datetime | None = None


class TokenUsage(BaseModel):
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    reasoning_tokens: int | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class AIResponse(BaseModel):
    text: str
    reasoning_text: str | None = None
    platform: str
    # Actual model that answered. After a fallback this can differ from the
    # primary route; response metadata wins over the routing table.
    model: str
    usage: TokenUsage | None = None


class AIStructuredResponse(BaseModel, Generic[T]):
    output: T
    reasoning_text: str | None = None
    platform: str
    model: str
    usage: TokenUsage | None = None


class StructuredStreamEvent(BaseModel, Generic[T]):
    """One typed event from AIClient.stream_generate (streamed structured gen).

    Counterpart to AIChunk for the structured path: instead of text deltas it
    streams the THINKING track, then hands back the validated output.

    - reasoning -> an incremental thinking delta (the visible "thinking" track);
    - result    -> the final validated structured output (terminal, success);
    - error     -> a mapped business error code/message (terminal, failure).

    Exactly one terminal event (result or error) ends the stream. `usage` is
    carried on the result event for callers that want it.
    """

    kind: Literal["reasoning", "result", "error"]
    reasoning_text: str | None = None
    result: T | None = None
    usage: TokenUsage | None = None
    error_code: str | None = None
    error_message: str | None = None


class AIChunk(BaseModel):
    """One typed streaming event from the AIClient facade.

    services/ subscribe to these for persistence; the API layer encodes them
    to SSE via ai/streaming.py. Exactly one terminal event ends every stream:
    done (success) or error (failure — possibly after some deltas).
    """

    kind: Literal[
        "delta",
        "reasoning",
        "usage",
        "done",
        "error",
        "tool",
        "preparing",
        "context",
    ]
    # delta
    text: str | None = None
    # reasoning: internal-only thinking delta/full text, not exposed over SSE yet
    reasoning_text: str | None = None
    # usage
    usage: TokenUsage | None = None
    # done: framework-serialized turn (schema-tagged) for ai_messages.raw_parts_json
    raw_parts: dict[str, Any] | None = None
    # error
    error_code: str | None = None
    error_message: str | None = None
    # tool: a wire-ready (camelCase) payload attaching a tool card to this turn,
    # e.g. {"type": "course_planning", "courseId": "<uuid>"}. Lemma-owned, not
    # framework-shaped; the frontend renders the matching tool block.
    tool: dict[str, Any] | None = None
    # context: a wire-ready (camelCase) digest of what the agent could see for
    # this turn — the space's sources, which were excerpted, history size. Emitted
    # once, just before done, so the UI can show the same digest that was
    # persisted. Lemma-owned; the ai layer only relays it.
    context: dict[str, Any] | None = None


class ModelRoute(BaseModel):
    platform: str  # "aihubmix" / "openrouter"
    adapter: str  # "openai_compatible" / "openrouter" / "gemini_video"
    model: str
    # Lower number wins; multiple routes for one use case form a fallback chain.
    priority: int = 0
    timeout_s: float = 30
    # Platform-specific passthrough, e.g. openrouter_models / openrouter_provider.
    extra: dict[str, Any] = Field(default_factory=dict)
