"""course schedule plans

Purely additive: the course scheduler's one table, at most one plan per
course. Study weekdays are 0 = Monday ... 6 = Sunday; "until_date" if and
only if a deadline is set; start_date / end_date are filled when the course
is placed into the schedule. "Deadline later than today" is checked by the
course builder, not here.

Revision ID: fb6ff9fbb5ef
Revises: 43c7a5aeba0f
Create Date: 2026-11-30 05:04:27.520325

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'fb6ff9fbb5ef'
down_revision: Union[str, Sequence[str], None] = '43c7a5aeba0f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('course_schedule_plans',
    sa.Column('course_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('study_weekdays', postgresql.ARRAY(sa.SmallInteger()), nullable=False),
    sa.Column('period', sa.String(), nullable=False),
    sa.Column('deadline', sa.Date(), nullable=True),
    sa.Column('start_date', sa.Date(), nullable=True),
    sa.Column('end_date', sa.Date(), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("(period = 'until_date') = (deadline is not null)", name='ck_course_schedule_plans_deadline'),
    sa.CheckConstraint("period in ('unlimited', 'two_weeks', 'one_month', 'until_date')", name='ck_course_schedule_plans_period'),
    sa.CheckConstraint('cardinality(study_weekdays) between 1 and 7 and study_weekdays <@ ARRAY[0, 1, 2, 3, 4, 5, 6]::smallint[]', name='ck_course_schedule_plans_study_weekdays'),
    sa.CheckConstraint('end_date is null or start_date is not null', name='ck_course_schedule_plans_end_date'),
    sa.ForeignKeyConstraint(['course_id'], ['courses.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['profiles.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('course_id')
    )


def downgrade() -> None:
    """Downgrade schema: drops the plans table and everything in it."""
    op.drop_table('course_schedule_plans')
