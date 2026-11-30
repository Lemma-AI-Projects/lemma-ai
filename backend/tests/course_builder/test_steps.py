"""Step table: the doc's 「课程库里有什么 → 走到了哪」 rows, the four
questionnaire cases, and the page status cases."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from services.course_builder.steps import current_step, page_status
from services.course_builder.types import Facts, RunState

NOTHING = Facts(
    has_qa_pairs=False,
    has_map=False,
    has_syllabus=False,
    confirmed=False,
    round1_written=False,
    round1_submitted=False,
    round2_written=False,
    has_map_draft=False,
)
QA = replace(NOTHING, has_qa_pairs=True)


@pytest.mark.parametrize(
    ("facts", "step"),
    [
        # the doc's table
        (NOTHING, "intake"),  # 只有原话 -> 问卷
        (QA, "draw_map"),  # 有问答对，没有知识地图 -> 生成知识地图
        (replace(QA, has_map_draft=True), "cross_check_map"),  # ... 检查地图
        (replace(QA, has_map=True), "arrange_syllabus"),  # 有知识地图，没有课表 -> 排课
        (replace(QA, has_map=True, has_syllabus=True), "review"),  # 有课表，没有确认 -> 过目
        (replace(QA, has_map=True, has_syllabus=True, confirmed=True), "done"),  # 确认了
        # the questionnaire
        (replace(NOTHING, round1_written=True), "answer_round1"),
        (replace(NOTHING, round1_written=True, round1_submitted=True), "followup"),
        (replace(NOTHING, round1_written=True, round1_submitted=True, round2_written=True), "answer_round2"),
        # round 1 with no question is submitted when written
        (replace(NOTHING, round1_written=True, round1_submitted=True), "followup"),
        # the questionnaire stays after its pairs are handed over
        (replace(QA, round1_written=True, round1_submitted=True, round2_written=True), "draw_map"),
        (
            replace(QA, round1_written=True, round1_submitted=True, round2_written=True, has_map=True, has_syllabus=True),
            "review",
        ),
    ],
)
def test_current_step(facts: Facts, step: str) -> None:
    assert current_step(facts) == step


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
        ("answer_round1", run("idle"), ("waiting_user", None)),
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
