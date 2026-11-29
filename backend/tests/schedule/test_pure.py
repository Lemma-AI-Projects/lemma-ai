"""The schedule book's decisions and the rules layer's derived values."""

import math
from datetime import UTC, date, datetime, timedelta

from services.schedule import NewTask, SourceRef, TaskMove
from services.schedule.derived import (
    daily_load,
    overdue_sources,
    sources_in_placement_order,
    task_status,
)
from services.schedule.ledger_decisions import (
    Existing,
    move_refusal,
    placement,
    progress_to_store,
    valid_progress,
    withdrawal,
)
from services.schedule.ordering import order_violations
from services.schedule.types import OrderKey
from tests.schedule.samples import tasks

D = date(2026, 11, 30)


def key(ref: str, seq: int | None, offset: int) -> OrderKey:
    return OrderKey(item_ref=ref, sequence=seq, planned_date=D + timedelta(days=offset))


def new(ref: str, seq: int | None, offset: int) -> NewTask:
    return NewTask(item_ref=ref, title=ref, weight=2, sequence=seq, planned_date=D + timedelta(days=offset))


def test_order_violations() -> None:
    assert order_violations([key("a", 1, 0), key("b", 2, 0), key("c", 3, 4)]) == []
    assert order_violations([key("a", 1, 3), key("b", 2, 1), key("c", 3, 2)]) == [("a", "b"), ("a", "c")]
    assert order_violations([key("a", None, 9), key("b", 2, 1)]) == []


def test_placement_skips_known_items_and_batch_duplicates() -> None:
    existing = [Existing(key=key("a", 1, 0), completed=True)]
    to_insert, refuse = placement(existing, [new("a", 1, 0), new("b", 2, 1), new("b", 2, 5), new("c", 3, 2)])
    assert [t.item_ref for t in to_insert] == ["b", "c"] and to_insert[0].planned_date == D + timedelta(days=1)
    assert refuse is None


def test_placement_refuses_out_of_order_batch() -> None:
    existing = [Existing(key=key("a", 1, 5), completed=False)]
    assert placement(existing, [new("b", 2, 1)])[1] == "task_order_violation"
    # A finished lesson on a later day takes no part in the comparison.
    existing = [Existing(key=key("a", 1, 5), completed=True)]
    assert placement(existing, [new("b", 2, 1)])[1] is None


def test_move_refusals() -> None:
    existing = [
        Existing(key=key("a", 1, 0), completed=True),
        Existing(key=key("b", 2, 1), completed=False),
        Existing(key=key("c", 3, 2), completed=False),
    ]
    assert move_refusal(existing, [TaskMove(item_ref="x", planned_date=D)]) == "task_not_found"
    assert move_refusal(existing, [TaskMove(item_ref="a", planned_date=D)]) == "task_completed"
    assert move_refusal(existing, [TaskMove(item_ref="b", planned_date=D + timedelta(days=3))]) == "task_order_violation"
    both = [TaskMove(item_ref="b", planned_date=D + timedelta(days=3)), TaskMove(item_ref="c", planned_date=D + timedelta(days=4))]
    assert move_refusal(existing, both) is None


def test_withdrawal() -> None:
    existing = [Existing(key=key("a", 1, 0), completed=True), Existing(key=key("b", 2, 1), completed=False)]
    assert withdrawal(existing, None) == (["b"], None)
    assert withdrawal(existing, ["a", "b"]) == ([], "task_completed")
    assert withdrawal(existing, ["b", "gone", "b"]) == (["b"], None)


def test_progress() -> None:
    assert valid_progress(0) and valid_progress(1) and valid_progress(0.5)
    assert not valid_progress(-0.1) and not valid_progress(1.01) and not valid_progress(math.nan)
    assert progress_to_store(current=0, completed=False, reported=0.5) == 0.5
    assert progress_to_store(current=0.5, completed=False, reported=0.5) is None
    assert progress_to_store(current=0.5, completed=False, reported=0.2) is None
    assert progress_to_store(current=1, completed=True, reported=1) is None


def test_status_and_load() -> None:
    assert task_status(D, None, today=D) == "todo"
    assert task_status(D, None, today=D + timedelta(days=1)) == "overdue"
    assert task_status(D, datetime.now(UTC), today=D + timedelta(days=9)) == "done"
    sample = tasks("tasks_start")
    half = [t.model_copy(update={"progress": 0.5}) if t.item_ref == "物理-1" else t for t in sample]
    assert daily_load(half, start=D, end=D)[0].load == 1
    physics = sample[0].source
    assert daily_load(sample, start=D + timedelta(days=1), end=D + timedelta(days=1), exclude_source=physics)[0].load == 3
    assert [d.load for d in daily_load(sample, start=D, end=D + timedelta(days=1), exclude_source=sample[-1].source)] == [2, 0]


def test_source_order() -> None:
    a, b = SourceRef(kind="course", id="a"), SourceRef(kind="course", id="b")
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    first = {a: t0 + timedelta(minutes=5), b: t0}
    assert sources_in_placement_order([a, b, a], first) == [b, a]
    overdue_task = tasks("tasks_start")[0].model_copy(update={"source": a})
    assert overdue_sources([overdue_task], first, today=D + timedelta(days=1)) == [a]
    assert overdue_sources([overdue_task], first, today=D) == []
