"""course_builds: revisions and the closed run

Revision ID: e1c4b9a7d2f3
Revises: c0cb9c7c32b8
Create Date: 2026-12-03 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'e1c4b9a7d2f3'
down_revision: Union[str, Sequence[str], None] = 'c0cb9c7c32b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('course_builds', sa.Column('revisions_json', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('course_builds', sa.Column('closed_run_id', sa.UUID(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('course_builds', 'closed_run_id')
    op.drop_column('course_builds', 'revisions_json')
