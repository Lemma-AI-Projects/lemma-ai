"""Review-queue tests — the time dimension, held to the same discipline.

The two claims that matter most are cases 2 and 6:

  * case 2  being overdue marks an item for re-check and does **not** touch its
            value. If this fails, the product has silently invented a forgetting
            curve and will accuse learners of forgetting what they still know.
  * case 6  an item inferred from the prerequisite order is reported as
            unschedulable rather than dropped or given a fabricated date. If this
            fails, the queue looks complete while hiding items it never scheduled.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ai.knowledge import Edge, Evidence, Item, StateValue, Verdict, derive_state
from ai.knowledge_review import (
    DEFAULT_DIFFICULTY,
    MAX_REVIEW_PER_DAY,
    REVIEW_INTERVAL_DAYS,
    build_review_queue,
    interval_for,
)

NOW = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)

ITEMS = [Item(id="a", label="A"), Item(id="b", label="B"), Item(id="c", label="C")]
CHAIN = [
    Edge(prerequisite_id="a", dependent_id="b"),
    Edge(prerequisite_id="b", dependent_id="c"),
]


def correct(item: str, *, days_ago: float = 0.0) -> Evidence:
    return Evidence(
        item_id=item,
        verdict=Verdict.CORRECT,
        created_at=NOW - timedelta(days=days_ago),
    )


def queue_of(evidence, items=ITEMS, edges=CHAIN, **kw):
    state = derive_state(items, edges, evidence)
    return build_review_queue(state, items, edges, NOW, **kw)


# --- 1 · the interval ladder is one tuple, and it escalates ------------------


def test_interval_escalates_with_evidence_and_then_clamps():
    assert interval_for(1) == REVIEW_INTERVAL_DAYS[0]
    assert interval_for(2) == REVIEW_INTERVAL_DAYS[1]
    assert interval_for(9) == REVIEW_INTERVAL_DAYS[2]


# --- 2 · overdue is a flag, never a downgrade -------------------------------


def test_overdue_item_is_queued_and_its_value_is_untouched():
    evidence = [correct("a", days_ago=30)]
    state = derive_state(ITEMS, CHAIN, evidence)
    queue = build_review_queue(state, ITEMS, CHAIN, NOW)

    assert [row.item_id for row in queue.items] == ["a"]
    # The whole point: stale, and still mastered.
    assert state.value("a") is StateValue.MASTERED


def test_a_fresh_item_is_not_due():
    queue = queue_of([correct("a", days_ago=1)])
    assert queue.items == []
    assert queue.due_total == 0


# --- 3 · the interval depends on how much evidence there is -----------------


def test_twenty_days_is_overdue_for_one_record_and_not_for_two():
    one = queue_of([correct("a", days_ago=20)])
    assert [row.item_id for row in one.items] == ["a"]

    two = queue_of([correct("a", days_ago=25), correct("a", days_ago=20)])
    # 25 and 20 days old, but two confirmations earn the 30-day interval.
    assert two.items == []


# --- 4 · priority: overdue × dependents × difficulty ------------------------


def test_a_prerequisite_outranks_an_isolated_item_with_the_same_age():
    items = [Item(id="root", label="root"), Item(id="leaf", label="leaf"), Item(id="island", label="island")]
    edges = [Edge(prerequisite_id="root", dependent_id="leaf")]
    evidence = [correct("root", days_ago=20), correct("island", days_ago=20)]
    queue = queue_of(evidence, items=items, edges=edges)
    assert [row.item_id for row in queue.items] == ["root", "island"]
    assert queue.items[0].score > queue.items[1].score


def test_difficulty_lookup_multiplies_the_score_and_is_reported():
    plain = queue_of([correct("a", days_ago=20)])
    hard = queue_of([correct("a", days_ago=20)], difficulty={"a": 2.0})
    assert hard.items[0].score == plain.items[0].score * 2
    assert hard.items[0].difficulty == 2.0
    assert any("难度系数" in reason for reason in hard.items[0].reasons)


def test_neutral_difficulty_is_not_mentioned():
    queue = queue_of([correct("a", days_ago=20)])
    assert queue.items[0].difficulty == DEFAULT_DIFFICULTY
    assert not any("难度系数" in reason for reason in queue.items[0].reasons)


# --- 5 · the daily cap defers, it does not hide -----------------------------


def test_queue_is_capped_and_the_remainder_is_counted():
    items = [Item(id=f"i{n}", label=f"item {n:02d}") for n in range(12)]
    evidence = [correct(item.id, days_ago=30) for item in items]
    queue = queue_of(evidence, items=items, edges=[])
    assert len(queue.items) == MAX_REVIEW_PER_DAY
    assert queue.deferred == 12 - MAX_REVIEW_PER_DAY
    assert queue.due_total == 12


def test_cap_is_a_parameter_not_a_constant_of_the_universe():
    items = [Item(id=f"i{n}", label=f"item {n:02d}") for n in range(5)]
    evidence = [correct(item.id, days_ago=30) for item in items]
    queue = queue_of(evidence, items=items, edges=[], per_day=2)
    assert len(queue.items) == 2
    assert queue.deferred == 3


# --- 6 · what cannot be scheduled is said out loud --------------------------


def test_inferred_mastery_without_a_clock_is_unschedulable_not_dropped():
    # Only `c` is answered; `a` and `b` are inferred from the order, so nobody
    # ever confirmed them and they have no date to be due from.
    queue = queue_of([correct("c", days_ago=40)])
    assert [row.item_id for row in queue.items] == ["c"]
    assert {row.item_id for row in queue.unschedulable} == {"a", "b"}
    assert all("无法排期" in row.reason for row in queue.unschedulable)


def test_learning_targets_are_counted_separately_from_review():
    # `a` failed: it belongs to "to learn". `b` and `c` follow from the negative
    # rule and are not mastered either. None of them is a review candidate.
    queue = queue_of([Evidence(item_id="a", verdict=Verdict.INCORRECT, created_at=NOW)])
    assert queue.items == []
    assert queue.not_mastered == 3
    assert queue.unassessed == 0


# --- 7 · determinism -------------------------------------------------------


def test_order_is_independent_of_input_order():
    items = [Item(id="p", label="p"), Item(id="q", label="q")]
    first = queue_of([correct("p", days_ago=20), correct("q", days_ago=20)], items=items, edges=[])
    second = queue_of([correct("q", days_ago=20), correct("p", days_ago=20)], items=items, edges=[])
    assert [row.item_id for row in first.items] == [row.item_id for row in second.items]


def test_every_reason_is_a_count_or_a_date():
    queue = queue_of([correct("a", days_ago=40), correct("a", days_ago=35)])
    for reason in queue.items[0].reasons:
        # No percentage anywhere: there is no calibrated number to show.
        assert "%" not in reason
