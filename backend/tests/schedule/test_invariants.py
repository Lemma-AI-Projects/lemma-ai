"""The schedule system's seven invariants (永远成立的七条), one test each.

Code-kept parts on the pure decisions, database-kept parts on the model
metadata (no connection). scripts/smoke_schedule.py walks the same numbers
against the real database; invariant 7 (progress follows the source) only
gets its pure part here — the daily reconcile runs in the smoke.
"""

from datetime import date, timedelta

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint

from models.schedule_overdue_record import ScheduleOverdueRecord
from models.schedule_task import ScheduleTask
from services.schedule import NewTask, TaskMove
from services.schedule.ledger_decisions import (
    Existing,
    move_refusal,
    placement,
    progress_to_store,
    withdrawal,
)
from services.schedule.types import OrderKey

D = date(2026, 11, 30)


def _key(ref: str, seq: int, offset: int) -> OrderKey:
    return OrderKey(item_ref=ref, sequence=seq, planned_date=D + timedelta(days=offset))


def _new(ref: str, seq: int, offset: int) -> NewTask:
    return NewTask(item_ref=ref, title=ref, weight=1, sequence=seq, planned_date=D + timedelta(days=offset))


def _checks() -> set[str]:
    return {str(c.sqltext) for c in ScheduleTask.__table__.constraints if isinstance(c, CheckConstraint)}


def test_1_one_task_per_item_of_a_source() -> None:
    to_insert, _ = placement([Existing(key=_key("a", 1, 0), completed=False)], [_new("a", 1, 3), _new("b", 2, 4), _new("b", 2, 5)])
    assert [t.item_ref for t in to_insert] == ["b"]
    uniques = {
        tuple(col.name for col in c.columns)
        for c in ScheduleTask.__table__.constraints
        if isinstance(c, UniqueConstraint)
    }
    assert ("source_kind", "source_id", "item_ref") in uniques


def test_2_completed_tasks_never_move_leave_or_roll_back() -> None:
    done = [Existing(key=_key("a", 1, 0), completed=True)]
    assert move_refusal(done, [TaskMove(item_ref="a", planned_date=D)]) == "task_completed"
    assert withdrawal(done, ["a"]) == ([], "task_completed")
    assert withdrawal(done, None) == ([], None)
    assert progress_to_store(current=1, completed=True, reported=0.2) is None
    assert "(completed_at is not null) = (progress >= 1)" in _checks()
    assert "progress >= 0 and progress <= 1" in _checks()


def test_3_only_the_placing_source_changes_its_tasks() -> None:
    # Actions read the source's own tasks only; anything else is "not found".
    mine = [Existing(key=_key("a", 1, 0), completed=False)]
    assert move_refusal(mine, [TaskMove(item_ref="someone-elses", planned_date=D)]) == "task_not_found"
    assert withdrawal(mine, ["someone-elses"]) == ([], None)
    columns = set(ScheduleTask.__table__.c.keys())
    assert {"source_kind", "source_id", "item_ref"} <= columns
    # The schedule does not know its sources: no FK besides the owner.
    targets = {
        c.elements[0].target_fullname.split(".")[0]
        for c in ScheduleTask.__table__.constraints
        if isinstance(c, ForeignKeyConstraint)
    }
    assert targets == {"profiles"}


def test_4_unfinished_order_never_inverts() -> None:
    existing = [Existing(key=_key("a", 1, 2), completed=False), Existing(key=_key("b", 2, 3), completed=False)]
    assert placement(existing, [_new("c", 3, 1)])[1] == "task_order_violation"
    assert move_refusal(existing, [TaskMove(item_ref="a", planned_date=D + timedelta(days=4))]) == "task_order_violation"
    early_done = [Existing(key=_key("a", 1, 9), completed=True), Existing(key=_key("b", 2, 3), completed=False)]
    assert move_refusal(early_done, [TaskMove(item_ref="b", planned_date=D)]) is None


def test_5_repeating_changes_nothing() -> None:
    existing: list[Existing] = []
    first, _ = placement(existing, [_new("a", 1, 0)])
    existing = [Existing(key=_key(t.item_ref, t.sequence or 0, 0), completed=False) for t in first]
    again, refuse = placement(existing, [_new("a", 1, 0)])
    assert again == [] and refuse is None
    assert progress_to_store(current=0.5, completed=False, reported=0.5) is None
    # Same-day overdue processing is stopped by the per-user record.
    assert [c.name for c in ScheduleOverdueRecord.__table__.primary_key.columns] == ["user_id"]


def test_6_nothing_derived_is_stored() -> None:
    columns = set(ScheduleTask.__table__.c.keys()) | set(ScheduleOverdueRecord.__table__.c.keys())
    assert columns.isdisjoint({"status", "load", "is_overdue", "today", "course_id", "lesson_id"})


def test_7_progress_follows_the_source() -> None:
    # A larger report from the source always wins; a smaller one never rolls back.
    assert progress_to_store(current=0.0, completed=False, reported=1.0) == 1.0
    assert progress_to_store(current=0.7, completed=False, reported=0.3) is None
