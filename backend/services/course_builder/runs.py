"""The runs of a build: how each one ended, and what the page is shown of
it. Pure.

Every start of the builder's task is a run with a kind (build, retry,
revise); the closing turn alone, for a run that ended without it, is not a
new one. The build record keeps them in order (course_builds.runs_json).

How a run ended is not written when it ends. While it is the build's latest
run it is read off the build as it stands — the page status, and what
became of the revision it worked on — so it can never disagree with the
status the page polls (a run found past its lease reads as failed like the
build does). It is written down at the two moments the build moves on from
it: when the next run starts (`settled`), and when the user gives up the
revision it failed at (`abandoned`).

A run that succeeded produced a version of the course (the one built, or
the one a revision left). Earlier versions are not kept; only where each
stands is told (`latest_version_state`): the latest one awaits confirmation,
is on hold or is confirmed, every one before it is superseded.
"""

from collections.abc import Sequence

from services.course_builder.types import (
    BuildError,
    BuildRun,
    BuildStatus,
    BuildStep,
    RevisionRecord,
    RunRecord,
    RunRevision,
    VersionState,
)


def _request(record: RunRecord, revisions: Sequence[RevisionRecord]) -> RevisionRecord | None:
    """The revision request the run works on."""
    if record.revision is None or not 0 <= record.revision < len(revisions):
        return None
    return revisions[record.revision]


def as_it_stands(
    record: RunRecord,
    *,
    step: BuildStep,
    status: BuildStatus,
    error: BuildError | None,
    revisions: Sequence[RevisionRecord],
) -> RunRecord:
    """The build's latest run with how it stands filled in from the build:
    still None while running; failed at the current step with the build's
    error; otherwise it got the course to review — unchanged when the
    revision it dealt with changed nothing, else succeeded. A result already
    written down (abandoned) stays."""
    if record.result is not None or status == "running":
        return record
    if status == "failed":
        return record.model_copy(
            update={
                "result": "failed",
                "failed_step": step,
                "error_code": error.code if error is not None else None,
                "error_problems": list(error.problems) if error is not None else [],
            }
        )
    request = _request(record, revisions)
    unchanged = request is not None and request.run_id == record.run_id and request.outcome == "unchanged"
    return record.model_copy(update={"result": "unchanged" if unchanged else "succeeded"})


def settled(
    records: Sequence[RunRecord],
    *,
    step: BuildStep,
    status: BuildStatus,
    error: BuildError | None,
    revisions: Sequence[RevisionRecord],
) -> list[RunRecord]:
    """The records with the latest one's end written down, as the build
    stands right before the next run starts."""
    if not records:
        return []
    last = as_it_stands(records[-1], step=step, status=status, error=error, revisions=revisions)
    return [*records[:-1], last]


def abandoned(records: Sequence[RunRecord]) -> list[RunRecord]:
    """The (settled, failed) latest run marked abandoned: the user kept the
    previous version instead of trying its revision again."""
    if not records:
        return []
    return [*records[:-1], records[-1].model_copy(update={"result": "abandoned"})]


def _changes(diff: str | None) -> list[str]:
    """review.diff_text's lines, one sentence each, without the list marks."""
    return [line.removeprefix("- ").strip() for line in (diff or "").splitlines() if line.strip()]


def run_view(record: RunRecord, revisions: Sequence[RevisionRecord]) -> BuildRun:
    """A run as the page is shown it. What changed and what was not done are
    this run's only when it is the one that dealt with the request."""
    revision = None
    request = _request(record, revisions)
    if request is not None:
        dealt = request.run_id == record.run_id
        revision = RunRevision(
            words=request.words,
            changes=_changes(request.diff) if dealt and request.outcome == "revised" else [],
            unmet=list(request.unmet) if dealt else [],
        )
    stopped = record.result in ("failed", "abandoned")
    return BuildRun(
        run_id=record.run_id,
        kind=record.kind,
        result=record.result or "running",
        failed_step=record.failed_step if stopped else None,
        error=BuildError(code=record.error_code, problems=list(record.error_problems))
        if stopped and record.error_code is not None
        else None,
        revision=revision,
    )


def runs_view(
    records: Sequence[RunRecord],
    *,
    step: BuildStep,
    status: BuildStatus,
    error: BuildError | None,
    revisions: Sequence[RevisionRecord],
) -> list[BuildRun]:
    """Every run, oldest first; the latest as it stands now; each run that
    produced a version of the course with where that version stands."""
    now = settled(records, step=step, status=status, error=error, revisions=revisions)
    shown = [run_view(record, revisions) for record in now]
    versions = [index for index, run in enumerate(shown) if run.result == "succeeded"]
    for index in versions[:-1]:
        shown[index] = shown[index].model_copy(update={"version": "superseded"})
    if versions:
        latest = versions[-1]
        shown[latest] = shown[latest].model_copy(update={"version": latest_version_state(step, status)})
    return shown


def latest_version_state(step: BuildStep, status: BuildStatus) -> VersionState:
    """Where the latest version of the course stands, from where the build
    stands: confirmed once the build is done; awaiting confirmation while
    the build waits at review; otherwise on hold — a revision of it is
    running (its closing turn included) or failed and isn't decided. After a
    revision that changed nothing, or was given up, the build is back at
    review and the version awaits confirmation again."""
    if step == "done":
        return "confirmed"
    if step == "review" and status == "waiting_user":
        return "awaiting_confirmation"
    return "on_hold"
