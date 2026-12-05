"""The runs of a build: how each one stands or ended, what the page is shown
of it, the wire shape of the build view, and the runs attached to the
course cards of a loaded history. No database, no network."""

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest

from schemas.course_build import BuildOut
from services import course_conversation_service as ccs
from services.course_builder import BuildError, BuildView
from services.course_builder import runs as r
from services.course_builder.types import RevisionRecord, RunRecord
from services.course_library import COURSE_NOT_FOUND, CourseLibraryError
from services.course_scheduling import LessonDate, SchedulePlan, SchedulePreview

R1, R2, R3, R4, R5 = (uuid.uuid4() for _ in range(5))
TIMEOUT = BuildError(code="ai_timeout", problems=[])
WORDS = "把两节课合成一节"


def request(**more: Any) -> RevisionRecord:
    return RevisionRecord(words=WORDS, source="typed", at=datetime(2026, 12, 3, tzinfo=UTC), **more)


def shown(records: list[RunRecord], step: str, status: str, error: BuildError | None = None, revisions: list[RevisionRecord] | None = None) -> list[Any]:
    return r.runs_view(records, step=step, status=status, error=error, revisions=revisions or [])  # type: ignore[arg-type]


def moved_on(records: list[RunRecord], step: str, status: str, error: BuildError | None = None, revisions: list[RevisionRecord] | None = None) -> list[RunRecord]:
    return r.settled(records, step=step, status=status, error=error, revisions=revisions or [])  # type: ignore[arg-type]


# ---------- the latest run is read off the build ----------


@pytest.mark.parametrize(
    ("step", "status", "error", "result", "failed_step"),
    [
        ("draw_map", "running", None, "running", None),
        ("review", "running", None, "running", None),  # its closing turn is being written
        ("arrange_syllabus", "failed", TIMEOUT, "failed", "arrange_syllabus"),
        ("draw_map", "failed", BuildError(code="stalled", problems=[]), "failed", "draw_map"),  # found past its lease
        ("review", "waiting_user", None, "succeeded", None),
        ("done", "done", None, "succeeded", None),
    ],
)
def test_the_latest_run_agrees_with_the_status_the_page_polls(step: str, status: str, error: BuildError | None, result: str, failed_step: str | None) -> None:
    [run] = shown([RunRecord(run_id=R1, kind="build")], step, status, error)
    assert (run.run_id, run.kind, run.result, run.failed_step) == (R1, "build", result, failed_step)
    assert run.error == (error if result == "failed" else None) and run.revision is None


def test_nothing_is_written_down_while_the_run_is_the_latest() -> None:
    records = [RunRecord(run_id=R1, kind="build")]
    shown(records, "draw_map", "failed", TIMEOUT)
    assert records[0].result is None  # read off the build each time, not stored


def test_a_build_from_before_runs_were_recorded_has_none() -> None:
    assert shown([], "review", "waiting_user") == [] and moved_on([], "review", "waiting_user") == []


# ---------- the build moves on: the run's end is written down ----------


def test_a_build_that_fails_is_retried_revised_and_given_up() -> None:
    """生成失败 → 再试一次成功 → 提修改意见失败 → 再试一次又失败 → 不改了。"""
    records = [RunRecord(run_id=R1, kind="build")]
    # 再试一次 after the build failed drawing the map.
    records = [*moved_on(records, "draw_map", "failed", TIMEOUT), RunRecord(run_id=R2, kind="retry")]
    assert [x.result for x in shown(records, "draw_map", "running")] == ["failed", "running"]
    # A revision request at review.
    records = [*moved_on(records, "review", "waiting_user"), RunRecord(run_id=R3, kind="revise", revision=0)]
    revisions = [request()]
    assert [x.result for x in shown(records, "revise", "running", revisions=revisions)] == ["failed", "succeeded", "running"]
    # It failed; 再试一次 takes the same request.
    rejected = BuildError(code="ai_output_rejected", problems=["「质点」没有任何连线"])
    records = [*moved_on(records, "revise", "failed", rejected, revisions), RunRecord(run_id=R4, kind="retry", revision=0)]
    # It failed again; 不改了，用上一版.
    records = r.abandoned(moved_on(records, "revise", "failed", TIMEOUT, revisions))
    revisions = [request(outcome="dropped", run_id=R4)]

    runs = shown(records, "review", "waiting_user", revisions=revisions)
    assert [(x.kind, x.result, x.failed_step) for x in runs] == [
        ("build", "failed", "draw_map"),
        ("retry", "succeeded", None),
        ("revise", "failed", "revise"),
        ("retry", "abandoned", "revise"),
    ]
    assert runs[0].error == TIMEOUT and runs[1].error is None and runs[2].error == rejected and runs[3].error == TIMEOUT
    # Whether a retry redid the build or a revision: by its revision.
    assert runs[1].revision is None
    assert [x.revision.words for x in runs[2:]] == [WORDS, WORDS]  # type: ignore[union-attr]
    assert all(x.revision.changes == [] and x.revision.unmet == [] for x in runs[2:])  # type: ignore[union-attr]
    # The earlier failed run of the request stays failed; only the last is abandoned.
    assert [x.result for x in records] == ["failed", "succeeded", "failed", "abandoned"]


