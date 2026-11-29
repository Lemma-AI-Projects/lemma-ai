"""The "course" source the scheduler registers with the schedule rules layer:
核对进度 and 重排. The rules layer calls these with its own session, inside
its transaction scope, schedule lock and a savepoint per source."""

import uuid
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from services import schedule
from services.course_scheduling.plans import read_plan_fresh
from services.course_scheduling.scheduler import course_source, existing_load, lesson_dates
from services.course_scheduling.types import COURSE_SOURCE_KIND


class CourseSource:
    """SourceHandler for source kind "course" (source id = course id)."""

    async def reconcile_progress(
        self, db: AsyncSession, *, user_id: uuid.UUID, source_id: str
    ) -> list[schedule.ItemProgress]:
        """核对进度: each lesson's completed points ÷ its points, from the
        classroom. The classroom isn't designed yet, so there is nothing to
        report: the stored progress stands."""
        return []

    async def replan(
        self, db: AsyncSession, *, user_id: uuid.UUID, source_id: str, today: date
    ) -> None:
        """重排: the course's unfinished tasks in order, each weighing
        weight × (1 − progress); load from today on excluding this course;
        plan_dates from today to the plan's end date (an end date already
        passed counts as none); apply with one move_tasks batch."""
        course_id = uuid.UUID(source_id)
        plan = await read_plan_fresh(db, user_id=user_id, course_id=course_id)
        if plan is None:
            return
        source = course_source(course_id)
        unfinished = [
            task
            for task in await schedule.list_source_tasks(db, user_id=user_id, source=source)
            if task.completed_at is None
        ]
        if not unfinished:
            return
        load = await existing_load(db, user_id=user_id, start=today, today=today, exclude=source)
        dates = lesson_dates(
            plan,
            [task.weight * (1 - task.progress) for task in unfinished],
            start=today,
            end=plan.end_date,
            load=load,
        )
        await schedule.move_tasks(
            db,
            user_id=user_id,
            source=source,
            moves=[
                schedule.TaskMove(item_ref=task.item_ref, planned_date=day)
                for task, day in zip(unfinished, dates, strict=True)
                if day != task.planned_date
            ],
        )


_COURSE_SOURCE = CourseSource()


def register_as_schedule_source() -> None:
    """Register CourseSource under COURSE_SOURCE_KIND with the rules layer.
    Called by services/schedule_sources.py; calling it again is harmless."""
    schedule.register_source(COURSE_SOURCE_KIND, _COURSE_SOURCE)
