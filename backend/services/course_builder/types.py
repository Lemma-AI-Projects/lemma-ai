"""What goes into and comes out of the course builder, what it keeps while a
course is being built, and the structures the AI hands back.

Knowledge points are referred to by NAME everywhere in here (that is what
the AI reads and writes, and what the checks work on); the course library
turns names into ids when it stores them.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator

from services.course_library import KnowledgeMapInput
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


class StartCourse(BaseModel):
    """新建课程并开始建课."""

    text: str  # 原话, stored as received
    volume: Volume = "medium"
    schedule: ScheduleChoice | None = None
    request_id: str | None = None


class AnswerInput(BaseModel):
    question_id: str
    answer: str


# ---------- what the builder keeps while building (course_builds.work_json) ----------


class WrittenPair(BaseModel):
    """A pair the intake AI wrote from the user's own words. `slot` is the
    temporary mark check one uses; it never reaches the course library."""

    question: str
    answer: str
    slot: str | None = None


class Question(BaseModel):
    """A question for the user. Options never include 自己写 (the page adds it)."""

    id: str
    question: str
    options: list[str]
    slot: str | None = None  # round 1 only
    answer: str | None = None


class Questionnaire(BaseModel):
    """问卷过程: written pairs and round 1 come from intake; round 2 is None
    until the follow-up AI has written it."""

    written: list[WrittenPair]
    round1: list[Question]
    round1_submitted: bool = False
    round2: list[Question] | None = None


class Work(BaseModel):
    """Intermediate data the course library does not keep. The questionnaire
    stays after its pairs are handed to the library: the page shows the
    submitted rounds from it. The map draft is cleared in the transaction
    that writes the map."""

    questionnaire: Questionnaire | None = None
    map_draft: KnowledgeMapInput | None = None  # 图一, passed the structure check


# ---------- derived state ----------

BuildStep = Literal[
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
BuildStatus = Literal["running", "waiting_user", "failed", "done"]
RunStatus = Literal["idle", "running", "failed"]


@dataclass(frozen=True)
class Facts:
    """What the current step is computed from."""

    has_qa_pairs: bool
    has_map: bool
    has_syllabus: bool
    confirmed: bool
    round1_written: bool
    round1_submitted: bool
    round2_written: bool
    has_map_draft: bool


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


class QuestionView(BaseModel):
    id: str
    question: str
    options: list[str]
    answer: str | None


class QuestionnaireView(BaseModel):
    round: int
    questions: list[QuestionView]


class BuildView(BaseModel):
    """建课状态."""

    course_id: uuid.UUID
    step: BuildStep
    status: BuildStatus
    error: BuildError | None
    original_request: str  # 原话
    name: str | None  # 课程名; None until the syllabus is written
    questionnaire: QuestionnaireView | None  # only on the two answering steps
    submitted_rounds: list[QuestionnaireView]  # rounds already submitted, in order
    updated_at: datetime


class ScheduleView(BaseModel):
    """这门课的日程: the plan as the page sent it (None = 不排期), the period
    fixed when it was placed, and each lesson's day in the schedule."""

    plan: ScheduleChoice | None
    period_start: date | None  # 开始日; None until placed
    period_end: date | None  # 结束日; None until placed, and for 不限
    lessons: list[LessonDate]  # finished ones included; empty until placed


# ---------- what the AI hands back (text stripped) ----------

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
# Map and syllabus names may come back empty: the course library's check
# reports that as a problem sentence, which tells the model more than a
# schema error does.
Name = Annotated[str, StringConstraints(strip_whitespace=True)]
Slot = Literal["主题", "范围", "目的", "深度", "起点", "讲解风格"]


class IntakePair(BaseModel):
    question: Text
    answer: Text
    slot: Slot | None = None


class IntakeQuestion(BaseModel):
    question: Text
    options: list[Text] = Field(min_length=2)
    slot: Slot


class IntakeOutput(BaseModel):
    """问卷 ①: pairs written from the user's words, round 1 questions."""

    pairs: list[IntakePair]
    questions: list[IntakeQuestion] = Field(max_length=6)


class FollowupQuestion(BaseModel):
    question: Text
    options: list[Text] = Field(min_length=2)


class FollowupOutput(BaseModel):
    """问卷 ③: round 2 questions. The count is check two, not the schema, so
    a wrong count goes back to the model as a problem sentence."""

    questions: list[FollowupQuestion]


class MapEdge(BaseModel):
    before: Name
    after: Name


class DrawOutput(BaseModel):
    """画图一: point names and edges by name."""

    points: list[Name]
    edges: list[MapEdge]


class RedrawOutput(BaseModel):
    """重画连线: edges only, over the given point names."""

    edges: list[MapEdge]


RulingChoice = Literal["A", "B", "C"]  # 甲 → 乙 / 乙 → 甲 / 不连


class RulingAnswer(BaseModel):
    gap: int  # 第几条分歧, from 1
    choice: RulingChoice


class RulingOutput(BaseModel):
    """定夺: one answer per gap."""

    answers: list[RulingAnswer]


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
