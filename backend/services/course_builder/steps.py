"""The step table, the current step, and the status the page sees. Pure.

Which step a build is at is never stored: it is the first step of the table
that is not done, and "done" looks only at facts (what the course library
holds, and whether a revision request is waiting). The only stored state is
the run: idle / running / failed, with a lease, and which run's closing turn
is written. Adding a step = one row here (plus its AI function or user
action).

The requirements are settled before a build exists: the course chat hands
over the qa pairs together with the course (flow.hand_over), so the table
starts at the knowledge map.

A run ends with its closing turn (the course chat told how it went, its
answer in the conversation) written together with the run's end. A run
that ended without one — the task died, or could not be enqueued — owes it
once nothing is running any more.
"""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from services.course_builder.errors import NOT_STARTED, STALLED
from services.course_builder.types import (
    BuildStatus,
    BuildStep,
    Facts,
    RevisionRecord,
    RunState,
    pending_revision,
)
from services.course_library import CourseInfo

StepKind = Literal["ai", "user"]


@dataclass(frozen=True)
class Step:
    name: BuildStep
    kind: StepKind
    done: Callable[[Facts], bool]


STEPS: tuple[Step, ...] = (
    Step("draw_map", "ai", lambda f: f.has_map),
    Step("arrange_syllabus", "ai", lambda f: f.has_syllabus),
    Step("revise", "ai", lambda f: not f.pending_revision),
    Step("review", "user", lambda f: f.confirmed),
)
_KINDS: dict[str, StepKind] = {step.name: step.kind for step in STEPS}


def facts_of(course: CourseInfo, revisions: Sequence[RevisionRecord] = ()) -> Facts:
    """The facts from 查课程 and the build record's revisions."""
    return Facts(
        has_map=course.counts.points > 0,
        has_syllabus=course.counts.chapters > 0,
        confirmed=course.confirmed_at is not None,
        pending_revision=pending_revision(list(revisions)) is not None,
    )


def current_step(facts: Facts) -> BuildStep:
    for step in STEPS:
        if not step.done(facts):
            return step.name
    return "done"


def is_ai_step(step: BuildStep) -> bool:
    return _KINDS.get(step) == "ai"


def _within_lease(run: RunState, now: datetime) -> bool:
    return run.lease_until is not None and run.lease_until > now


def page_status(
    step: BuildStep, run: RunState, *, now: datetime
) -> tuple[BuildStatus, str | None]:
    """(status, failure code). At review: running while a run is still
    writing its closing turn within the lease, otherwise waiting_user; at an
    AI step: running within the lease, past it -> stalled; failed -> the
    stored code; idle -> not_started."""
    if step == "done":
        return "done", None
    if not is_ai_step(step):
        if run.status == "running" and _within_lease(run, now):
            return "running", None
        return "waiting_user", None
    if run.status == "running":
        if _within_lease(run, now):
            return "running", None
        return "failed", STALLED
    if run.status == "failed":
        return "failed", run.error_code
    return "failed", NOT_STARTED


def closing_owed(
    step: BuildStep,
    run: RunState,
    *,
    closed_run_id: uuid.UUID | None,
    has_conversation: bool,
    now: datetime,
) -> bool:
    """The last run ended without its closing turn and nothing is running:
    it failed, or is still marked running past its lease. Only a build with
    a conversation has closing turns."""
    if not has_conversation or step == "done" or run.run_id is None or run.run_id == closed_run_id:
        return False
    if run.status == "failed":
        return True
    return run.status == "running" and not _within_lease(run, now)


def owed_closing_code(run: RunState, *, now: datetime) -> str | None:
    """Why the run owing a closing ended, as its closing tells it: the stored
    failure, or stalled for a run still marked running past its lease."""
    if run.status == "failed":
        return run.error_code
    if run.status == "running" and not _within_lease(run, now):
        return STALLED
    return None
