"""API contract for AI chat (rules 第十章: every request/response has a schema).

Phase 2 contract: conversation history lives SERVER-SIDE. Every request is
one new user turn: either one user message, or the answer to a questionnaire
the assistant sent (questionnaireAnswer, existing conversations only). Pass
conversationId to continue an existing conversation, omit it to start a new
one. The response carries the conversation id in the X-Conversation-Id
header.

The response body of POST /api/v1/chat is an SSE stream, not JSON. The wire
protocol is owned by ai/streaming.py; for reference the events are:

    event: delta   data: {"text": "..."}
    event: reasoning data: {"text": "..."}
    event: usage   data: {"inputTokens": n, "outputTokens": n, "totalTokens": n}
    event: tool    data: {"type": "desmos_graph", "graphId": "<uuid>"}
    event: done    data: {}
    event: error   data: {"code": "<business code>", "message": "..."}

A `tool` event is emitted when a plugin tool the model called attaches a card
to the turn. After a questionnaire card nothing more comes from the model:
at most one `delta` (the fallback sentence, when the model said nothing
before asking), then `done`.
"""

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

from schemas.course_build import CourseBuildIn
from schemas.questionnaire import QuestionnaireAnswerIn

# A course's 原话 (the first message of a 课程生成模式 conversation).
MAX_COURSE_REQUEST_CHARS = 2000


class ChatMessageIn(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    role: Literal["user"]
    content: str = Field(min_length=1, max_length=32_000)


class ChatRequest(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    # None -> start a new conversation. The list shape (instead of a single
    # message field) is kept for wire compatibility with Phase 1 clients and
    # future needs (e.g. edited-turn regeneration).
    conversation_id: uuid.UUID | None = None
    # Only meaningful when starting a NEW conversation: the conversation is
    # born inside this project. Ignored when conversationId is present
    # (moving an existing conversation goes through PATCH /conversations).
    project_id: uuid.UUID | None = None
    messages: list[ChatMessageIn] | None = Field(default=None, min_length=1, max_length=1)
    # Instead of messages: the user's answer to an open questionnaire.
    questionnaire_answer: QuestionnaireAnswerIn | None = None
    # Only with the first message of a NEW conversation: the conversation is
    # in 课程生成模式 with these course settings, for good.
    course_build: CourseBuildIn | None = None

    @field_validator("messages")
    @classmethod
    def single_user_message(cls, value: list[ChatMessageIn] | None) -> list[ChatMessageIn] | None:
        if value is not None and value[-1].role != "user":
            raise ValueError("last message must come from the user")
        return value

    @model_validator(mode="after")
    def one_kind_of_turn(self) -> "ChatRequest":
        if (self.messages is None) == (self.questionnaire_answer is None):
            raise ValueError("send either messages or questionnaireAnswer")
        if self.questionnaire_answer is not None and self.conversation_id is None:
            raise ValueError("questionnaireAnswer needs conversationId")
        if self.course_build is not None:
            if self.conversation_id is not None or self.messages is None:
                raise ValueError("courseBuild comes only with the first message of a new conversation")
            if len(self.messages[-1].content) > MAX_COURSE_REQUEST_CHARS:
                raise ValueError(f"a course's first message is at most {MAX_COURSE_REQUEST_CHARS} characters")
        return self

    @property
    def user_content(self) -> str:
        """The typed message (requests with `messages` only)."""
        assert self.messages is not None
        return self.messages[-1].content
