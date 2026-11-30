"""course chat conversation link

Additive, forward compatible:
- ai_conversations.course_settings_json: nullable JSONB, the course settings
  (volume, schedule) a 课程生成模式 conversation started with; NULL for an
  ordinary chat;
- course_builds.conversation_id: nullable, FK to ai_conversations with SET
  NULL (the course outlives its conversation), unique (one course per
  conversation). course_builds.request_id is no longer written (POST
  /courses is gone); it is dropped in a later revision (rules 第七章).

Data step: builds parked at the retired questionnaire steps (no qa pairs,
not confirmed, not deleted) can never go on — the questionnaire now happens
in a conversation, and the new step table would show them as a map draw to
retry, with no requirements to draw from. Their courses are soft-deleted
(deleted_at = now(), every row kept). On the dev database when this was
written: one course, 6c1f4fcd-d7b0-43af-b096-8acfaea2ed53 (2026-11-30 browser
test, stuck in intake), with no schedule plan or tasks.

downgrade() drops the two columns; the soft-deleted courses stay deleted
(restore by hand if needed: their content is intact).

Revision ID: 3c7c74efa94d
Revises: 6a76a2f7eb50
Create Date: 2026-12-01 01:25:19.139631

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '3c7c74efa94d'
down_revision: Union[str, Sequence[str], None] = '6a76a2f7eb50'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Postgres' own name for the FK (what create_foreign_key(None, ...) yields).
_FK = 'course_builds_conversation_id_fkey'

_RETIRE_QUESTIONNAIRE_STEP_SQL = """
UPDATE courses SET deleted_at = now()
WHERE deleted_at IS NULL
  AND confirmed_at IS NULL
  AND qa_pairs_json IS NULL
  AND id IN (SELECT course_id FROM course_builds)
"""


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('ai_conversations', sa.Column('course_settings_json', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('course_builds', sa.Column('conversation_id', sa.UUID(), nullable=True))
    op.create_unique_constraint('uq_course_builds_conversation_id', 'course_builds', ['conversation_id'])
    op.create_foreign_key(_FK, 'course_builds', 'ai_conversations', ['conversation_id'], ['id'], ondelete='SET NULL')
    op.execute(_RETIRE_QUESTIONNAIRE_STEP_SQL)


def downgrade() -> None:
    """Downgrade schema: drops the two columns (see module docstring)."""
    op.drop_constraint(_FK, 'course_builds', type_='foreignkey')
    op.drop_constraint('uq_course_builds_conversation_id', 'course_builds', type_='unique')
    op.drop_column('course_builds', 'conversation_id')
    op.drop_column('ai_conversations', 'course_settings_json')