def test_a_revision_that_changed_the_course_says_what_changed_and_what_was_not_done() -> None:
    diff = "- 知识点：没有去掉；没有增加。现在 16 个。\n- 课数：7 节变成 6 节。"
    revisions = [request(outcome="revised", run_id=R2, number=1, diff=diff, unmet=["体量是中度，砍不到 5 个"])]
    records = [RunRecord(run_id=R1, kind="build", result="succeeded"), RunRecord(run_id=R2, kind="revise", revision=0)]
    run = shown(records, "review", "waiting_user", revisions=revisions)[-1]
    assert (run.kind, run.result) == ("revise", "succeeded")
    assert run.revision is not None and run.revision.words == WORDS
    assert run.revision.changes == ["知识点：没有去掉；没有增加。现在 16 个。", "课数：7 节变成 6 节。"]
    assert run.revision.unmet == ["体量是中度，砍不到 5 个"]


def test_a_revision_that_changed_nothing_is_unchanged() -> None:
    revisions = [request(outcome="unchanged", run_id=R2, unmet=["至少要 11 个知识点"])]
    records = [RunRecord(run_id=R1, kind="build", result="succeeded"), RunRecord(run_id=R2, kind="revise", revision=0)]
    run = shown(records, "review", "waiting_user", revisions=revisions)[-1]
    assert run.result == "unchanged" and run.revision is not None
    assert run.revision.changes == [] and run.revision.unmet == ["至少要 11 个知识点"]
    # Written down as such when the next run starts.
    assert moved_on(records, "review", "waiting_user", revisions=revisions)[-1].result == "unchanged"


def test_what_changed_belongs_to_the_run_that_dealt_with_the_request() -> None:
    """The request failed once (R2) and was revised by the retry (R3)."""
    revisions = [request(outcome="revised", run_id=R3, number=1, diff="- 课数：还是 7 节。", unmet=["x"])]
    records = [
        RunRecord(run_id=R1, kind="build", result="succeeded"),
        RunRecord(run_id=R2, kind="revise", revision=0, result="failed", failed_step="revise", error_code="ai_timeout"),
        RunRecord(run_id=R3, kind="retry", revision=0),
    ]
    _, failed, retried = shown(records, "review", "waiting_user", revisions=revisions)
    assert failed.revision is not None and (failed.revision.words, failed.revision.changes, failed.revision.unmet) == (WORDS, [], [])
    assert retried.result == "succeeded" and retried.revision is not None and retried.revision.changes == ["课数：还是 7 节。"]


def test_a_run_whose_request_is_not_there_is_shown_without_it() -> None:
    [run] = shown([RunRecord(run_id=R1, kind="revise", revision=3)], "review", "waiting_user")
    assert run.result == "succeeded" and run.revision is None


# ---------- versions: where each one stands ----------


def versions(records: list[RunRecord], step: str, status: str, error: BuildError | None = None, revisions: list[RevisionRecord] | None = None) -> list[str | None]:
    return [run.version for run in shown(records, step, status, error, revisions)]


BUILT = RunRecord(run_id=R1, kind="build", result="succeeded")


def test_a_run_that_did_not_succeed_is_no_version() -> None:
    assert versions([RunRecord(run_id=R1, kind="build")], "draw_map", "running") == [None]
    assert versions([RunRecord(run_id=R1, kind="build")], "draw_map", "failed", TIMEOUT) == [None]
    # The content is written, its closing turn is not: no version yet, so a
    # version the page sees always has its 系统通知 in the conversation.
    assert versions([RunRecord(run_id=R1, kind="build")], "review", "running") == [None]
    # A build that failed and was retried: the version is the retry's.
    failed = RunRecord(run_id=R1, kind="build", result="failed", failed_step="draw_map", error_code="ai_timeout")
    assert versions([failed, RunRecord(run_id=R2, kind="retry")], "review", "waiting_user") == [None, "awaiting_confirmation"]


