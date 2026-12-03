"""Course builder endpoints (建课): list courses, poll a build, and the
course's schedule.

A course is started by a 课程生成模式 conversation (POST /api/v1/chat with
`courseBuild`), which hands over once the requirements are clear. AI steps
run in Celery and the page polls GET /courses/{courseId}/build (every ~2 s
while running). Confirming, trying again and revising all happen in the
conversation: the user answers the course's decision questionnaire there.
Not yours, not there and deleted all answer 404 course_not_found. "Today"
is the user's local date, computed here.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_db
from core.errors import BusinessError
from core.security import CurrentUser, get_current_user
from schemas.course_build import BuildOut, CourseScheduleOut, CourseSummaryOut
from services import course_builder, course_library
from services.user_service import local_today

router = APIRouter(prefix="/courses", tags=["course-builds"])


def get_launch() -> course_builder.Launch:
    """The Celery enqueue of a build's run, as a dependency so a test can run
    builds inline (used by POST /chat, whose course chat hands over, and
    whose decision questionnaire may start a run)."""
    # Lazy import: tasks import services.
    from tasks.course_build import launch

    return launch


def get_launch_close() -> course_builder.LaunchClose:
    """The Celery enqueue of a closing-only run (GET build claims one)."""
    from tasks.course_build import launch_close

    return launch_close


def _http(error: BusinessError) -> HTTPException:
    return HTTPException(status_code=error.status_code, detail=error.code)


def _out(view: course_builder.BuildView) -> BuildOut:
    return BuildOut.model_validate(view.model_dump())


@router.get("", response_model=list[CourseSummaryOut])
async def list_courses(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[CourseSummaryOut]:
    courses = await course_library.list_courses(db, user_id=current_user.id)
    return [CourseSummaryOut.model_validate(course) for course in courses]


@router.get("/{course_id}/build", response_model=BuildOut)
async def get_build(
    course_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    launch_close: course_builder.LaunchClose = Depends(get_launch_close),
) -> BuildOut:
    """建课状态. When the last run ended without its closing turn (the task
    died), this request starts the closing and answers running."""
    try:
        view = await course_builder.poll_build(
            db, user_id=current_user.id, course_id=course_id, launch_close=launch_close
        )
    except BusinessError as error:
        raise _http(error) from error
    return _out(view)


@router.get("/{course_id}/schedule", response_model=CourseScheduleOut)
async def get_schedule(
    course_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CourseScheduleOut:
    """这门课的日程: the plan, the period, and each lesson's real day in the
    schedule. Like the schedule reads it processes overdue tasks first and
    answers 409 resource_busy when that is still running elsewhere."""
    today = await local_today(db, user_id=current_user.id)
    try:
        view = await course_builder.get_schedule(
            db, user_id=current_user.id, course_id=course_id, today=today
        )
    except BusinessError as error:
        raise _http(error) from error
    return CourseScheduleOut.model_validate(view.model_dump())
