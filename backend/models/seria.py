"""Seria sequence orchestrator ORM models (6 core tables).

Design invariants enforced at the schema layer:
- Space-scoped composite keys `(space_id, id)` on tracks and chunks guarantee
  that tracks, parent links, detour links, and prerequisite edges can NEVER
  cross Learn Space boundaries.
- `seria_spaces.revision` acts as the optimistic-concurrency version counter;
  every write locks the space row (`SELECT ... FOR UPDATE`), verifies
  `expected_revision`, and writes an append-only row into `seria_revisions`.
- Chunks are never physically deleted in normal operation; terminal states
  (`completed`, `skipped`, `archived`) are immutable by kernel validation.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base

SERIA_TRACK_KINDS = ("primary_goal", "exploration", "review")
SERIA_TRACK_STATUSES = ("active", "paused", "archived")

SERIA_CHUNK_KINDS = (
    "meta_empty",
    "milestone_group",
    "concept_intro",
    "guided_practice",
    "contrastive_drill",
    "reading_session",
    "synthesis_reflection",
    "mastery_check",
)
SERIA_CHUNK_STATUSES = (
    "draft",
    "queued",
    "ready",
    "active",
    "paused",
    "detoured",
    "completed",
    "skipped",
    "archived",
)
SERIA_CHUNK_ORIGINS = (
    "init",
    "remedial_detour",
    "user_branch",
    "offline_replan",
    "milestone",
    "user_manual",
)
SERIA_PRIORITIES = ("high", "normal", "low")
SERIA_PRESENTATION_KINDS = (
    "terrafly_board",
    "pdf_reader",
    "practice_drill",
    "voice_dialogue",
    "conversation",
    "meta_onboarding",
)
SERIA_HORIZON_TIERS = ("near", "far")
SERIA_EDGE_KINDS = ("prerequisite", "recommended")
SERIA_ACTORS = ("user", "global_agent", "offline_replan", "system")
SERIA_AUTONOMY_LEVELS = ("L0", "L1", "L2", "L3", "user")
SERIA_TRIGGER_KINDS = (
    "init",
    "manual",
    "detour",
    "thread_exit",
    "state_event",
    "offline_replan",
    "proposal_accept",
    "undo",
    "transition",
)
SERIA_PROPOSAL_STATUSES = ("pending", "accepted", "rejected", "expired")


class SeriaSpace(Base):
    """Per-Space root record holding optimistic-lock revision & dirty flags."""

    __tablename__ = "seria_spaces"
    __table_args__ = (
        Index("ix_seria_spaces_user_id", "user_id"),
        CheckConstraint("revision >= 0", name="ck_seria_spaces_revision_nonneg"),
    )

    space_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    dirty_flags_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    last_planned_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True), nullable=True
    )
    last_activity_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True), nullable=True
    )
    active_thread_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class SeriaTrackRow(Base):
    """Learning track inside a Space's Seria (primary_goal / exploration / review)."""

    __tablename__ = "seria_tracks"
    __table_args__ = (
        Index("ix_seria_tracks_space_status", "space_id", "status"),
        CheckConstraint("length(btrim(id)) > 0", name="ck_seria_tracks_id_not_blank"),
        CheckConstraint(
            "length(btrim(title)) > 0", name="ck_seria_tracks_title_not_blank"
        ),
        CheckConstraint(
            "kind in ('primary_goal', 'exploration', 'review')",
            name="ck_seria_tracks_kind",
        ),
        CheckConstraint(
            "status in ('active', 'paused', 'archived')",
            name="ck_seria_tracks_status",
        ),
        CheckConstraint(
            "priority in ('high', 'normal', 'low')",
            name="ck_seria_tracks_priority",
        ),
    )

    space_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("seria_spaces.space_id", ondelete="CASCADE"),
        primary_key=True,
    )
    id: Mapped[str] = mapped_column(String, primary_key=True)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(
        String, nullable=False, server_default="active"
    )
    priority: Mapped[str] = mapped_column(
        String, nullable=False, server_default="normal"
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


class SeriaChunkRow(Base):
    """Unit of orchestration: strictly-typed Core columns + polymorphic JSONB Payload."""

    __tablename__ = "seria_chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["space_id", "track_id"],
            ["seria_tracks.space_id", "seria_tracks.id"],
            ondelete="CASCADE",
            name="fk_seria_chunks_track",
        ),
        ForeignKeyConstraint(
            ["space_id", "parent_id"],
            ["seria_chunks.space_id", "seria_chunks.id"],
            deferrable=True,
            initially="DEFERRED",
            name="fk_seria_chunks_parent",
        ),
        ForeignKeyConstraint(
            ["space_id", "detour_of"],
            ["seria_chunks.space_id", "seria_chunks.id"],
            deferrable=True,
            initially="DEFERRED",
            name="fk_seria_chunks_detour",
        ),
        Index("ix_seria_chunks_space_status", "space_id", "status"),
        Index("ix_seria_chunks_track_order", "space_id", "track_id", "order_key"),
        Index("ix_seria_chunks_parent", "space_id", "parent_id"),
        Index("ix_seria_chunks_detour", "space_id", "detour_of"),
        CheckConstraint("length(btrim(id)) > 0", name="ck_seria_chunks_id_not_blank"),
        CheckConstraint(
            "length(btrim(title)) > 0", name="ck_seria_chunks_title_not_blank"
        ),
        CheckConstraint(
            "parent_id is null or parent_id <> id",
            name="ck_seria_chunks_no_self_parent",
        ),
        CheckConstraint(
            "detour_of is null or detour_of <> id",
            name="ck_seria_chunks_no_self_detour",
        ),
        CheckConstraint(
            "chunk_kind in ('meta_empty', 'milestone_group', 'concept_intro', "
            "'guided_practice', 'contrastive_drill', 'reading_session', "
            "'synthesis_reflection', 'mastery_check')",
            name="ck_seria_chunks_kind",
        ),
        CheckConstraint(
            "status in ('draft', 'queued', 'ready', 'active', 'paused', "
            "'detoured', 'completed', 'skipped', 'archived')",
            name="ck_seria_chunks_status",
        ),
        CheckConstraint(
            "origin in ('init', 'remedial_detour', 'user_branch', "
            "'offline_replan', 'milestone', 'user_manual')",
            name="ck_seria_chunks_origin",
        ),
        CheckConstraint(
            "priority in ('high', 'normal', 'low')",
            name="ck_seria_chunks_priority",
        ),
        CheckConstraint(
            "presentation_kind in ('terrafly_board', 'pdf_reader', 'practice_drill', "
            "'voice_dialogue', 'conversation', 'meta_onboarding')",
            name="ck_seria_chunks_presentation",
        ),
        CheckConstraint(
            "horizon_tier in ('near', 'far')",
            name="ck_seria_chunks_horizon",
        ),
    )

    space_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("seria_spaces.space_id", ondelete="CASCADE"),
        primary_key=True,
    )
    id: Mapped[str] = mapped_column(String, primary_key=True)
    track_id: Mapped[str] = mapped_column(String, nullable=False)
    parent_id: Mapped[str | None] = mapped_column(String, nullable=True)
    detour_of: Mapped[str | None] = mapped_column(String, nullable=True)
    order_key: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    chunk_kind: Mapped[str] = mapped_column(String, nullable=False)
    is_composite: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    title: Mapped[str] = mapped_column(String, nullable=False)
    objective: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    status: Mapped[str] = mapped_column(String, nullable=False)
    origin: Mapped[str] = mapped_column(String, nullable=False)
    priority: Mapped[str] = mapped_column(
        String, nullable=False, server_default="normal"
    )
    pinned_by_user: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    method_hint: Mapped[str | None] = mapped_column(String, nullable=True)
    presentation_kind: Mapped[str] = mapped_column(String, nullable=False)
    horizon_tier: Mapped[str] = mapped_column(
        String, nullable=False, server_default="near"
    )
    kp_refs_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    source_refs_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    completion_spec_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    checkpoint_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True
    )
    payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    updated_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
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