def test_the_versions_of_a_course_that_is_revised_twice_and_confirmed() -> None:
    """生成好 → 修改成功 → 再提意见失败 → 不改了 → 确认。"""
    assert versions([BUILT.model_copy(update={"result": None})], "review", "waiting_user") == ["awaiting_confirmation"]
    # The first revision is running, then writing its closing turn.
    first = [BUILT, RunRecord(run_id=R2, kind="revise", revision=0)]
    assert versions(first, "revise", "running", revisions=[request()]) == ["on_hold", None]
    revised = [request(outcome="revised", run_id=R2, number=1)]
    assert versions(first, "review", "running", revisions=revised) == ["on_hold", None]
    # It succeeded: the old version is superseded, the new one awaits.
    assert versions(first, "review", "waiting_user", revisions=revised) == ["superseded", "awaiting_confirmation"]
    # A second request: running, then failed and not decided.
    second = [BUILT, RunRecord(run_id=R2, kind="revise", revision=0, result="succeeded"), RunRecord(run_id=R3, kind="revise", revision=1)]
    pending = [*revised, request()]
    assert versions(second, "revise", "running", revisions=pending) == ["superseded", "on_hold", None]
    assert versions(second, "revise", "failed", TIMEOUT, pending) == ["superseded", "on_hold", None]
    # 不改了，用上一版: the version it was about awaits confirmation again.
    dropped = [*revised, request(outcome="dropped", run_id=R3)]
    given_up = r.abandoned(moved_on(second, "revise", "failed", TIMEOUT, pending))
    assert versions(given_up, "review", "waiting_user", revisions=dropped) == ["superseded", "awaiting_confirmation", None]
    # 确认.
    assert versions(given_up, "done", "done", revisions=dropped) == ["superseded", "confirmed", None]


def test_a_revision_that_changed_nothing_gives_the_version_back() -> None:
    records = [BUILT, RunRecord(run_id=R2, kind="revise", revision=0)]
    unchanged = [request(outcome="unchanged", run_id=R2, unmet=["至少要 11 个知识点"])]
    # Its closing turn is still being written: on hold until it is.
    assert versions(records, "review", "running", revisions=unchanged) == ["on_hold", None]
    assert versions(records, "review", "waiting_user", revisions=unchanged) == ["awaiting_confirmation", None]
    assert [run.result for run in shown(records, "review", "waiting_user", revisions=unchanged)] == ["succeeded", "unchanged"]


def test_at_most_one_version_is_not_superseded() -> None:
    records = [
        BUILT,
        RunRecord(run_id=R2, kind="revise", revision=0, result="succeeded"),
        RunRecord(run_id=R3, kind="revise", revision=1, result="unchanged"),
        RunRecord(run_id=R4, kind="revise", revision=2, result="failed", failed_step="revise", error_code="ai_timeout"),
        RunRecord(run_id=R5, kind="retry", revision=2),
    ]
    revisions = [request(outcome="revised", run_id=R2, number=1), request(outcome="unchanged", run_id=R3), request(outcome="revised", run_id=R5, number=2)]
    assert versions(records, "review", "waiting_user", revisions=revisions) == ["superseded", "superseded", None, None, "awaiting_confirmation"]


# ---------- on the wire ----------


def view(**more: Any) -> BuildView:
    return BuildView(
        course_id=uuid.uuid4(), conversation_id=uuid.uuid4(), step="revise", status="failed", error=TIMEOUT, updated_at=datetime.now(UTC), **more
    )


def test_the_build_view_on_the_wire() -> None:
    revisions = [request()]
    runs = shown(
        [RunRecord(run_id=R1, kind="build", result="succeeded"), RunRecord(run_id=R2, kind="revise", revision=0)],
        "revise",
        "failed",
        TIMEOUT,
        revisions,
    )
    wire = BuildOut.model_validate(view(run_id=R2, kind="revise", runs=runs).model_dump()).model_dump(mode="json", by_alias=True)
    assert set(wire) == {"courseId", "conversationId", "step", "status", "error", "updatedAt", "runId", "kind", "runs"}
    assert (wire["runId"], wire["kind"]) == (str(R2), "revise")
    assert wire["runs"] == [
        {"runId": str(R1), "kind": "build", "result": "succeeded", "failedStep": None, "error": None, "revision": None, "version": "on_hold"},
        {
            "runId": str(R2),
            "kind": "revise",
            "result": "failed",
            "failedStep": "revise",
            "error": {"code": "ai_timeout", "problems": []},
            "revision": {"words": WORDS, "changes": [], "unmet": []},
            "version": None,
        },
    ]
    # The course chat's own fields stay off the wire.
    assert not {"revisionsDone", "revisionRequest", "closingOwed"} & set(wire)
    old = BuildOut.model_validate(view().model_dump()).model_dump(mode="json", by_alias=True)
    assert (old["runId"], old["kind"], old["runs"]) == (None, None, [])


