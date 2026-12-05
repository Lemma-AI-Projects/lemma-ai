"""预览排期 without a database: what it reads, in which order, and that its
dates are what the placing computation gives for the same inputs. (That a
confirmation on the same day places exactly the previewed days is checked
against the real database in scripts/smoke_course_builder.py.)"""

import uuid
from datetime import date, timedelta
from typing import Any

import pytest

from services.course_scheduling import scheduler
from services.course_scheduling.types import SchedulePlan

USER, COURSE = uuid.uuid4(), uuid.uuid4()
TODAY = date(2026, 12, 7)  # a Monday
LESSONS = [scheduler._Lesson(id=uuid.uuid4(), number=n, title=f"第 {n} 课", weight=w) for n, w in enumerate([1, 3, 2, 2, 1], start=1)]


def plan(**more: Any) -> SchedulePlan:
    fields: dict[str, Any] = {
        "course_id": COURSE,
        "user_id": USER,
        "study_weekdays": [0, 1, 2, 3, 4],
        "period": "two_weeks",
        "deadline": None,
        "start_date": None,
        "end_date": None,
    }
    return SchedulePlan(**{**fields, **more})


def reads(monkeypatch: pytest.MonkeyPatch, *, stored: SchedulePlan | None, lessons: list[Any], load: dict[date, float]) -> list[Any]:
    """Stand-ins for the three reads; the list notes each call in order."""
    calls: list[Any] = []

    async def get_plan(_db: Any, **kwargs: Any) -> SchedulePlan | None:
        calls.append(("plan", kwargs))
        return stored

    async def lessons_of(_db: Any, **kwargs: Any) -> tuple[str, list[Any]]:
        calls.append(("lessons", kwargs))
        return "课程", lessons

    async def existing_load(_db: Any, **kwargs: Any) -> dict[date, float]:
        calls.append(("load", kwargs))
        return load

    monkeypatch.setattr(scheduler, "get_plan", get_plan)
    monkeypatch.setattr(scheduler, "_lessons", lessons_of)
    monkeypatch.setattr(scheduler, "existing_load", existing_load)
    return calls


async def preview(today: date = TODAY) -> Any:
    return await scheduler.preview_placement(None, user_id=USER, course_id=COURSE, today=today)  # type: ignore[arg-type]


async def test_the_preview_is_the_placing_computation_on_the_same_inputs(monkeypatch: pytest.MonkeyPatch) -> None:
    load = {TODAY: 3.0, TODAY + timedelta(days=2): 1.0}
    calls = reads(monkeypatch, stored=plan(), lessons=LESSONS, load=load)
    result = await preview()

    end = scheduler.end_date(plan(), TODAY)
    expected = scheduler.lesson_dates(plan(), [lesson.weight for lesson in LESSONS], start=TODAY, end=end, load=load)
    assert result is not None and (result.start_date, result.end_date) == (TODAY, end)
    assert [(x.lesson_id, x.number, x.planned_date, x.status) for x in result.lessons] == [
        (lesson.id, lesson.number, day, "todo") for lesson, day in zip(LESSONS, expected, strict=True)
    ]
    # The same reads as placing, in its order: the syllabus, then the load
    # from today on without this course's own tasks.
    assert [name for name, _ in calls] == ["plan", "lessons", "load"]
    assert calls[2][1] == {"user_id": USER, "start": TODAY, "today": TODAY, "exclude": scheduler.course_source(COURSE)}


async def test_the_load_already_there_moves_the_previewed_days(monkeypatch: pytest.MonkeyPatch) -> None:
    reads(monkeypatch, stored=plan(), lessons=LESSONS, load={})
    empty = await preview()
    reads(monkeypatch, stored=plan(), lessons=LESSONS, load={TODAY + timedelta(days=d): 6.0 for d in range(3)})
    busy = await preview()
    assert [x.planned_date for x in empty.lessons] != [x.planned_date for x in busy.lessons]


async def test_an_unlimited_period_has_no_end(monkeypatch: pytest.MonkeyPatch) -> None:
    reads(monkeypatch, stored=plan(period="unlimited"), lessons=LESSONS, load={})
    result = await preview()
    assert result is not None and result.end_date is None and len(result.lessons) == len(LESSONS)


async def test_nothing_to_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    # 不排期: no plan. Nothing else is read.
    calls = reads(monkeypatch, stored=None, lessons=LESSONS, load={})
    assert await preview() is None and [name for name, _ in calls] == ["plan"]
    # Already placed: the real days are placed_lessons'.
    calls = reads(monkeypatch, stored=plan(start_date=TODAY, end_date=TODAY + timedelta(days=13)), lessons=LESSONS, load={})
    assert await preview() is None and [name for name, _ in calls] == ["plan"]
    # No syllabus yet: the schedule is not read.
    calls = reads(monkeypatch, stored=plan(), lessons=[], load={})
    assert await preview() is None and [name for name, _ in calls] == ["plan", "lessons"]
