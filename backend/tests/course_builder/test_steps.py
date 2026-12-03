"""Step table: the doc's 「课程库里有什么 → 走到了哪」 rows from the knowledge map
on (the requirements are settled in the course chat before a build exists),
and the page status cases."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from services.course_builder.steps import STEPS, current_step, page_status
from services.course_builder.types import Facts, RunState

NOTHING = Facts(has_map=False, has_syllabus=False, confirmed=False)


@pytest.mark.parametrize(
    ("facts", "step"),
    [
        (NOTHING, "draw_map"),  # 有问答对，没有知识地图 -> 生成知识地图
        (replace(NOTHING, has_map=True), "arrange_syllabus"),  # 有知识地图，没有课表 -> 排课
        (replace(NOTHING, has_map=True, has_syllabus=True), "review"),  # 有课表，没有确认 -> 过目
        (replace(NOTHING, has_map=True, has_syllabus=True, confirmed=True), "done"),  # 确认了
    ],
)
def test_current_step(facts: Facts, step: str) -> None:
    assert current_step(facts) == step


def test_the_table_is_map_then_syllabus_then_review() -> None:
    """The map goes straight from drawing to the syllabus: no check step in between."""
    assert [step.name for step in STEPS] == ["draw_map", "arrange_syllabus", "review"]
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
        ("draw_map", run("running", lease=timedelta(seconds=30)), ("running", None)),
        ("draw_map", run("running", lease=timedelta(seconds=-1)), ("failed", "stalled")),
        ("draw_map", run("failed", code="ai_output_rejected"), ("failed", "ai_output_rejected")),
        ("draw_map", run("idle"), ("failed", "not_started")),
        ("done", run("idle"), ("done", None)),
    ],
)
def test_page_status(step: str, state: RunState, expected: tuple[str, str | None]) -> None:
    assert page_status(step, state, now=NOW) == expected  # type: ignore[arg-type]
