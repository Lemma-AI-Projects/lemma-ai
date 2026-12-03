import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base


class AiConversation(Base):
    __tablename__ = "ai_conversations"
    # Sidebar query is WHERE user_id ORDER BY updated_at DESC — the composite
    # index serves filter + order in one pass and (leftmost column) covers
    # plain user_id lookups, so no separate single-column index.
    # Project chat list is WHERE project_id ORDER BY updated_at DESC — same
    # pattern, own composite.
    __table_args__ = (
        Index("ix_ai_conversations_user_id_updated_at", "user_id", "updated_at"),
        Index(
            "ix_ai_conversations_project_id_updated_at", "project_id", "updated_at"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Single-home project link (拍板 2026-06-13): a conversation lives in at
    # most one project. SET NULL on project delete — conversations fall back
    # to the main list, never cascade-deleted (data safety over tidiness).
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str | None] = mapped_column(String, nullable=True)
    # 课程生成模式: the course settings the home page sent with the first
    # message (course_builder.CourseSettings: {"volume", "schedule":
    # {"weekdays", "period", "end_date"} | null}). NULL for an ordinary chat. Written with the conversation row and never
    # changed; whether the course mode is still on is derived from the course
    # (services/course_conversation_service.py).
    course_settings_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    # 课程生成模式: the slot table (槽位表) — what the conversation has
    # settled so far, one flat object so a turn's edits merge key by key
    # (shape and rules: services/course_builder/slot_table.py). NULL until
    # the first turn that fills something in. Each turn's end merges its
    # edits onto whatever is here; nothing rewrites the whole object.
    course_requirements_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class AiMessage(Base):
    """Dual-track message storage (终稿第十一章, 防框架 schema 锁定).

    role + content_text are the SOURCE OF TRUTH (display, search, migration).
    raw_parts_json is an optional attachment: the framework-serialized message
    (ModelMessagesTypeAdapter) for exact multimodal/tool-call history rebuild.
    A framework major upgrade can never break the neutral columns.
    """

    __tablename__ = "ai_messages"
    __table_args__ = (
        CheckConstraint(
            "role in ('system', 'user', 'assistant')",
            name="ck_ai_messages_role",
        ),
        # History rebuild/display is WHERE conversation_id ORDER BY created_at;
        # composite covers both, leftmost column replaces the single index.
        Index("ix_ai_messages_conversation_id_created_at", "conversation_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ai_conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String, nullable=False)
    content_text: Mapped[str] = mapped_column(Text, nullable=False)
    # Provider-returned thinking/reasoning text, stored separately from the
    # visible answer so content_text remains the display/history truth.
    reasoning_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_parts_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    # Optional reference to an interactive tool card attached to this turn, e.g.
    # {"type": "desmos_graph", "graphId": "<uuid>"}. The card's DATA lives in
    # its own domain table; this only records which tool sits here and
    # where, so history reload can re-render it in place. Discriminated by
    # `type` so future tools (quiz/flashcards) reuse the same column.
    tool_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # Assistant messages: Lemma's own record of the tools this turn called
    # ({"calls": [{"tool", "args", "result", "step", "at"}], "silent"?} —
    # services/tool_records.py), written as each tool returns, so an
    # interrupted turn has it too. Later turns' history is rebuilt from it
    # (the calls replayed in place); raw_parts_json is never read for that.
    # Internal: not returned by the messages endpoint.
    tool_log_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
