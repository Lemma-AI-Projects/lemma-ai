import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base


class CourseBuild(Base):
    """建课流程's own record for one course: only what the course library can't
    show. Only services/course_builder reads or writes this table.

    Which step the build is at is never stored — it is derived from the course
    library and work_json. What is stored: whether an AI run is going on
    (run_status / run_id / lease_until), why the last one failed, and the
    intermediate data the library doesn't keep (questionnaire, map draft).

    run_id fences runs: a task writes only while its run_id is still the
    row's, so a stale or re-delivered task can never overwrite a newer run.

    conversation_id is the 课程生成模式 conversation the course was handed
    over from: one course per conversation. SET NULL when the conversation
    is deleted — the course stays.
    """

    __tablename__ = "course_builds"
    __table_args__ = (
        CheckConstraint(
            "run_status in ('idle', 'running', 'failed')", name="ck_course_builds_run_status"
        ),
        CheckConstraint(
            "(run_status = 'failed') = (error_code is not null)", name="ck_course_builds_error"
        ),
        # Retired with POST /courses: no longer written, dropped in a later
        # revision (rules 第七章: stop using, then drop).
        UniqueConstraint("user_id", "request_id", name="uq_course_builds_user_id_request_id"),
        UniqueConstraint("conversation_id", name="uq_course_builds_conversation_id"),
    )

    course_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("courses.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    request_id: Mapped[str | None] = mapped_column(String, nullable=True)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ai_conversations.id", ondelete="SET NULL"),
        nullable=True,
    )
    run_status: Mapped[str] = mapped_column(String, nullable=False, server_default="idle")
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String, nullable=True)
    # The last check's findings, verbatim, when the failure was a refusal.
    error_problems_json: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    # {"questionnaire": {...}, "map_draft": {...}}; each key is cleared once its
    # content has been handed to the course library.
    work_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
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
