"""What goes into and comes out of the course builder, and the structures
the AI hands back.

Knowledge points are referred to by NAME everywhere in here (that is what
the AI reads and writes, and what the checks work on); the course library
turns names into ids when it stores them.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator

from services.course_scheduling import LessonDate

Volume = Literal["light", "medium", "deep"]  # 轻度 / 中度 / 深度

# ---------- course settings, as the page sends them ----------

PeriodChoice = Literal["none", "2w", "1m", "date"]  # 不限 / 2 周 / 1 个月 / 到某天


class ScheduleChoice(BaseModel):
    """courseSchedule.ts CourseSchedule. `weekdays` empty = 不排期;
    period 'none' = 不限 (not 不排期); end_date is '' until picked."""

    weekdays: list[Annotated[int, Field(ge=0, le=6)]] = Field(max_length=7)
    period: PeriodChoice
    end_date: str = ""

    @field_validator("weekdays")
    @classmethod
    def _distinct(cls, weekdays: list[int]) -> list[int]:
        if len(set(weekdays)) != len(weekdays):
            raise ValueError("weekdays must not repeat a day")
        return sorted(weekdays)

    @field_validator("end_date")
    @classmethod
    def _date_or_empty(cls, value: str) -> str:
        if value:
            date.fromisoformat(value)
        return value


class CourseSettings(BaseModel):
    """课程设置 as the home page sent them with the first message of a
    课程生成模式 conversation (ai_conversations.course_settings_json)."""

    volume: Volume = "medium"
    schedule: ScheduleChoice | None = None


# ---------- what the AI hands back (text stripped) ----------

# Map and syllabus names may come back empty: the course library's check
# reports that as a problem sentence, which tells the model more than a
# schema error does.
Name = Annotated[str, StringConstraints(strip_whitespace=True)]
Slot = Literal["主题", "范围", "目的", "深度", "起点", "讲解风格"]


# ---------- what the course chat hands over ----------


@dataclass(frozen=True)
class Question:
    """A question of a questionnaire the user submitted in the course
    conversation, with what was recorded."""

    ref: str  # 题号: "<n-th submitted questionnaire>.<n-th question>", from 1
    key: str  # "<questionnaire id>:<question id>"
    title: str
    answers: tuple[str, ...]  # empty when left unanswered


class HandOver(BaseModel):
    """交接: what the course chat hands over once the requirements are clear:
    the slot table as it stands (slot_table.py) and the questions the user
    answered, which the table's question references are read from."""

    conversation_id: uuid.UUID
    original_request: str  # 原话: the conversation's first message, verbatim
    settings: CourseSettings
    table: dict[str, Any]
    questions: list[Question]


@dataclass(frozen=True)
class HandOverResult:
    """started: this hand-over created the course and its first run; False
    when the conversation's course already existed (handed over before)."""

    course_id: uuid.UUID
    started: bool


# ---------- derived state ----------

BuildStep = Literal[
    "draw_map",
    "arrange_syllabus",
    "review",
    "done",
]
BuildStatus = Literal["running", "waiting_user", "failed", "done"]
RunStatus = Literal["idle", "running", "failed"]


@dataclass(frozen=True)
class Facts:
    """What the current step is computed from."""

    has_map: bool
    has_syllabus: bool
    confirmed: bool


@dataclass(frozen=True)
class RunState:
    status: RunStatus
    run_id: uuid.UUID | None
    lease_until: datetime | None
    error_code: str | None
    error_problems: list[str]


# ---------- what callers get back ----------


class BuildError(BaseModel):
    code: str
    problems: list[str]


class BuildView(BaseModel):
    """建课状态."""

    course_id: uuid.UUID
    conversation_id: uuid.UUID | None  # the conversation it was handed over from
    step: BuildStep
    status: BuildStatus
    error: BuildError | None
    updated_at: datetime


class ScheduleView(BaseModel):
    """这门课的日程: the plan as the page sent it (None = 不排期), the period
    fixed when it was placed, and each lesson's day in the schedule."""

    plan: ScheduleChoice | None
    period_start: date | None  # 开始日; None until placed
    period_end: date | None  # 结束日; None until placed, and for 不限
    lessons: list[LessonDate]  # finished ones included; empty until placed


# ---------- the AI's answers ----------


class MapEdge(BaseModel):
    before: Name
    after: Name


class DrawOutput(BaseModel):
    """画知识地图: point names and edges by name."""

    points: list[Name]
    edges: list[MapEdge]


class LessonOutput(BaseModel):
    title: Name
    goal: Name
    points: list[Name]


class UnitOutput(BaseModel):
    name: Name
    lessons: list[LessonOutput]


class ChapterOutput(BaseModel):
    name: Name
    units: list[UnitOutput]


class SyllabusOutput(BaseModel):
    """排课: course name, chapters -> units -> lessons, points by name."""

    name: Name
    chapters: list[ChapterOutput]
