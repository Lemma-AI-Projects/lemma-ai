"""course builds and usage course id

Additive, forward compatible:
- course_builds: the course builder's own record per course — run status
  (idle / running / failed, fenced by run_id and a lease), the failure
  reason, and the intermediate data the course library does not keep
  (work_json: questionnaire, map draft). Which step a build is at is derived,
  never stored;
- ai_usage_logs.course_id: nullable, no FK (same policy as conversation_id:
  the ledger outlives what it points at), indexed for per-course spend.

Revision ID: 6a76a2f7eb50
Revises: fb6ff9fbb5ef
Create Date: 2026-11-30 07:08:23.080177

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '6a76a2f7eb50'
down_revision: Union[str, Sequence[str], None] = 'fb6ff9fbb5ef'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('course_builds',
    sa.Column('course_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('request_id', sa.String(), nullable=True),
    sa.Column('run_status', sa.String(), server_default='idle', nullable=False),
    sa.Column('run_id', sa.UUID(), nullable=True),
    sa.Column('lease_until', postgresql.TIMESTAMP(timezone=True), nullable=True),
    sa.Column('error_code', sa.String(), nullable=True),
    sa.Column('error_problems_json', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('work_json', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("(run_status = 'failed') = (error_code is not null)", name='ck_course_builds_error'),
    sa.CheckConstraint("run_status in ('idle', 'running', 'failed')", name='ck_course_builds_run_status'),
    sa.ForeignKeyConstraint(['course_id'], ['courses.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['profiles.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('course_id'),
    sa.UniqueConstraint('user_id', 'request_id', name='uq_course_builds_user_id_request_id')
    )
    op.add_column('ai_usage_logs', sa.Column('course_id', sa.UUID(), nullable=True))
    op.create_index(op.f('ix_ai_usage_logs_course_id'), 'ai_usage_logs', ['course_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema: drops course_builds and the ledger's course_id."""
    op.drop_index(op.f('ix_ai_usage_logs_course_id'), table_name='ai_usage_logs')
    op.drop_column('ai_usage_logs', 'course_id')
    op.drop_table('course_builds')