# ---------- the course cards of a loaded history ----------


async def test_every_course_card_of_a_loaded_history_gets_its_own_run(monkeypatch: pytest.MonkeyPatch) -> None:
    course = uuid.uuid4()
    runs = shown(
        [RunRecord(run_id=R1, kind="build", result="failed", failed_step="draw_map", error_code="ai_timeout"), RunRecord(run_id=R2, kind="retry")],
        "arrange_syllabus",
        "running",
    )
    reads: list[uuid.UUID] = []

    async def get_build(_db: Any, *, user_id: uuid.UUID, course_id: uuid.UUID) -> BuildView:
        reads.append(course_id)
        return view(run_id=R2, kind="retry", runs=runs)

    monkeypatch.setattr(ccs.course_builder, "get_build", get_build)
    questionnaire = {"type": "questionnaire", "questionnaireId": "q", "questions": [], "status": "closed"}
    tools = [
        None,
        ccs.course_card(course, run_id=R1, kind="build"),
        questionnaire,
        ccs.course_card(course, run_id=R2, kind="retry"),
        ccs.course_card(course, run_id=R5, kind="revise"),  # a run the build doesn't know
        {"type": "course_build", "courseId": str(course)},  # a card from before runs
    ]
    out = await ccs.with_runs(None, user_id=uuid.uuid4(), tools=tools)  # type: ignore[arg-type]

    assert out[0] is None and out[2] is questionnaire
    assert out[1] == {
        **tools[1],  # type: ignore[dict-item]
        "run": {"runId": str(R1), "kind": "build", "result": "failed", "failedStep": "draw_map", "error": {"code": "ai_timeout", "problems": []}, "revision": None, "version": None},
    }
    assert out[3]["run"]["result"] == "running" and out[3]["run"]["runId"] == str(R2)  # type: ignore[index]
    assert out[4]["run"] is None and out[5]["run"] is None  # type: ignore[index]
    assert reads == [course]  # the build is read once for the conversation's course
    assert "run" not in tools[1]  # type: ignore[operator]  # the stored card is left as it is


async def test_a_history_without_course_cards_reads_no_build_and_a_deleted_course_gives_no_run(monkeypatch: pytest.MonkeyPatch) -> None:
    async def gone(_db: Any, **_: Any) -> BuildView:
        raise CourseLibraryError(COURSE_NOT_FOUND)

    monkeypatch.setattr(ccs.course_builder, "get_build", gone)
    plain = [None, {"type": "desmos_graph", "graphId": "g"}]
    assert await ccs.with_runs(None, user_id=uuid.uuid4(), tools=plain) == plain  # type: ignore[arg-type]
    card = ccs.course_card(uuid.uuid4(), run_id=R1, kind="build")
    assert await ccs.with_runs(None, user_id=uuid.uuid4(), tools=[card]) == [{**card, "run": None}]  # type: ignore[arg-type]


async def test_the_notification_of_a_version_gets_its_run_with_where_the_version_stands(monkeypatch: pytest.MonkeyPatch) -> None:
    course = uuid.uuid4()
    revisions = [request(outcome="revised", run_id=R2, number=1, diff="- 课数：7 节变成 6 节。"), request(outcome="unchanged", run_id=R3, unmet=["做不到"])]
    runs = shown(
        [
            RunRecord(run_id=R1, kind="build", result="succeeded"),
            RunRecord(run_id=R2, kind="revise", revision=0, result="succeeded"),
            RunRecord(run_id=R3, kind="revise", revision=1),
        ],
        "review",
        "waiting_user",
        revisions=revisions,
    )

    async def get_build(_db: Any, **_: Any) -> BuildView:
        return view(run_id=R3, kind="revise", runs=runs)

    monkeypatch.setattr(ccs.course_builder, "get_build", get_build)
    ready = ccs.course_event(course, event="ready", run_id=R1)
    assert ready == {"type": "course_event", "courseId": str(course), "event": "ready", "runId": str(R1)}
    tools = [
        ready,
        ccs.course_event(course, event="revised", run_id=R2),
        ccs.course_event(course, event="unchanged", run_id=R3),
        {"type": "course_event", "courseId": str(course), "event": "ready"},  # stored before run ids
    ]
    out = await ccs.with_runs(None, user_id=uuid.uuid4(), tools=tools)  # type: ignore[arg-type]
    assert [(tool["event"], tool["run"] and tool["run"]["version"]) for tool in out] == [  # type: ignore[index]
        ("ready", "superseded"),
        ("revised", "awaiting_confirmation"),
        ("unchanged", None),  # a run that left no new version
        ("ready", None),
    ]
    # The revised version carries what its revision was and changed.
    assert out[1]["run"]["revision"] == {"words": WORDS, "changes": ["课数：7 节变成 6 节。"], "unmet": []}  # type: ignore[index]
    assert out[2]["run"]["result"] == "unchanged" and out[2]["run"]["revision"]["unmet"] == ["做不到"]  # type: ignore[index]


