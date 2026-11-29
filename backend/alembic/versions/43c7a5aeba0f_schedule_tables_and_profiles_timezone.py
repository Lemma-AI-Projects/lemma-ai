"""schedule tables and profiles timezone

Additive, forward compatible:
- schedule_tasks and schedule_overdue_records, the schedule system's two
  tables. Tasks point back to their source with opaque strings — no FK to
  any course table and no CHECK on source_kind, so a new source needs no
  migration;
- profiles.timezone, nullable with no default: existing rows read as NULL,
  which means "use the default timezone". Nothing writes it yet.

course_schedule_plans comes in its own revision.

Revision ID: 43c7a5aeba0f
Revises: 78e7688f1f0e
Create Date: 2026-11-30 04:36:57.036115

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '43c7a5aeba0f'
down_revision: Union[str, Sequence[str], None] = '78e7688f1f0e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('schedule_overdue_records',
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('last_processed_on', sa.Date(), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['profiles.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id')
    )
    op.create_table('schedule_tasks',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('source_kind', sa.String(), nullable=False),
    sa.Column('source_id', sa.String(), nullable=False),
    sa.Column('item_ref', sa.String(), nullable=False),
    sa.Column('title', sa.String(), nullable=False),
    sa.Column('weight', sa.Integer(), nullable=False),
    sa.Column('sequence', sa.Integer(), nullable=True),
    sa.Column('planned_date', sa.Date(), nullable=False),
    sa.Column('original_planned_date', sa.Date(), nullable=False),
    sa.Column('overdue_policy', sa.String(), nullable=False),
    sa.Column('progress', sa.Float(), server_default='0', nullable=False),
    sa.Column('completed_at', postgresql.TIMESTAMP(timezone=True), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("overdue_policy in ('replan_by_source')", name='ck_schedule_tasks_overdue_policy'),
    sa.CheckConstraint('(completed_at is not null) = (progress >= 1)', name='ck_schedule_tasks_completed'),
    sa.CheckConstraint('progress >= 0 and progress <= 1', name='ck_schedule_tasks_progress_range'),
    sa.CheckConstraint('weight > 0', name='ck_schedule_tasks_weight_positive'),
    sa.ForeignKeyConstraint(['user_id'], ['profiles.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('source_kind', 'source_id', 'item_ref', name='uq_schedule_tasks_source_kind_source_id_item_ref')
    )
    op.create_index('ix_schedule_tasks_user_id_planned_date', 'schedule_tasks', ['user_id', 'planned_date'], unique=False)
    op.add_column('profiles', sa.Column('timezone', sa.String(), nullable=True))


def downgrade() -> None:
    """Downgrade schema: drops the two schedule tables and profiles.timezone."""
    op.drop_column('profiles', 'timezone')
    op.drop_index('ix_schedule_tasks_user_id_planned_date', table_name='schedule_tasks')
    op.drop_table('schedule_tasks')
    op.drop_table('schedule_overdue_records')
