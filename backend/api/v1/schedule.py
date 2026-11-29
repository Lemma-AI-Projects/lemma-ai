"""Schedule reads: today's list, tasks and load for the calendar.

"Today" is computed on the server in the user's timezone; the client never
sends it. Every read first processes overdue tasks; when that is still
running elsewhere after the wait limit the answer is 409 resource_busy.
"""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_db
from core.errors import BusinessError
from core.security import CurrentUser, get_current_user
from schemas.schedule import LoadOut, TaskOut
from services import schedule
from services.user_service import local_today

router = APIRouter(prefix="/schedule", tags=["schedule"])

_MAX_RANGE = timedelta(days=366)


def _checked_range(start: date, end: date) -> None:
    if end < start or end - start > _MAX_RANGE:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_date_range")


def _http(error: BusinessError) -> HTTPException:
    return HTTPException(status_code=error.status_code, detail=error.code)


@router.get("/today", response_model=list[TaskOut])
async def get_today(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[TaskOut]:
    today = await local_today(db, user_id=current_user.id)
    try:
        tasks = await schedule.today_list(db, user_id=current_user.id, today=today)
    except BusinessError as error:
        raise _http(error) from error
    return [TaskOut.model_validate(task) for task in tasks]


@router.get("/tasks", response_model=list[TaskOut])
async def get_tasks(
    start: date = Query(),
    end: date = Query(),
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[TaskOut]:
    _checked_range(start, end)
    today = await local_today(db, user_id=current_user.id)
    try:
        tasks = await schedule.list_tasks(db, user_id=current_user.id, start=start, end=end, today=today)
    except BusinessError as error:
        raise _http(error) from error
    return [TaskOut.model_validate(task) for task in tasks]


@router.get("/load", response_model=LoadOut)
async def get_load(
    start: date = Query(),
    end: date = Query(),
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> LoadOut:
    _checked_range(start, end)
    today = await local_today(db, user_id=current_user.id)
    try:
        days = await schedule.load_by_day(db, user_id=current_user.id, start=start, end=end, today=today)
    except BusinessError as error:
        raise _http(error) from error
    return LoadOut.model_validate({"comfort_load": schedule.comfort_load(), "days": days})