# ---------- the schedule view: placed, previewed, or none ----------


async def schedule_view(monkeypatch: pytest.MonkeyPatch, *, plan: Any, placed: list[Any], preview: Any) -> tuple[Any, list[str]]:
    from services.course_builder import flow

    calls: list[str] = []

    async def course(_db: Any, **_: Any) -> None:
        return None

    async def get_plan(_db: Any, **_: Any) -> Any:
        return plan

    async def placed_lessons(_db: Any, **_: Any) -> list[Any]:
        calls.append("placed")
        return placed

    async def preview_placement(_db: Any, **_: Any) -> Any:
        calls.append("preview")
        return preview

    monkeypatch.setattr(flow, "_course", course)
    monkeypatch.setattr(flow.course_scheduling, "get_plan", get_plan)
    monkeypatch.setattr(flow.course_scheduling, "placed_lessons", placed_lessons)
    monkeypatch.setattr(flow.course_scheduling, "preview_placement", preview_placement)
    result = await flow.get_schedule(None, user_id=uuid.uuid4(), course_id=uuid.uuid4(), today=date(2026, 12, 7))  # type: ignore[arg-type]
    return result, calls


def a_plan(**more: Any) -> SchedulePlan:
    fields: dict[str, Any] = {"course_id": uuid.uuid4(), "user_id": uuid.uuid4(), "study_weekdays": [0, 2], "period": "two_weeks", "deadline": None, "start_date": None, "end_date": None}
    return SchedulePlan(**{**fields, **more})


def a_lesson(day: date, status: str = "todo") -> LessonDate:
    return LessonDate(lesson_id=uuid.uuid4(), number=1, planned_date=day, status=status)  # type: ignore[arg-type]


async def test_before_confirming_the_schedule_is_a_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    lesson = a_lesson(date(2026, 12, 9))
    preview = SchedulePreview(start_date=date(2026, 12, 7), end_date=date(2026, 12, 20), lessons=[lesson])
    result, calls = await schedule_view(monkeypatch, plan=a_plan(), placed=[], preview=preview)
    assert (result.placement, result.period_start, result.period_end, result.lessons) == ("preview", date(2026, 12, 7), date(2026, 12, 20), [lesson])
    assert result.plan is not None and calls == ["preview"]


async def test_once_placed_the_schedule_is_the_real_one(monkeypatch: pytest.MonkeyPatch) -> None:
    lesson = a_lesson(date(2026, 12, 2), "done")
    plan = a_plan(start_date=date(2026, 12, 1), end_date=date(2026, 12, 14))
    result, calls = await schedule_view(monkeypatch, plan=plan, placed=[lesson], preview=None)
    assert (result.placement, result.period_start, result.period_end, result.lessons) == ("placed", date(2026, 12, 1), date(2026, 12, 14), [lesson])
    assert calls == ["placed"]  # nothing is computed for a placed course


async def test_without_a_plan_or_a_syllabus_there_are_no_dates(monkeypatch: pytest.MonkeyPatch) -> None:
    unscheduled, _ = await schedule_view(monkeypatch, plan=None, placed=[], preview=None)
    assert (unscheduled.plan, unscheduled.placement, unscheduled.period_start, unscheduled.lessons) == (None, "none", None, [])
    building, _ = await schedule_view(monkeypatch, plan=a_plan(), placed=[], preview=None)
    assert building.plan is not None and (building.placement, building.period_start, building.period_end, building.lessons) == ("none", None, None, [])