class SeriaChunkEdgeRow(Base):
    """Directed dependency edge `before_id -> after_id` within one Space."""

    __tablename__ = "seria_chunk_edges"
    __table_args__ = (
        ForeignKeyConstraint(
            ["space_id", "before_id"],
            ["seria_chunks.space_id", "seria_chunks.id"],
            ondelete="CASCADE",
            name="fk_seria_edges_before",
        ),
        ForeignKeyConstraint(
            ["space_id", "after_id"],
            ["seria_chunks.space_id", "seria_chunks.id"],
            ondelete="CASCADE",
            name="fk_seria_edges_after",
        ),
        CheckConstraint("before_id <> after_id", name="ck_seria_edges_no_self_loop"),
        CheckConstraint(
            "edge_kind in ('prerequisite', 'recommended')",
            name="ck_seria_edges_kind",
        ),
    )

    space_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("seria_spaces.space_id", ondelete="CASCADE"),
        primary_key=True,
    )
    before_id: Mapped[str] = mapped_column(String, primary_key=True)
    after_id: Mapped[str] = mapped_column(String, primary_key=True)
    edge_kind: Mapped[str] = mapped_column(
        String, nullable=False, server_default="prerequisite"
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class SeriaRevisionRow(Base):
    """Append-only audit ledger of every Seria state transition + undo snapshot."""

    __tablename__ = "seria_revisions"
    __table_args__ = (
        CheckConstraint("revision >= 1", name="ck_seria_revisions_positive"),
        CheckConstraint(
            "actor in ('user', 'global_agent', 'offline_replan', 'system')",
            name="ck_seria_revisions_actor",
        ),
        CheckConstraint(
            "autonomy_level in ('L0', 'L1', 'L2', 'L3', 'user')",
            name="ck_seria_revisions_autonomy",
        ),
        CheckConstraint(
            "trigger_kind in ('init', 'manual', 'detour', 'thread_exit', "
            "'state_event', 'offline_replan', 'proposal_accept', 'undo', 'transition')",
            name="ck_seria_revisions_trigger",
        ),
    )

    space_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("seria_spaces.space_id", ondelete="CASCADE"),
        primary_key=True,
    )
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str] = mapped_column(String, nullable=False)
    autonomy_level: Mapped[str] = mapped_column(String, nullable=False)
    trigger_kind: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    evidence_refs_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    patches_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    inverse_patches_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    undone_by_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class SeriaProposalRow(Base):
    """L2 human-in-the-loop approval queue for high-impact Seria mutations."""

    __tablename__ = "seria_proposals"
    __table_args__ = (
        Index("ix_seria_proposals_space_status", "space_id", "status"),
        CheckConstraint(
            "status in ('pending', 'accepted', 'rejected', 'expired')",
            name="ck_seria_proposals_status",
        ),
        CheckConstraint(
            "actor in ('global_agent', 'offline_replan', 'system')",
            name="ck_seria_proposals_actor",
        ),
        CheckConstraint(
            "length(btrim(summary)) > 0", name="ck_seria_proposals_summary_not_blank"
        ),
        CheckConstraint(
            "length(btrim(reason)) > 0", name="ck_seria_proposals_reason_not_blank"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    space_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("seria_spaces.space_id", ondelete="CASCADE"),
        nullable=False,
    )
    base_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String, nullable=False, server_default="pending"
    )
    actor: Mapped[str] = mapped_column(
        String, nullable=False, server_default="global_agent"
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    patches_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    evidence_refs_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    applied_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMP(timezone=True), nullable=True
    )
