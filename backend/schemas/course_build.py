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


class RunRevisionOut(_Wire):
    """The revision a run worked on."""

    words: str  # the user's request, verbatim
    # What changed against the version before, one sentence each (written by
    # the program from comparing the two versions); empty unless this run
    # revised the course.
    changes: list[str]
    unmet: list[str]  # what was not done, and why


class BuildRunOut(_Wire):
    """One run of the build: each start of the builder (the build, a retry,
    a revision). Every course card in the conversation
    ({"type": "course_build", "courseId", "runId", "kind"}) shows one run;
    GET /conversations/{id}/messages attaches it to the card as `run`.

    result: running | succeeded (built, or revised) | unchanged (the
    revision changed nothing; not counted) | failed | abandoned (its
    revision failed and the user kept the previous version). The card whose
    run is running is the live one: it shows GET build's step. The others
    stay on their result."""

    run_id: uuid.UUID
    kind: Literal["build", "retry", "revise"]
    result: Literal["running", "succeeded", "unchanged", "failed", "abandoned"]
    # Where and why it stopped: failed and abandoned only.
    failed_step: Literal["draw_map", "arrange_syllabus", "revise", "review", "done"] | None
    error: BuildErrorOut | None
    # Runs that revise (kind revise, or the retry of a failed revision).
    revision: RunRevisionOut | None
    # Set for a run that produced a version of the course (result succeeded):
    # where that version stands now. awaiting_confirmation: the latest one,
    # waiting for the user. on_hold: the latest one, while a revision of it is
    # running or failed and isn't decided. superseded: a later revision
    # succeeded. confirmed. At most one version is not superseded. A revision
    # that changed nothing, or was given up, puts the version it was about
    # back to awaiting_confirmation. The 系统通知 of a version (role system,
    # tool {"type": "course_event", "courseId", "event": ready | revised,
    # "runId"}) carries the run's id; GET /conversations/{id}/messages
    # attaches the run to it as `run`.
    version: Literal["awaiting_confirmation", "on_hold", "superseded", "confirmed"] | None


class BuildOut(_Wire):
    """建课状态. Poll every ~2 s while status is running. review + running:
    the content is there, the closing turn in the conversation is still
    being written.

    run_id / kind: the run going on, or the latest one when nothing is
    running. runs: every run, oldest first; the last one is run_id's, and
    its result always agrees with status (running with running, failed with
    failed, anything else with waiting_user / done). A build from before
    runs were recorded has run_id and kind null and runs empty."""

    course_id: uuid.UUID
    # The 课程生成模式 conversation the course was handed over from (null
    # for courses built before conversations, or once it is deleted).
    conversation_id: uuid.UUID | None
    step: Literal["draw_map", "arrange_syllabus", "revise", "review", "done"]
    status: Literal["running", "waiting_user", "failed", "done"]
    error: BuildErrorOut | None
    updated_at: datetime
    run_id: uuid.UUID | None
    kind: Literal["build", "retry", "revise"] | None
    runs: list[BuildRunOut]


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
    """这门课的日程.

    placement says what the dates are:
    - placed: the course is confirmed and in the schedule; the real days.
    - preview: not confirmed yet; the days and the period that confirming
      today would give, computed on request and not written (every status
      is todo). Confirming on the same day, with the user's schedule
      unchanged in between, places exactly these days; fetch again rather
      than keep them across days.
    - none: no dates — 不排期 (plan null), or no syllabus yet; period null,
      lessons empty."""

    plan: SchedulePlanOut | None
    placement: Literal["none", "preview", "placed"]
    period_start: date | None  # 开始日: the day it was placed; today for a preview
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
