"""Step table: the doc's 「课程库里有什么 → 走到了哪」 rows from the knowledge map
on (the requirements are settled in the course chat before a build exists),
a revision request not dealt with yet, the page status cases, and when a
run owes its closing turn."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from services.course_builder.steps import STEPS, closing_owed, current_step, owed_closing_code, page_status
from services.course_builder.types import Facts, RunState

NOTHING = Facts(has_map=False, has_syllabus=False, confirmed=False)
BUILT = replace(NOTHING, has_map=True, has_syllabus=True)


@pytest.mark.parametrize(
    ("facts", "step"),
    [
        (NOTHING, "draw_map"),  # 有问答对，没有知识地图 -> 生成知识地图
        (replace(NOTHING, has_map=True), "arrange_syllabus"),  # 有知识地图，没有课表 -> 排课
        (BUILT, "review"),  # 有课表，没有确认 -> 过目
        (replace(BUILT, pending_revision=True), "revise"),  # 有没处理完的修改意见 -> 按意见修改
        (replace(BUILT, confirmed=True), "done"),  # 确认了
    ],
)
def test_current_step(facts: Facts, step: str) -> None:
    assert current_step(facts) == step


def test_the_table_is_map_then_syllabus_then_revise_then_review() -> None:
    """The map goes straight from drawing to the syllabus: no check step in between."""
    assert [step.name for step in STEPS] == ["draw_map", "arrange_syllabus", "revise", "review"]
    assert current_step(replace(NOTHING, has_map=True)) == "arrange_syllabus"


NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def run(status: str, *, lease: timedelta | None = None, code: str | None = None) -> RunState:
    return RunState(
        status=status,  # type: ignore[arg-type]
        run_id=uuid.uuid4() if status != "idle" else None,
        lease_until=NOW + lease if lease is not None else None,
        error_code=code,
        error_problems=[],
    )


@pytest.mark.parametrize(
    ("step", "state", "expected"),
    [
        ("review", run("idle"), ("waiting_user", None)),
        ("review", run("failed", code="ai_timeout"), ("waiting_user", None)),
        # The closing turn is still being written.
        ("review", run("running", lease=timedelta(seconds=30)), ("running", None)),
        ("review", run("running", lease=timedelta(seconds=-1)), ("waiting_user", None)),
        ("draw_map", run("running", lease=timedelta(seconds=30)), ("running", None)),
        ("draw_map", run("running", lease=timedelta(seconds=-1)), ("failed", "stalled")),
        ("draw_map", run("failed", code="ai_output_rejected"), ("failed", "ai_output_rejected")),
        ("draw_map", run("idle"), ("failed", "not_started")),
        ("revise", run("running", lease=timedelta(seconds=30)), ("running", None)),
        ("revise", run("failed", code="ai_timeout"), ("failed", "ai_timeout")),
        ("done", run("idle"), ("done", None)),
    ],
)
def test_page_status(step: str, state: RunState, expected: tuple[str, str | None]) -> None:
    assert page_status(step, state, now=NOW) == expected  # type: ignore[arg-type]


def owed(step: str, state: RunState, *, closed: bool = False, conversation: bool = True) -> bool:
    return closing_owed(
        step,  # type: ignore[arg-type]
        state,
        closed_run_id=state.run_id if closed else None,
        has_conversation=conversation,
        now=NOW,
    )


def test_when_a_run_owes_its_closing_turn() -> None:
    failed = run("failed", code="ai_timeout")
    assert owed("draw_map", failed)  # failed without a closing
    assert not owed("draw_map", failed, closed=True)  # its closing is written
    assert owed("draw_map", run("running", lease=timedelta(seconds=-1)))  # past its lease
    assert owed("review", run("running", lease=timedelta(seconds=-1)))  # died before the closing
    assert not owed("review", run("running", lease=timedelta(seconds=30)))  # within the lease
    assert not owed("review", run("idle"))  # ended normally
    assert not owed("draw_map", failed, conversation=False)  # no conversation, no closing
    assert not owed("done", failed)


def test_why_the_owing_run_ended() -> None:
    assert owed_closing_code(run("failed", code="enqueue_failed"), now=NOW) == "enqueue_failed"
    assert owed_closing_code(run("running", lease=timedelta(seconds=-1)), now=NOW) == "stalled"
    assert owed_closing_code(run("idle"), now=NOW) is None
