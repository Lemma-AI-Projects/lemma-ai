"""course library tables

Purely additive: the course library's six tables (courses, the syllabus tree
chapter -> unit -> lesson, knowledge points and edges). No existing table is
touched. The schedule tables and course_schedule_plans come in their own
revisions.

Every parent link inside a course is a composite FK that includes course_id,
so a unit, lesson or point position can never point into another course. The
point -> lesson position FK deliberately has no ON DELETE action (SET NULL
would also null course_id, part of the point's primary key); the library
clears positions before deleting lessons.

Revision ID: 78e7688f1f0e
Revises: 944d96bed2b5
Create Date: 2026-11-30 03:38:18.692467

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '78e7688f1f0e'
down_revision: Union[str, Sequence[str], None] = '944d96bed2b5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('courses',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('volume', sa.String(), nullable=False),
    sa.Column('original_request', sa.Text(), nullable=False),
    sa.Column('qa_pairs_json', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('name', sa.String(), nullable=True),
    sa.Column('confirmed_at', postgresql.TIMESTAMP(timezone=True), nullable=True),
    sa.Column('deleted_at', postgresql.TIMESTAMP(timezone=True), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("name <> ''", name='ck_courses_name_not_empty'),
    sa.CheckConstraint("volume in ('light', 'medium', 'deep')", name='ck_courses_volume'),
    sa.ForeignKeyConstraint(['user_id'], ['profiles.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_courses_user_id_updated_at', 'courses', ['user_id', 'updated_at'], unique=False)
    op.create_table('course_chapters',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('course_id', sa.UUID(), nullable=False),
    sa.Column('order_index', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("name <> ''", name='ck_course_chapters_name_not_empty'),
    sa.ForeignKeyConstraint(['course_id'], ['courses.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('course_id', 'id', name='uq_course_chapters_course_id_id'),
    sa.UniqueConstraint('course_id', 'order_index', name='uq_course_chapters_course_id_order_index')
    )
    op.create_table('course_units',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('course_id', sa.UUID(), nullable=False),
    sa.Column('chapter_id', sa.UUID(), nullable=False),
    sa.Column('order_index', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("name <> ''", name='ck_course_units_name_not_empty'),
    sa.ForeignKeyConstraint(['course_id', 'chapter_id'], ['course_chapters.course_id', 'course_chapters.id'], name='fk_course_units_course_id_chapter_id', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('chapter_id', 'order_index', name='uq_course_units_chapter_id_order_index'),
    sa.UniqueConstraint('course_id', 'id', name='uq_course_units_course_id_id')
    )
    op.create_table('course_lessons',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('course_id', sa.UUID(), nullable=False),
    sa.Column('unit_id', sa.UUID(), nullable=False),
    sa.Column('order_index', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(), nullable=False),
    sa.Column('goal', sa.String(), nullable=False),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("goal <> ''", name='ck_course_lessons_goal_not_empty'),
    sa.CheckConstraint("title <> ''", name='ck_course_lessons_title_not_empty'),
    sa.ForeignKeyConstraint(['course_id', 'unit_id'], ['course_units.course_id', 'course_units.id'], name='fk_course_lessons_course_id_unit_id', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('course_id', 'id', name='uq_course_lessons_course_id_id'),
    sa.UniqueConstraint('unit_id', 'order_index', name='uq_course_lessons_unit_id_order_index')
    )
    op.create_table('course_knowledge_points',
    sa.Column('course_id', sa.UUID(), nullable=False),
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('map_index', sa.Integer(), nullable=False),
    sa.Column('lesson_id', sa.UUID(), nullable=True),
    sa.Column('order_index', sa.Integer(), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("name <> ''", name='ck_course_knowledge_points_name_not_empty'),
    sa.CheckConstraint('(lesson_id is null) = (order_index is null)', name='ck_course_knowledge_points_position'),
    sa.ForeignKeyConstraint(['course_id', 'lesson_id'], ['course_lessons.course_id', 'course_lessons.id'], name='fk_course_knowledge_points_course_id_lesson_id'),
    sa.ForeignKeyConstraint(['course_id'], ['courses.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('course_id', 'id'),
    sa.UniqueConstraint('course_id', 'map_index', name='uq_course_knowledge_points_course_id_map_index'),
    sa.UniqueConstraint('course_id', 'name', name='uq_course_knowledge_points_course_id_name'),
    sa.UniqueConstraint('lesson_id', 'order_index', name='uq_course_knowledge_points_lesson_id_order_index')
    )
    op.create_table('course_knowledge_edges',
    sa.Column('course_id', sa.UUID(), nullable=False),
    sa.Column('before_id', sa.String(), nullable=False),
    sa.Column('after_id', sa.String(), nullable=False),
    sa.CheckConstraint('before_id <> after_id', name='ck_course_knowledge_edges_no_self_loop'),
    sa.ForeignKeyConstraint(['course_id', 'after_id'], ['course_knowledge_points.course_id', 'course_knowledge_points.id'], name='fk_course_knowledge_edges_course_id_after_id', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['course_id', 'before_id'], ['course_knowledge_points.course_id', 'course_knowledge_points.id'], name='fk_course_knowledge_edges_course_id_before_id', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('course_id', 'before_id', 'after_id')
    )


def downgrade() -> None:
    """Downgrade schema: drops the six tables and everything in them."""
    op.drop_table('course_knowledge_edges')
    op.drop_table('course_knowledge_points')
    op.drop_table('course_lessons')
    op.drop_table('course_units')
    op.drop_table('course_chapters')
    op.drop_index('ix_courses_user_id_updated_at', table_name='courses')
    op.drop_table('courses')
