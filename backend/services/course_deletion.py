"""Deleting a course: a use case above both foundations, so the course
library never has to know the scheduler exists."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from core.transaction import transaction
from services import course_library, course_scheduling


async def delete_course(db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID) -> None:
    """One transaction scope: course_library.delete_course (locks the course
    row, sets deleted_at), then course_scheduling.withdraw_course_tasks (takes
    the schedule lock, withdraws the unfinished tasks). Either both happen or
    neither, so no task of a deleted course is left behind.

    Lock order matches the global rule: course row first, schedule second.
    """
    async with transaction(db):
        await course_library.delete_course(db, user_id=user_id, course_id=course_id)
        await course_scheduling.withdraw_course_tasks(db, user_id=user_id, course_id=course_id)
