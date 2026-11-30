"""Course settings (课程设置): checked, turned into the scheduler's plan (and
back into the page's shape), and written as the two lines of text the AI
reads. Pure.

The point ranges come in from the caller (product_params' COURSE_BUILDER
section), so tests can pass others.
"""

from collections.abc import Mapping
from datetime import date

from services.course_builder.types import ScheduleChoice, Volume
from services.course_scheduling import PlanInput, SchedulePlan

VOLUME_NAMES: dict[str, str] = {"light": "轻度", "medium": "中度", "deep": "深度"}
WEEKDAY_NAMES = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
_PERIODS = {"none": "unlimited", "2w": "two_weeks", "1m": "one_month", "date": "until_date"}
_CHOICES = {period: choice for choice, period in _PERIODS.items()}
_PERIOD_NAMES = {"two_weeks": "2 周", "one_month": "1 个月"}


def deadline_not_after_today(choice: ScheduleChoice | None, *, today: date) -> bool:
    """到某天 with a picked date that is not later than today."""
    return (
        choice is not None
        and bool(choice.weekdays)
        and choice.period == "date"
        and bool(choice.end_date)
        and date.fromisoformat(choice.end_date) <= today
    )


def plan_from_choice(choice: ScheduleChoice | None) -> PlanInput | None:
    """The plan to store, or None for 不排期 (no choice, or no weekday).
    到某天 without a date is stored as 不限, like the page shows it."""
    if choice is None or not choice.weekdays:
        return None
    if choice.period == "date" and not choice.end_date:
        return PlanInput(study_weekdays=choice.weekdays, period="unlimited")
    return PlanInput(
        study_weekdays=choice.weekdays,
        period=_PERIODS[choice.period],  # type: ignore[arg-type]
        deadline=date.fromisoformat(choice.end_date) if choice.period == "date" else None,
    )


def choice_from_plan(plan: PlanInput | SchedulePlan | None) -> ScheduleChoice | None:
    """A stored plan in the page's shape (None = 不排期). plan_from_choice of
    the result is the plan again; a page's 到某天 without a date comes back
    as 不限, which is how it was stored."""
    if plan is None:
        return None
    return ScheduleChoice(
        weekdays=list(plan.study_weekdays),
        period=_CHOICES[plan.period],  # type: ignore[arg-type]
        end_date=plan.deadline.isoformat() if plan.deadline is not None else "",
    )


def volume_line(volume: Volume, point_ranges: Mapping[str, tuple[int, int]]) -> str:
    low, high = point_ranges[volume]
    return f"课程体量：{VOLUME_NAMES[volume]}（知识点 {low} 到 {high} 个）"


def plan_line(plan: PlanInput | None) -> str:
    if plan is None:
        return "不排期"
    days = "、".join(WEEKDAY_NAMES[day] for day in sorted(plan.study_weekdays))
    if plan.period == "unlimited":
        span = "不限多久"
    elif plan.period == "until_date":
        span = f"到 {plan.deadline.isoformat() if plan.deadline else ''} 为止"
    else:
        span = f"一共 {_PERIOD_NAMES[plan.period]}"
    return f"每{days}学；{span}"


def settings_lines(
    volume: Volume, plan: PlanInput | None, point_ranges: Mapping[str, tuple[int, int]]
) -> str:
    """The two lines for the questionnaire AI; the map and syllabus AI read
    only volume_line."""
    return f"{volume_line(volume, point_ranges)}\n排期：{plan_line(plan)}"
