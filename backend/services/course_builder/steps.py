"""The step table, the current step, and the status the page sees. Pure.

Which step a build is at is never stored: it is the first step of the table
that is not done, and "done" looks only at facts (what the course library
holds, what the builder's intermediate data holds). The only stored state is
the run: idle / running / failed, with a lease. Adding a step = one row here
(plus its AI function or user action).
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from services.course_builder.errors import NOT_STARTED, STALLED
from services.course_builder.types import (
    BuildStatus,
    BuildStep,
    Facts,
    RunState,
    ScheduleStatus,
    Work,
)
from services.course_library import CourseInfo

StepKind = Literal["ai", "user"]


@dataclass(frozen=True)
class Step:
    name: BuildStep
    kind: StepKind
    done: Callable[[Facts], bool]


STEPS: tuple[Step, ...] = (
    Step("intake", "ai", lambda f: f.has_qa_pairs or f.round1_written),
    Step("answer_round1", "user", lambda f: f.has_qa_pairs or f.round1_submitted),
    Step("followup", "ai", lambda f: f.has_qa_pairs or f.round2_written),
    Step("answer_round2", "user", lambda f: f.has_qa_pairs),
    Step("draw_map", "ai", lambda f: f.has_map or f.has_map_draft),
    Step("cross_check_map", "ai", lambda f: f.has_map),
    Step("arrange_syllabus", "ai", lambda f: f.has_syllabus),
    Step("review", "user", lambda f: f.confirmed),
)
_KINDS: dict[str, StepKind] = {step.name: step.kind for step in STEPS}


def facts_of(course: CourseInfo, work: Work) -> Facts:
    """The facts from 查课程 and the builder's intermediate data."""
    q = work.questionnaire
    return Facts(
        has_qa_pairs=course.qa_pairs is not None,
        has_map=course.counts.points > 0,
        has_syllabus=course.counts.chapters > 0,
        confirmed=course.confirmed_at is not None,
        round1_written=q is not None,
        round1_submitted=q is not None and q.round1_submitted,
        round2_written=q is not None and q.round2 is not None,
        has_map_draft=work.map_draft is not None,
    )


def current_step(facts: Facts) -> BuildStep:
    for step in STEPS:
        if not step.done(facts):
            return step.name
    return "done"


def is_ai_step(step: BuildStep) -> bool:
    return _KINDS.get(step) == "ai"


def page_status(
    step: BuildStep, run: RunState, *, now: datetime
) -> tuple[BuildStatus, str | None]:
    """(status, failure code). At a user step the run state does not matter;
    at an AI step: running within the lease -> running, past it -> stalled;
    failed -> the stored code; idle -> not_started."""
    if step == "done":
        return "done", None
    if not is_ai_step(step):
        return "waiting_user", None
    if run.status == "running":
        if run.lease_until is not None and run.lease_until > now:
            return "running", None
        return "failed", STALLED
    if run.status == "failed":
        return "failed", run.error_code
    return "failed", NOT_STARTED


def schedule_status(has_plan: bool, placed: bool) -> ScheduleStatus:
    """No plan -> none; the plan has a start date -> placed; else pending."""
    if not has_plan:
        return "none"
    return "placed" if placed else "pending"
