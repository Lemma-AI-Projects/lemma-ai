"""Course builder endpoints (建课): start a course, poll its build, answer
the questionnaire, retry, confirm (which places it into the schedule), and
the course's schedule.

AI steps run in Celery: starting, submitting a round and retrying answer 202
and the page polls GET /courses/{courseId}/build (every ~2 s while running).
Not yours, not there and deleted all answer 404 course_not_found. "Today"
is the user's local date, computed here.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_db
from core.errors import BusinessError
from core.security import CurrentUser, get_current_user
from schemas.course_build import (
    AnswersIn,
    BuildOut,
    CourseScheduleOut,
    CourseSummaryOut,
    StartCourseIn,
)
from services import course_builder, course_library
from services.user_service import local_today

router = APIRouter(prefix="/courses", tags=["course-builds"])


def get_launch() -> course_builder.Launch:
    """The Celery enqueue, as a dependency so a test can run builds inline."""
    # Lazy import: tasks import services.
    from tasks.course_build import launch

    return launch


def _http(error: BusinessError) -> HTTPException:
    return HTTPException(status_code=error.status_code, detail=error.code)


def _out(view: course_builder.BuildView) -> BuildOut:
    return BuildOut.model_validate(view.model_dump())


@router.post("", response_model=BuildOut, status_code=status.HTTP_202_ACCEPTED)
async def start_course(
    payload: StartCourseIn,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    launch: course_builder.Launch = Depends(get_launch),
) -> BuildOut:
    request = course_builder.StartCourse(
        text=payload.text,
        volume=payload.volume,
        schedule=(
            course_builder.ScheduleChoice.model_validate(payload.schedule.model_dump())
            if payload.schedule is not None
            else None
        ),
        request_id=payload.request_id,
    )
    today = await local_today(db, user_id=current_user.id)
    try:
        view = await course_builder.start_course(
            db, user_id=current_user.id, request=request, today=today, launch=launch
        )
    except BusinessError as error:
        raise _http(error) from error
    return _out(view)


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
) -> BuildOut:
    try:
        view = await course_builder.get_build(db, user_id=current_user.id, course_id=course_id)
    except BusinessError as error:
        raise _http(error) from error
    return _out(view)


@router.put("/{course_id}/build/questionnaire/rounds/{round_number}/answers", response_model=BuildOut)
async def save_answers(
    course_id: uuid.UUID,
    payload: AnswersIn,
    response: Response,
    round_number: int = Path(ge=1, le=2),
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    launch: course_builder.Launch = Depends(get_launch),
) -> BuildOut:
    """Save (200) or submit (202: the next AI step has started) one round."""
    try:
        view = await course_builder.save_answers(
            db,
            user_id=current_user.id,
            course_id=course_id,
            round_number=round_number,
            answers=[
                course_builder.AnswerInput(question_id=a.question_id, answer=a.answer)
                for a in payload.answers
            ],
            submit=payload.submit,
            launch=launch,
        )
    except BusinessError as error:
        raise _http(error) from error
    response.status_code = status.HTTP_202_ACCEPTED if payload.submit else status.HTTP_200_OK
    return _out(view)


@router.post("/{course_id}/build/retry", response_model=BuildOut, status_code=status.HTTP_202_ACCEPTED)
async def retry(
    course_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    launch: course_builder.Launch = Depends(get_launch),
) -> BuildOut:
    """Only a failed build starts again; otherwise the current state comes back."""
    try:
        view = await course_builder.retry(db, user_id=current_user.id, course_id=course_id, launch=launch)
    except BusinessError as error:
        raise _http(error) from error
    return _out(view)


@router.post("/{course_id}/build/confirm", response_model=BuildOut)
async def confirm(
    course_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> BuildOut:
    """Confirm and place into the schedule, as one whole: 200 with the build
    (done), or the error with nothing changed — the course stays at review
    and the page offers confirm again (409 resource_busy when the schedule
    stayed locked past the wait limit). Confirming a done course again
    changes nothing."""
    today = await local_today(db, user_id=current_user.id)
    try:
        view = await course_builder.confirm(db, user_id=current_user.id, course_id=course_id, today=today)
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
