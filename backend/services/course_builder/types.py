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
    when the conversation's course already existed (handed over before).
    run_id / kind: the run the course card shows — the one just started, or
    the course's latest (None for a build without recorded runs)."""

    course_id: uuid.UUID
    started: bool
    run_id: uuid.UUID | None = None
    kind: "RunKind | None" = None


# ---------- derived state ----------

BuildStep = Literal[
    "draw_map",
    "arrange_syllabus",
    "revise",
    "review",
    "done",
]
BuildStatus = Literal["running", "waiting_user", "failed", "done"]
RunStatus = Literal["idle", "running", "failed"]


@dataclass(frozen=True)
class Facts:
    """What the current step is computed from: the course library's content,
    and a revision request not dealt with yet (the build record's)."""

    has_map: bool
    has_syllabus: bool
    confirmed: bool
    pending_revision: bool = False


# ---------- revisions (course_builds.revisions_json) ----------

RevisionSource = Literal["questionnaire", "typed"]  # 问卷的「其他」, or a typed message
# revised: the course changed (counted); unchanged: nothing could be done,
# with why (not counted); dropped: the user kept the previous version after
# the revision failed.
RevisionOutcome = Literal["revised", "unchanged", "dropped"]


class RevisionRecord(BaseModel):
    """One revision request, the user's words verbatim, and what became of
    it (outcome None: not dealt with yet)."""

    words: str
    source: RevisionSource
    at: datetime
    outcome: RevisionOutcome | None = None
    run_id: uuid.UUID | None = None  # the run that dealt with it
    number: int | None = None  # 第几次修改, when revised
    unmet: list[str] = Field(default_factory=list)  # what was not done, and why
    diff: str | None = None  # revised: what changed against the version before


def pending_revision(revisions: list[RevisionRecord]) -> RevisionRecord | None:
    return revisions[-1] if revisions and revisions[-1].outcome is None else None


def revisions_done(revisions: list[RevisionRecord]) -> int:
    return sum(1 for record in revisions if record.outcome == "revised")


# ---------- runs (course_builds.runs_json) ----------

# build: the first run, started by the hand-over. retry: the user picked
# 再试一次 after a failure (of the build, or of a revision). revise: a
# revision request started it.
RunKind = Literal["build", "retry", "revise"]
# How a run ended, once that is settled. succeeded: the course got to
# review (built, or revised). unchanged: the revision changed nothing (not
# counted). failed: it stopped at failed_step. abandoned: its revision failed
# and the user kept the previous version.
RunEnd = Literal["succeeded", "unchanged", "failed", "abandoned"]
RunResult = Literal["running", "succeeded", "unchanged", "failed", "abandoned"]


class RunRecord(BaseModel):
    """One run as the build record keeps it. `result` stays None while the
    run is the build's latest (how it stands is read off the build then); it
    is written down when the next run starts, or when the user gives its
    revision up. `revision`: the index in revisions_json of the request it
    works on (a revise run, or the retry of one)."""

    run_id: uuid.UUID
    kind: RunKind
    revision: int | None = None
    result: RunEnd | None = None
    failed_step: BuildStep | None = None
    error_code: str | None = None
    error_problems: list[str] = Field(default_factory=list)


# ---------- the closing turn ----------

# ready: built; revised / unchanged: a revision ended; failed: the build
# failed at an AI step; revise_failed: the revision failed.
ClosingEvent = Literal["ready", "revised", "unchanged", "failed", "revise_failed"]


@dataclass(frozen=True)
class Closing:
    """What a run's closing turn is about: the course chat is handed this
    and answers in the conversation."""

    course_id: uuid.UUID
    user_id: uuid.UUID
    conversation_id: uuid.UUID
    run_id: uuid.UUID  # the run being closed; for ready / revised, the one that produced the version
    event: ClosingEvent
    revisions_done: int
    step: BuildStep | None = None  # failed / revise_failed: where it stopped
    code: str | None = None  # failed / revise_failed: why
    revision: RevisionRecord | None = None  # revised / unchanged / revise_failed
    has_map: bool = False  # failed: whether the map was written before it stopped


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


class RunRevision(BaseModel):
    """The revision a run worked on: the user's words verbatim; what changed
    (one sentence each, the program's comparison of the two versions; empty
    unless this run revised the course); what was not done, and why."""

    words: str
    changes: list[str]
    unmet: list[str]


# Where a version of the course stands. awaiting_confirmation: the latest
# one, waiting for the user. on_hold: the latest one, while a revision of it
# is going on or failed and isn't decided. superseded: a later revision
# succeeded. confirmed: the user confirmed it.
VersionState = Literal["awaiting_confirmation", "on_hold", "superseded", "confirmed"]


class BuildRun(BaseModel):
    """One run of the build as the page is shown it (each course card in the
    conversation shows its own). failed_step / error: where and why it
    stopped, for failed and abandoned. revision: for a run that revises.
    version: set for a run that produced a version of the course (result
    succeeded) — where that version stands now."""

    run_id: uuid.UUID
    kind: RunKind
    result: RunResult
    failed_step: BuildStep | None = None
    error: BuildError | None = None
    revision: RunRevision | None = None
    version: VersionState | None = None


class BuildView(BaseModel):
    """建课状态. run_id / kind: the run going on, or the latest one when
    nothing is running; runs: every run, oldest first (empty for a build
    from before runs were recorded). The last three are for the course chat,
    not the page."""

    course_id: uuid.UUID
    conversation_id: uuid.UUID | None  # the conversation it was handed over from
    step: BuildStep
    status: BuildStatus
    error: BuildError | None
    updated_at: datetime
    run_id: uuid.UUID | None = None
    kind: RunKind | None = None
    runs: list[BuildRun] = Field(default_factory=list)
    revisions_done: int = 0
    # The words of the revision not dealt with yet (being made, or failed).
    revision_request: str | None = None
    # The last run ended without its closing turn and nothing is running.
    closing_owed: bool = False


# none: no dates (不排期, or no syllabus yet). preview: not placed yet; the
# dates are computed for today, nothing written. placed: in the schedule.
Placement = Literal["none", "preview", "placed"]


class ScheduleView(BaseModel):
    """这门课的日程: the plan as the page sent it (None = 不排期), the
    period, and each lesson's day — as placed into the schedule, or, before
    the course is confirmed, as placing it today would give (`placement`)."""

    plan: ScheduleChoice | None
    placement: Placement
    period_start: date | None  # 开始日; None when placement is none
    period_end: date | None  # 结束日; None when placement is none, and for 不限
    lessons: list[LessonDate]  # finished ones included; empty when placement is none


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


class ReviseOutput(BaseModel):
    """按意见修改: the map (both lists empty when the map is left as it is),
    the whole syllabus every time, and what was not done, with why."""

    map: DrawOutput
    syllabus: SyllabusOutput
    unmet: list[Name]
