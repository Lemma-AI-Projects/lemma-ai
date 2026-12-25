"""seria core tables: spaces, tracks, chunks, edges, revisions, proposals

P0 deterministic sequence orchestrator schema (`new era plan/02-seria-execution-plan.md` §3).
Composite `(space_id, id)` primary and foreign keys enforce at the database level
that tracks, parent hierarchies, detour pointers, and prerequisite edges can never
cross Learn Space boundaries.

Revision ID: c9d4e5f6a7b8
Revises: b8e1c4a90f21
"""

from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c9d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "b8e1c4a90f21"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "seria_spaces",
        sa.Column("space_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "dirty_flags_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("last_planned_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("last_activity_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("active_thread_id", sa.String(), nullable=True),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("revision >= 0", name="ck_seria_spaces_revision_nonneg"),
        sa.ForeignKeyConstraint(["space_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["profiles.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("space_id"),
    )
    op.create_index("ix_seria_spaces_user_id", "seria_spaces", ["user_id"])

    op.create_table(
        "seria_tracks",
        sa.Column("space_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("status", sa.String(), server_default="active", nullable=False),
        sa.Column("priority", sa.String(), server_default="normal", nullable=False),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("length(btrim(id)) > 0", name="ck_seria_tracks_id_not_blank"),
        sa.CheckConstraint(
            "length(btrim(title)) > 0", name="ck_seria_tracks_title_not_blank"
        ),
        sa.CheckConstraint(
            "kind in ('primary_goal', 'exploration', 'review')",
            name="ck_seria_tracks_kind",
        ),
        sa.CheckConstraint(
            "status in ('active', 'paused', 'archived')",
            name="ck_seria_tracks_status",
        ),
        sa.CheckConstraint(
            "priority in ('high', 'normal', 'low')",
            name="ck_seria_tracks_priority",
        ),
        sa.ForeignKeyConstraint(
            ["space_id"], ["seria_spaces.space_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("space_id", "id"),
    )
    op.create_index(
        "ix_seria_tracks_space_status", "seria_tracks", ["space_id", "status"]
    )

    op.create_table(
        "seria_chunks",
        sa.Column("space_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("track_id", sa.String(), nullable=False),
        sa.Column("parent_id", sa.String(), nullable=True),
        sa.Column("detour_of", sa.String(), nullable=True),
        sa.Column("order_key", sa.Integer(), server_default="0", nullable=False),
        sa.Column("chunk_kind", sa.String(), nullable=False),
        sa.Column("is_composite", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("objective", sa.Text(), server_default="", nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("origin", sa.String(), nullable=False),
        sa.Column("priority", sa.String(), server_default="normal", nullable=False),
        sa.Column("pinned_by_user", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("method_hint", sa.String(), nullable=True),
        sa.Column("presentation_kind", sa.String(), nullable=False),
        sa.Column("horizon_tier", sa.String(), server_default="near", nullable=False),
        sa.Column(
            "kp_refs_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "source_refs_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "completion_spec_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "checkpoint_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "payload_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_revision", sa.Integer(), server_default="0", nullable=False),
        sa.Column("updated_revision", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("length(btrim(id)) > 0", name="ck_seria_chunks_id_not_blank"),
        sa.CheckConstraint(
            "length(btrim(title)) > 0", name="ck_seria_chunks_title_not_blank"
        ),
        sa.CheckConstraint(
            "parent_id is null or parent_id <> id",
            name="ck_seria_chunks_no_self_parent",
        ),
        sa.CheckConstraint(
            "detour_of is null or detour_of <> id",
            name="ck_seria_chunks_no_self_detour",
        ),
        sa.CheckConstraint(
            "chunk_kind in ('meta_empty', 'milestone_group', 'concept_intro', "
            "'guided_practice', 'contrastive_drill', 'reading_session', "
            "'synthesis_reflection', 'mastery_check')",
            name="ck_seria_chunks_kind",
        ),
        sa.CheckConstraint(
            "status in ('draft', 'queued', 'ready', 'active', 'paused', "
            "'detoured', 'completed', 'skipped', 'archived')",
            name="ck_seria_chunks_status",
        ),
        sa.CheckConstraint(
            "origin in ('init', 'remedial_detour', 'user_branch', "
            "'offline_replan', 'milestone', 'user_manual')",
            name="ck_seria_chunks_origin",
        ),
        sa.CheckConstraint(
            "priority in ('high', 'normal', 'low')",
            name="ck_seria_chunks_priority",
        ),
        sa.CheckConstraint(
            "presentation_kind in ('terrafly_board', 'pdf_reader', 'practice_drill', "
            "'voice_dialogue', 'conversation', 'meta_onboarding')",
            name="ck_seria_chunks_presentation",
        ),
        sa.CheckConstraint(
            "horizon_tier in ('near', 'far')",
            name="ck_seria_chunks_horizon",
        ),
        sa.ForeignKeyConstraint(
            ["space_id"], ["seria_spaces.space_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["space_id", "track_id"],
            ["seria_tracks.space_id", "seria_tracks.id"],
            ondelete="CASCADE",
            name="fk_seria_chunks_track",
        ),
        sa.ForeignKeyConstraint(
            ["space_id", "parent_id"],
            ["seria_chunks.space_id", "seria_chunks.id"],
            deferrable=True,
            initially="DEFERRED",
            name="fk_seria_chunks_parent",
        ),
        sa.ForeignKeyConstraint(
            ["space_id", "detour_of"],
            ["seria_chunks.space_id", "seria_chunks.id"],
            deferrable=True,
            initially="DEFERRED",
            name="fk_seria_chunks_detour",
        ),
        sa.PrimaryKeyConstraint("space_id", "id"),
    )
    op.create_index(
        "ix_seria_chunks_space_status", "seria_chunks", ["space_id", "status"]
    )
    op.create_index(
        "ix_seria_chunks_track_order",
        "seria_chunks",
        ["space_id", "track_id", "order_key"],
    )
    op.create_index("ix_seria_chunks_parent", "seria_chunks", ["space_id", "parent_id"])
    op.create_index("ix_seria_chunks_detour", "seria_chunks", ["space_id", "detour_of"])

    op.create_table(
        "seria_chunk_edges",
        sa.Column("space_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("before_id", sa.String(), nullable=False),
        sa.Column("after_id", sa.String(), nullable=False),
        sa.Column(
            "edge_kind", sa.String(), server_default="prerequisite", nullable=False
        ),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("before_id <> after_id", name="ck_seria_edges_no_self_loop"),
        sa.CheckConstraint(
            "edge_kind in ('prerequisite', 'recommended')",
            name="ck_seria_edges_kind",
        ),
        sa.ForeignKeyConstraint(
            ["space_id"], ["seria_spaces.space_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["space_id", "before_id"],
            ["seria_chunks.space_id", "seria_chunks.id"],
            ondelete="CASCADE",
            name="fk_seria_edges_before",
        ),
        sa.ForeignKeyConstraint(
            ["space_id", "after_id"],
            ["seria_chunks.space_id", "seria_chunks.id"],
            ondelete="CASCADE",
            name="fk_seria_edges_after",
        ),
        sa.PrimaryKeyConstraint("space_id", "before_id", "after_id"),
    )

    op.create_table(
        "seria_revisions",
        sa.Column("space_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column("autonomy_level", sa.String(), nullable=False),
        sa.Column("trigger_kind", sa.String(), nullable=False),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "evidence_refs_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "patches_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "inverse_patches_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("undone_by_revision", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("revision >= 1", name="ck_seria_revisions_positive"),
        sa.CheckConstraint(
            "actor in ('user', 'global_agent', 'offline_replan', 'system')",
            name="ck_seria_revisions_actor",
        ),
        sa.CheckConstraint(
            "autonomy_level in ('L0', 'L1', 'L2', 'L3', 'user')",
            name="ck_seria_revisions_autonomy",
        ),
        sa.CheckConstraint(
            "trigger_kind in ('init', 'manual', 'detour', 'thread_exit', "
            "'state_event', 'offline_replan', 'proposal_accept', 'undo', 'transition')",
            name="ck_seria_revisions_trigger",
        ),
        sa.ForeignKeyConstraint(
            ["space_id"], ["seria_spaces.space_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("space_id", "revision"),
    )

    op.create_table(
        "seria_proposals",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("space_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("base_revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), server_default="pending", nullable=False),
        sa.Column("actor", sa.String(), server_default="global_agent", nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "patches_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "evidence_refs_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("applied_revision", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("resolved_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status in ('pending', 'accepted', 'rejected', 'expired')",
            name="ck_seria_proposals_status",
        ),
        sa.CheckConstraint(
            "actor in ('global_agent', 'offline_replan', 'system')",
            name="ck_seria_proposals_actor",
        ),
        sa.CheckConstraint(
            "length(btrim(summary)) > 0", name="ck_seria_proposals_summary_not_blank"
        ),
        sa.CheckConstraint(
            "length(btrim(reason)) > 0", name="ck_seria_proposals_reason_not_blank"
        ),
        sa.ForeignKeyConstraint(
            ["space_id"], ["seria_spaces.space_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_seria_proposals_space_status", "seria_proposals", ["space_id", "status"]
    )


def downgrade() -> None:
    op.drop_index("ix_seria_proposals_space_status", table_name="seria_proposals")
    op.drop_table("seria_proposals")
    op.drop_table("seria_revisions")
    op.drop_table("seria_chunk_edges")
    op.drop_index("ix_seria_chunks_detour", table_name="seria_chunks")
    op.drop_index("ix_seria_chunks_parent", table_name="seria_chunks")
    op.drop_index("ix_seria_chunks_track_order", table_name="seria_chunks")
    op.drop_index("ix_seria_chunks_space_status", table_name="seria_chunks")
    op.drop_table("seria_chunks")
    op.drop_index("ix_seria_tracks_space_status", table_name="seria_tracks")
    op.drop_table("seria_tracks")
    op.drop_index("ix_seria_spaces_user_id", table_name="seria_spaces")
    op.drop_table("seria_spaces")
