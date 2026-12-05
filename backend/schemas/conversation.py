"""API contracts for conversation CRUD (rules 第十章). Wire format is camelCase."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel


class ConversationOut(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, from_attributes=True
    )

    id: uuid.UUID
    title: str | None
    updated_at: datetime


class ConversationDetailOut(BaseModel):
    """Single-conversation detail: the chat page's own source of truth.

    List caches can't serve this — the main list excludes project-homed
    conversations by design, so title/project lookups by id need a real
    endpoint (bug found 2026-06-13: rename dialog opened empty for them).
    """

    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, from_attributes=True
    )

    id: uuid.UUID
    title: str | None
    project_id: uuid.UUID | None
    updated_at: datetime


class ConversationMessageOut(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, from_attributes=True
    )

    id: uuid.UUID
    role: Literal["system", "user", "assistant"]
    # DB column is content_text (dual-track storage); the wire keeps the same
    # `content` name the chat request uses.
    content: str = Field(validation_alias="content_text")
    # Provider-returned thinking/reasoning track. Separate from content so the
    # visible answer remains the content_text source of truth.
    reasoning_text: str | None = None
    # Optional tool card attached to this turn (wire-shaped, e.g.
    # {"type": "desmos_graph", "graphId": "..."}); lets reload re-render the
    # card in place. Sourced from the ai_messages.tool_json column. A
    # questionnaire card ({"type": "questionnaire", ...}) also carries its
    # derived "status" (open | answered | closed: open only while it is the
    # conversation's last message; closed once the user typed instead of
    # answering, after which it can't be answered); the user message that
    # answered it carries {"type": "questionnaire_answer", "questionnaireId",
    # "questions", "answers"}. A course card ({"type": "course_build",
    # "courseId", "runId", "kind": build | retry | revise}) also carries
    # "run": the run of the build it shows, as schemas/course_build.py
    # BuildRunOut (null when the run isn't recorded or the course is gone).
    # So does a course's 系统通知 (role system; {"type": "course_event",
    # "courseId", "event": ready | revised | unchanged | failed |
    # revise_failed, "runId"}): for ready and revised, run.version says where
    # the version that run produced stands now.
    tool: dict[str, Any] | None = Field(default=None, validation_alias="tool_json")
    created_at: datetime


class ConversationUpdateIn(BaseModel):
    """PATCH payload: rename and/or move between projects.

    projectId has move-out semantics on explicit null — "field absent" and
    "field: null" mean different things, distinguished via model_fields_set.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    title: str | None = Field(default=None, min_length=1, max_length=200)
    # set uuid -> move into that project; set null -> move out to main list
    project_id: uuid.UUID | None = None

    @property
    def moves_project(self) -> bool:
        return "project_id" in self.model_fields_set

    @model_validator(mode="after")
    def at_least_one_field(self) -> "ConversationUpdateIn":
        if self.title is None and not self.moves_project:
            raise ValueError("provide title and/or projectId")
        return self
