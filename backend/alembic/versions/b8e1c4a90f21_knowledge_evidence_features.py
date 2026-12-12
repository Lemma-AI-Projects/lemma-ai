"""knowledge_evidence_features: the time/attempt/transfer facts of one record

P1's evidence dimensions (`learner-state-design.html` §05). One row per piece of
evidence, keyed by `evidence_id`, holding only the facts that cannot be derived
from the append-only stream:

  - attempt_no  which try at the item this was; the **only** field the derivation
                reads, and only to stop one attempt being counted twice.
  - transfer    an isomorphic new situation rather than a repeat of the same
                problem. Carried, never used in the three-value decision yet.
  - elapsed_ms  how long the attempt took.
  - hint_level  how deep the hint went (0 = none).

Deliberately absent: delay_hours. Delay is `created_at` minus the item's previous
`created_at` — a function of the stream, not a fact about the row. Storing it
would create a second source of truth that drifts the moment a row is backfilled.

The absence of a row means "no features were recorded", which is *not* the same as
"not a transfer": a nullable column cannot express that difference, which is why
this is a side table rather than five more columns on `knowledge_evidence`.

**This revision also merges the two heads.** `alembic/versions` had diverged —
`a3b4c5d6e7f8` (coordinator_decisions) and `b2c3d4e5f6a7` (course_project) are both
leaves, so `alembic upgrade head` fails with "multiple heads" on this branch. The
merge is declared here rather than in a separate revision because this table is the
only reason to touch the chain right now, and a merge with no schema change of its
own would be a third head-shaped problem for whoever runs the next migration.

Revision ID: b8e1c4a90f21
Revises: a3b4c5d6e7f8, b2c3d4e5f6a7
"""

from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b8e1c4a90f21"
down_revision: Union[str, Sequence[str], None] = ("a3b4c5d6e7f8", "b2c3d4e5f6a7")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "knowledge_evidence_features",
        sa.Column("evidence_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=True),
        sa.Column("transfer", sa.Boolean(), nullable=True),
        sa.Column("elapsed_ms", sa.Integer(), nullable=True),
        sa.Column("hint_level", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "attempt_no is null or attempt_no >= 1",
            name="ck_knowledge_evidence_features_attempt_no",
        ),
        sa.CheckConstraint(
            "elapsed_ms is null or elapsed_ms >= 0",
            name="ck_knowledge_evidence_features_elapsed_ms",
        ),
        sa.CheckConstraint(
            "hint_level is null or hint_level >= 0",
            name="ck_knowledge_evidence_features_hint_level",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id"],
            ["knowledge_evidence.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("evidence_id"),
    )


def downgrade() -> None:
    op.drop_table("knowledge_evidence_features")
