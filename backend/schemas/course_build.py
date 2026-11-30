"""API contract for the course builder (rules 第十章). Wire format is camelCase."""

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


class StartCourseIn(_Wire):
    text: str = Field(min_length=1, max_length=2000)  # 原话, stored as received
    volume: Literal["light", "medium", "deep"] = "medium"
    schedule: ScheduleIn | None = None
    # Same requestId -> same course (a double click creates one course).
    request_id: str | None = Field(default=None, max_length=100)


class AnswerIn(_Wire):
    question_id: str = Field(max_length=20)
    answer: str = Field(max_length=500)  # an option's text, or the user's own words


class AnswersIn(_Wire):
    answers: list[AnswerIn] = Field(max_length=20)
    submit: bool = False


# ---------- responses ----------


class BuildErrorOut(_Wire):
    code: str
    problems: list[str]


class QuestionOut(_Wire):
    id: str
    question: str
    options: list[str]  # never includes 自己写 (the page adds it)
    answer: str | None


class QuestionnaireOut(_Wire):
    round: int
    questions: list[QuestionOut]


class BuildOut(_Wire):
    """建课状态. Poll every ~2 s while status is running."""

    course_id: uuid.UUID
    step: Literal[
        "intake",
        "answer_round1",
        "followup",
        "answer_round2",
        "draw_map",
        "cross_check_map",
        "arrange_syllabus",
        "review",
        "done",
    ]
    status: Literal["running", "waiting_user", "failed", "done"]
    error: BuildErrorOut | None
    original_request: str  # 原话
    name: str | None  # 课程名; null until the syllabus is written
    questionnaire: QuestionnaireOut | None  # only on the two answering steps
    submitted_rounds: list[QuestionnaireOut]  # rounds already submitted, in order; a round with no question is left out
    updated_at: datetime


class SchedulePlanOut(_Wire):
    """The plan in the same shape as POST /courses' schedule."""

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
