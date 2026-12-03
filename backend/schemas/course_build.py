"""API contract for the course builder (rules 第十章). Wire format is camelCase.

A course is no longer started here: a 课程生成模式 conversation starts with
POST /api/v1/chat carrying `courseBuild` (CourseBuildIn), and the course is
created when the conversation hands over (services/course_conversation_service.py).
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel


class _Wire(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


# ---------- requests ----------


class ScheduleIn(_Wire):
    """courseSchedule.ts CourseSchedule. weekdays empty = 不排期; period
    'none' = 不限; endDate 'yyyy-MM-dd' for 'date', '' when not picked."""

    weekdays: list[Annotated[int, Field(ge=0, le=6)]] = Field(max_length=7)
    period: Literal["none", "2w", "1m", "date"]
    end_date: str = ""

    @field_validator("weekdays")
    @classmethod
    def _distinct(cls, weekdays: list[int]) -> list[int]:
        if len(set(weekdays)) != len(weekdays):
            raise ValueError("weekdays must not repeat a day")
        return weekdays

    @field_validator("end_date")
    @classmethod
    def _date_or_empty(cls, value: str) -> str:
        if value:
            date.fromisoformat(value)
        return value


class CourseBuildIn(_Wire):
    """POST /api/v1/chat `courseBuild`: the course settings picked on the home
    page; the conversation they start is in 课程生成模式. The first message
    is the 原话 (at most 2000 characters)."""

    volume: Literal["light", "medium", "deep"] = "medium"
    schedule: ScheduleIn | None = None


# ---------- responses ----------


class BuildErrorOut(_Wire):
    code: str
    problems: list[str]


class BuildOut(_Wire):
    """建课状态. Poll every ~2 s while status is running. review + running:
    the content is there, the closing turn in the conversation is still
    being written."""

    course_id: uuid.UUID
    # The 课程生成模式 conversation the course was handed over from (null
    # for courses built before conversations, or once it is deleted).
    conversation_id: uuid.UUID | None
    step: Literal["draw_map", "arrange_syllabus", "revise", "review", "done"]
    status: Literal["running", "waiting_user", "failed", "done"]
    error: BuildErrorOut | None
    updated_at: datetime


class SchedulePlanOut(_Wire):
    """The plan in the same shape as courseBuild's schedule."""

    weekdays: list[int]
    period: Literal["none", "2w", "1m", "date"]
    end_date: str  # 截止日 (yyyy-MM-dd) for 'date', otherwise ''


class LessonDateOut(_Wire):
    """One lesson's day in the schedule."""

    lesson_id: uuid.UUID
    number: int  # 第几课
    planned_date: date
    status: Literal["done", "overdue", "todo"]


class CourseScheduleOut(_Wire):
    """这门课的日程. Before the course is placed (it is placed when confirmed)
    the plan is there and lessons are empty; without a plan (不排期)
    everything is null / empty."""

    plan: SchedulePlanOut | None
    period_start: date | None  # 开始日: the day it was placed
    period_end: date | None  # 结束日 of the period (2 周 / 1 个月 from the start, or the 截止日); null for 不限
    lessons: list[LessonDateOut]  # every lesson, finished ones included, in lesson order


class CourseCountsOut(_Wire):
    chapters: int
    units: int
    lessons: int
    points: int
    edges: int


class CourseSummaryOut(_Wire):
    """查用户的课程: newest first, deleted ones left out."""

    id: uuid.UUID
    name: str | None
    volume: Literal["light", "medium", "deep"]
    original_request: str
    status: Literal["building", "confirmed"]
    confirmed_at: datetime | None
    counts: CourseCountsOut
