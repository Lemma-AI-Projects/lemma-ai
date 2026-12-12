"""Audit / replay tests — the P0 gate, held to the same standard as the state.

`test_state.py` checks that the derivation is honest. These check that the
*measurement* of it is: that a record which cannot count is reported as not
counting, that a duplicated step is caught rather than averaged in, that an age
is an age, and that the replay baseline refuses to flatter itself.

Case 12 is the one that matters most. If it fails, the report can say a learner
"已掌握" while no record supports it — which is the failure the whole design is
written against.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from ai.knowledge import Edge, Evidence, Item, Tier, Verdict
from ai.knowledge_audit import (
    DUPLICATE_WINDOW,
    AuditRecord,
    SnapshotError,
    audit,
    audit_evidence,
    parse_snapshot,
    replay_baseline,
    wilson_interval,
)

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)

ITEMS = [Item(id="a", label="A"), Item(id="b", label="B"), Item(id="c", label="C")]
CHAIN = [Edge(prerequisite_id="a", dependent_id="b"), Edge(prerequisite_id="b", dependent_id="c")]


def rec(item: str, verdict=Verdict.CORRECT, *, days_ago: float = 0.0, **kw) -> AuditRecord:
    return AuditRecord(
        evidence=Evidence(
            item_id=item,
            verdict=verdict,
            created_at=NOW - timedelta(days=days_ago),
            **kw,
        )
    )


def report(records, items=ITEMS, edges=CHAIN, **kw):
    return audit(items, edges, records, space="t", now=NOW, **kw)


# --- 1 · an empty space is not a broken one ----------------------------------


def test_empty_scope_reports_zeros_and_no_fake_truth():
    r = report([])
    assert r.evidence.total == 0
    assert r.coverage.observed == 0
    assert r.coverage.unassessed == 3
    assert r.coverage.coverage == 0.0
    assert r.staleness.days_p50 is None
    assert r.replay.events == 0
    assert r.replay.accuracy is None
    # The headline must still print, and must not invent a percentage.
    assert any("未测 3 项" in line for line in r.headline())


# --- 2 · records that are written but cannot count are counted as such -------


def test_inert_evidence_is_split_by_cause():
    records = [
        rec("a", tier=Tier.C),  # behaviour only
        rec("a", hint_used=True),  # correct, but aided
        AuditRecord(Evidence(item_id="a", verdict=Verdict.NO_VERDICT, created_at=NOW)),
        rec("a"),  # the only one that counts
    ]
    profile = audit_evidence(records, ITEMS)
    assert profile.total == 4
    assert profile.admissible == 1
    assert profile.inert_behaviour == 1
    assert profile.inert_hint_success == 1
    assert profile.inert_no_verdict == 1


def test_tier_b_without_reason_is_refused_not_merely_inert():
    profile = audit_evidence([rec("a", tier=Tier.B)], ITEMS)
    assert profile.refused_tier_b_no_reason == 1
    assert profile.admissible == 0


def test_tier_b_with_reason_still_needs_two_records():
    one = audit_evidence([rec("a", tier=Tier.B, reasoning="对")], ITEMS)
    assert one.admissible == 1
    # Admissible, and invisible to the derivation: that asymmetry is the finding.
    assert one.rubric_starved_items == 1
    two = audit_evidence(
        [rec("a", tier=Tier.B, reasoning="对"), rec("a", tier=Tier.B, reasoning="也对")], ITEMS
    )
    assert two.rubric_starved_items == 0


def test_evidence_on_an_item_outside_the_structure_is_reported_separately():
    profile = audit_evidence([rec("a"), rec("gone")], ITEMS)
    assert profile.off_item == 1
    assert profile.admissible == 1


# --- 3 · duplication is a fact about rows, not about mastery -----------------


def test_same_source_twice_is_a_duplicate():
    records = [
        AuditRecord(Evidence(item_id="a", verdict=Verdict.CORRECT, created_at=NOW), "message:1"),
        AuditRecord(Evidence(item_id="a", verdict=Verdict.CORRECT, created_at=NOW), "message:1"),
    ]
    profile = audit_evidence(records, ITEMS)
    assert profile.duplicate_ref == 1


def test_same_moment_without_a_source_is_a_burst():
    records = [
        AuditRecord(Evidence(item_id="a", verdict=Verdict.CORRECT, created_at=NOW)),
        AuditRecord(
            Evidence(item_id="a", verdict=Verdict.CORRECT, created_at=NOW + timedelta(seconds=30))
        ),
    ]
    assert audit_evidence(records, ITEMS).duplicate_burst == 1


def test_two_distinct_sources_inside_the_window_are_two_interactions():
    records = [
        AuditRecord(Evidence(item_id="a", verdict=Verdict.CORRECT, created_at=NOW), "message:1"),
        AuditRecord(
            Evidence(item_id="a", verdict=Verdict.CORRECT, created_at=NOW + timedelta(seconds=30)),
            "observation:2",
        ),
    ]
    assert audit_evidence(records, ITEMS).duplicate_burst == 0


def test_duplicate_burst_respects_its_window():
    gap = DUPLICATE_WINDOW + timedelta(seconds=1)
    records = [
        AuditRecord(Evidence(item_id="a", verdict=Verdict.CORRECT, created_at=NOW)),
        AuditRecord(Evidence(item_id="a", verdict=Verdict.CORRECT, created_at=NOW + gap)),
    ]
    assert audit_evidence(records, ITEMS).duplicate_burst == 0


# --- 4 · coverage separates "observed" from "inferred" ----------------------


def test_chain_mastery_infers_the_prerequisites_without_records():
    # Only the dependent of the whole chain is answered; a and b follow from it.
    r = report([rec("c")])
    assert r.coverage.observed == 1
    assert r.coverage.inferred == 2
    assert r.coverage.inferred_without_records == 2
    assert r.coverage.unassessed == 0


def test_negative_evidence_up_the_chain_leaves_dependents_unmeasured():
    r = report([rec("a", Verdict.INCORRECT)])
    assert r.coverage.observed == 1
    # b and c are pulled down by the negative closure, so they are not "unassessed"
    # but they are also not learned — they land in the inferred bucket.
    assert r.structure.violations == 0
    assert r.coverage.assessed == 3


def test_evidence_that_never_counts_leaves_the_item_unassessed_and_says_so():
    r = report([rec("a", hint_used=True)])
    assert r.coverage.unassessed == 3
    assert r.coverage.unassessed_with_evidence == 1
    assert any("有证据却仍是未测" in line for line in r.findings)


def test_records_per_item_distribution():
    r = report([rec("a"), rec("a"), rec("a"), rec("b")])
    assert r.coverage.records_max == 3
    assert r.coverage.records_three_plus == 1
    assert r.coverage.records_zero == 1
    assert r.coverage.records_p50 is not None


# --- 5 · age is age ---------------------------------------------------------


def test_staleness_counts_days_and_flags_the_ninety_day_rule():
    r = report([rec("a", days_ago=120)])
    assert r.staleness.confirmed == 1
    assert r.staleness.days_max == 120
    assert r.staleness.stale == 1
    assert any("复测队列" in line for line in r.findings)


def test_inferred_conclusions_have_no_clock_and_are_not_given_one():
    r = report([rec("c")])
    assert r.staleness.inferred_without_clock == 2
    assert r.staleness.confirmed == 1


def test_a_fresh_record_is_not_stale():
    assert report([rec("a", days_ago=1)]).staleness.stale == 0


# --- 6 · the replay baseline cannot be flattered ----------------------------


def test_replay_predicts_the_next_event_from_strictly_prior_evidence():
    # First event on `a`: nothing known yet, so it must abstain. Second: the
    # first record is prior, `a` is mastered, so a correct answer is predicted.
    records = [rec("a", days_ago=2), rec("a", days_ago=1)]
    replay = replay_baseline(ITEMS, CHAIN, records)
    assert replay.events == 2
    assert replay.abstained == 1
    assert replay.evaluated == 1
    assert replay.hits == 1


def test_no_verdict_rows_are_not_events():
    records = [AuditRecord(Evidence(item_id="a", verdict=Verdict.NO_VERDICT, created_at=NOW))]
    assert replay_baseline(ITEMS, CHAIN, records).events == 0


def test_abstention_is_scored_at_prevalence_not_for_free():
    # `a` gets two successes, so its second event is predictable; `b`'s event
    # arrives while `b` is still unassessed (a mastered prerequisite does not
    # imply the dependent), so it must abstain. Abstention is then scored at the
    # prevalence rather than dropped, which is why the two Briers differ.
    records = [rec("a", days_ago=2), rec("a", days_ago=1), rec("b", Verdict.INCORRECT, days_ago=0)]
    replay = replay_baseline(ITEMS, CHAIN, records)
    assert replay.events == 3
    assert replay.evaluated == 1
    assert replay.abstained == 2
    assert replay.brier_evaluated == 0.0
    assert replay.brier_all > replay.brier_evaluated


def test_auc_is_none_when_only_one_outcome_exists():
    replay = replay_baseline(ITEMS, CHAIN, [rec("a"), rec("a", days_ago=1)])
    assert replay.auc_all is None


def test_replay_refuses_instead_of_sampling_a_prefix():
    records = [rec("a", days_ago=10 - i) for i in range(6)]
    replay = replay_baseline(ITEMS, CHAIN, records, limit=5)
    assert replay.skipped == 6
    assert replay.evaluated == 0
    assert replay.skipped_reason == "more_than_5_events"


def test_replay_is_invariant_under_input_order():
    """The prefix is chosen by **time**, not by position.

    A report that changed when the same rows were handed over shuffled would be
    measuring its input, not the learner — and a snapshot taken in a different
    order would stop reproducing the number next to it.
    """
    records = [
        rec("a", days_ago=6),
        rec("b", Verdict.INCORRECT, days_ago=5),
        rec("a", Verdict.INCORRECT, days_ago=3),
        rec("a", days_ago=2),
        rec("b", days_ago=1),
    ]
    forward = replay_baseline(ITEMS, CHAIN, records)
    backward = replay_baseline(ITEMS, CHAIN, list(reversed(records)))
    for field_name in ("events", "evaluated", "abstained", "hits", "base_rate", "brier_all"):
        assert getattr(forward, field_name) == getattr(backward, field_name), field_name


def test_an_undated_row_is_measured_but_never_predicted_from_the_future():
    records = [
        AuditRecord(Evidence(item_id="a", verdict=Verdict.CORRECT, created_at=None)),
        rec("a", days_ago=1),
    ]
    replay = replay_baseline(ITEMS, CHAIN, records)
    # Both are events; the undated one sorts last, so it is the one predicted.
    assert replay.events == 2
    assert replay.evaluated == 1


# --- 7 · invariants ---------------------------------------------------------


def test_state_is_deterministic_and_a_lower_set():
    r = report([rec("c"), rec("a"), rec("b", Verdict.INCORRECT)])
    assert r.invariants.deterministic
    assert r.invariants.lower_set


def test_no_observed_conclusion_without_its_own_record():
    r = report([rec("c")])
    assert r.invariants.orphan_observed == 0


def test_dropping_all_of_an_items_records_moves_it():
    r = report([rec("a"), rec("a"), rec("b")])
    assert r.invariants.drop_all_insensitive == 0


def test_sensitivity_is_a_share_of_records_not_a_verdict():
    r = report([rec("a"), rec("a")])
    assert 0.0 <= r.invariants.sensitivity_share <= 1.0
    assert r.invariants.record_total == 2


# --- 8 · the report holds together -----------------------------------------


def test_headline_answers_the_gate_for_every_scope_shape():
    for records in ([], [rec("a")], [rec("a"), rec("b", Verdict.INCORRECT, days_ago=200)]):
        lines = report(records).headline()
        assert lines and all(isinstance(line, str) and line for line in lines)
        assert any("覆盖" in line for line in lines)
        assert any("陈旧" in line for line in lines)


# --- 10 · slices: the numbers one accuracy cannot carry ---------------------


def test_wilson_interval_is_a_range_and_shrinks_with_n():
    small = wilson_interval(1, 3)
    large = wilson_interval(100, 300)
    assert small is not None and large is not None
    assert 0.0 <= small[0] < 1 / 3 < small[1] <= 1.0
    assert (large[1] - large[0]) < (small[1] - small[0])
    assert wilson_interval(0, 0) is None


def test_every_slice_exists_even_when_empty():
    replay = replay_baseline(ITEMS, CHAIN, [])
    assert set(replay.slices) == {
        "all",
        "cold_start",
        "sparse",
        "abstained",
        "mastered",
        "not_mastered",
        "outer_fringe",
    }
    assert replay.fringe_contrast is None


def test_cold_start_is_the_first_event_of_each_item_and_it_abstains():
    records = [rec("a", days_ago=3), rec("a", days_ago=2), rec("c", days_ago=1)]
    replay = replay_baseline(ITEMS, CHAIN, records)
    cold = replay.slices["cold_start"]
    assert cold.events == 2  # a's first, c's first
    assert cold.abstained == 2  # nothing was known about either yet
    # The cold-start number is a *success rate*, because accuracy is undefined
    # exactly where the state refuses to speak.
    assert cold.successes == 2
    assert cold.success_rate == 1.0


def test_sparse_slice_is_events_with_exactly_one_counting_record_behind_them():
    records = [rec("a", days_ago=3), rec("a", days_ago=2), rec("c", days_ago=1)]
    sparse = replay_baseline(ITEMS, CHAIN, records).slices["sparse"]
    assert sparse.events == 1  # a's second event: one prior success, nothing else
    assert sparse.accuracy == 1.0


def test_outer_fringe_slice_counts_only_items_that_were_ready_then():
    records = [rec("a", days_ago=3), rec("a", days_ago=2), rec("c", days_ago=1)]
    fringe = replay_baseline(ITEMS, CHAIN, records).slices["outer_fringe"]
    # Only `a`'s first event happened while `a` was ready and untested; by `c`'s
    # event its prerequisite chain was not satisfied.
    assert fringe.events == 1


def test_accessors_divide_the_same_events_into_the_two_directions():
    records = [rec("a", days_ago=5), rec("a", days_ago=4), rec("b", Verdict.INCORRECT, days_ago=3)]
    replay = replay_baseline(ITEMS, CHAIN, records)
    assert replay.slices["all"].events == replay.events
    assert replay.slices["mastered"].events == 1
    assert replay.slices["not_mastered"].events == 0
    assert replay.slices["abstained"].events == 2


def test_headline_states_the_cold_start_prior_with_an_interval():
    lines = report([rec("a", days_ago=3), rec("c", days_ago=1)]).headline()
    cold_lines = [line for line in lines if "冷启动" in line]
    assert cold_lines and "n=2" in cold_lines[0] and "区间" in cold_lines[0]


def test_every_item_gets_a_line_with_its_count_and_its_age():
    r = report([rec("a", days_ago=10)])
    by_id = {line.item_id: line for line in r.items}
    assert set(by_id) == {"a", "b", "c"}
    assert by_id["a"].value == "mastered"
    assert by_id["a"].evidence_count == 1
    assert round(by_id["a"].days_since_confirmed) == 10
    # Knowing a prerequisite does NOT imply knowing its dependent — `b` stays
    # unassessed, and its line says so instead of guessing.
    assert by_id["b"].value == "unassessed"
    assert by_id["b"].origin is None


def test_an_inferred_line_carries_a_value_but_no_clock():
    r = report([rec("c", days_ago=3)])
    by_id = {line.item_id: line for line in r.items}
    assert by_id["a"].origin == "inferred"
    assert by_id["a"].value == "mastered"
    assert by_id["a"].evidence_count == 0
    # No record ever confirmed the prerequisite, so there is no date to report.
    assert by_id["a"].days_since_confirmed is None
    assert by_id["c"].origin == "observed"


def test_report_to_dict_is_json_ready():
    payload = report([rec("a")]).to_dict()
    assert payload["derived"]["coverageRatio"] is not None
    assert isinstance(payload["items"], list)
    json.dumps(payload, default=str)  # must not raise


# --- 9 · snapshots: the offline path must refuse, not guess -----------------


def snapshot_payload(**overrides):
    payload = {
        "space": "demo",
        "items": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}],
        "edges": [{"prerequisite_id": "a", "dependent_id": "b"}],
        "evidence": [
            {
                "item_id": "a",
                "verdict": "correct",
                "tier": "A",
                "created_at": "2026-12-01T00:00:00+00:00",
                "ref": "decision:1",
            }
        ],
    }
    payload.update(overrides)
    return payload


def test_snapshot_round_trips_into_the_same_report():
    items, edges, records, space = parse_snapshot(snapshot_payload())
    assert space == "demo"
    assert [item.id for item in items] == ["a", "b"]
    assert records[0].ref_key == "decision:1"
    r = audit(items, edges, records, now=NOW)
    assert r.coverage.observed == 1
    assert r.evidence.duplicate_ref == 0


def test_unknown_verdict_is_refused():
    payload = snapshot_payload()
    payload["evidence"][0]["verdict"] = "maybe"
    with pytest.raises(SnapshotError):
        parse_snapshot(payload)


def test_unknown_tier_is_refused():
    payload = snapshot_payload()
    payload["evidence"][0]["tier"] = "S"
    with pytest.raises(SnapshotError):
        parse_snapshot(payload)


def test_unparseable_timestamp_is_refused():
    payload = snapshot_payload()
    payload["evidence"][0]["created_at"] = "last tuesday"
    with pytest.raises(SnapshotError):
        parse_snapshot(payload)


def test_item_without_an_id_is_refused():
    with pytest.raises(SnapshotError):
        parse_snapshot(snapshot_payload(items=[{"label": "no id"}]))


# --- 11 · P1 dimensions survive the snapshot round trip ---------------------


def test_snapshot_carries_attempt_and_transfer_without_defaulting_them():
    payload = snapshot_payload()
    payload["evidence"][0].update({"attempt_no": 2, "transfer": True, "hint_level": 1})
    payload["evidence"].append(
        {
            "item_id": "b",
            "verdict": "correct",
            "created_at": "2026-12-02T00:00:00+00:00",
        }
    )
    _items, _edges, records, _space = parse_snapshot(payload)
    assert records[0].evidence.attempt_no == 2
    assert records[0].evidence.transfer is True
    assert records[0].evidence.hint_level == 1
    # The second row stated nothing, and nothing is what it gets back.
    assert records[1].evidence.attempt_no is None
    assert records[1].evidence.transfer is None


def test_a_snapshot_that_types_a_field_wrongly_is_refused():
    payload = snapshot_payload()
    payload["evidence"][0]["attempt_no"] = "2"
    with pytest.raises(SnapshotError):
        parse_snapshot(payload)


def test_duplicate_attempts_are_counted_once_and_reported():
    records = [
        AuditRecord(
            Evidence(
                item_id="a",
                verdict=Verdict.CORRECT,
                created_at=NOW - timedelta(days=2),
                attempt_no=1,
            )
        ),
        AuditRecord(
            Evidence(
                item_id="a",
                verdict=Verdict.CORRECT,
                created_at=NOW - timedelta(days=1),
                attempt_no=1,
            )
        ),
    ]
    r = report(records)
    assert r.invariants.attempts_collapsed == 1
    assert any("同一次尝试重复" in line for line in r.findings)
    # And the state counted one record, not two.
    assert r.coverage.records_max == 1
