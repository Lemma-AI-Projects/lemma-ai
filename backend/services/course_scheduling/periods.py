"""Dates from a schedule plan. Pure."""

from collections.abc import Iterator, Sequence
from datetime import date, timedelta

from services.course_scheduling.types import SchedulePeriod


def end_date_for(
    period: SchedulePeriod,
    *,
    start: date,
    deadline: date | None,
    two_weeks_days: int,
    one_month_days: int,
) -> date | None:
    """结束日: two_weeks -> start + (two_weeks_days − 1); one_month -> start +
    (one_month_days − 1); until_date -> deadline; unlimited -> None."""
    if period == "two_weeks":
        return start + timedelta(days=two_weeks_days - 1)
    if period == "one_month":
        return start + timedelta(days=one_month_days - 1)
    if period == "until_date":
        return deadline
    return None


def study_days_from(start: date, study_weekdays: Sequence[int]) -> Iterator[date]:
    """Every study day from start on, in order, without end."""
    weekdays = set(study_weekdays)
    if not weekdays:
        raise ValueError("at least one study weekday is required")
    day = start
    while True:
        if day.weekday() in weekdays:
            yield day
        day += timedelta(days=1)


def study_days(start: date, end: date, study_weekdays: Sequence[int]) -> list[date]:
    """Every date from start to end inclusive whose weekday (Monday = 0) is a
    study weekday, in order."""
    weekdays = set(study_weekdays)
    return [
        start + timedelta(days=offset)
        for offset in range((end - start).days + 1)
        if (start + timedelta(days=offset)).weekday() in weekdays
    ]
