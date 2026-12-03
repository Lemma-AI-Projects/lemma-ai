from collections.abc import Sequence

from core.errors import BusinessError

# Refusals of a user action or a hand-over.
DEADLINE_NOT_AFTER_TODAY = "deadline_not_after_today"
STEP_MISMATCH = "step_mismatch"
# The slot table still has empty slots; problems = the slots.
REQUIREMENTS_INCOMPLETE = "requirements_incomplete"
# One question sits in more than one slot; problems = one sentence each.
REQUIREMENTS_DOUBLED = "requirements_doubled"
# Every revision allowed has been made.
REVISIONS_USED_UP = "revisions_used_up"

_STATUS = {
    DEADLINE_NOT_AFTER_TODAY: 422,
    STEP_MISMATCH: 409,
    REQUIREMENTS_INCOMPLETE: 422,
    REQUIREMENTS_DOUBLED: 422,
    REVISIONS_USED_UP: 409,
}

# Why a run failed (shown in the build view's error, never raised as HTTP).
# Besides these, a failed AI call stores the ai/ error code (ai_timeout,
# ai_output_rejected, ...) and a refused library write stores the library's.
STALLED = "stalled"  # the lease ran out: the task died or hangs
NOT_STARTED = "not_started"  # at an AI step with nothing running
ENQUEUE_FAILED = "enqueue_failed"
INTERNAL_ERROR = "internal_error"


class AIStepFailed(Exception):
    """An AI step gave nothing to write: the call failed (code = the ai/
    error code) or its output kept failing the check (ai_output_rejected,
    with the last problems)."""

    def __init__(self, code: str, problems: Sequence[str] = ()) -> None:
        super().__init__(code)
        self.code = code
        self.problems = list(problems)


class CourseBuilderError(BusinessError):
    """A user action or a hand-over refused; nothing was written. A missing
    course, someone else's, or a deleted one surfaces as the course
    library's course_not_found."""

    def __init__(self, code: str, *, problems: Sequence[str] = (), message: str = "") -> None:
        super().__init__(code, _STATUS[code], message)
        self.problems = list(problems)
