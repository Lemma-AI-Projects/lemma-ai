"""P0 measurement for Learner State: audit the evidence, then replay it.

`spirit plan/learner-state-design.html` §12 puts the roadmap's first stage at
"数据审计 + 重放", with one gate: *can you answer, for every derived status, how
many records stand behind it and how long ago it was last confirmed?* This module
is that stage's instrument.

## What it is, and what it is not

It is a **consumer** of `ai/knowledge/state.py`, not an extension of it. Nothing
here derives, stores or revises a state: `derive_state` remains the only thing
that decides what a learner knows, and this module only *measures* what came out
of it — how often it had evidence, how sparse that evidence is, how much of it
is duplicated, how long since anything was confirmed, and whether a three-valued
prediction beats a constant one.

That is why it lives beside the package rather than inside it: the package
promises exactly three operations (`admit`, `derive`, `revise`) and no fourth.

## The three questions, and how each is answered

1. **覆盖率 / 稀疏度** — how many of the space's items ever reached a conclusion,
   and how thin is the evidence under each. Reported as counts and as a
   distribution (p50/p90/max), never as a "mastery percentage".
2. **重复率** — the same interaction must not become two records. Two detectors,
   because they catch different mistakes: an identical `response_ref` is the same
   step written twice (a real bug), while the same verdict twice inside
   `DUPLICATE_WINDOW` is the same *moment* counted twice (usually a loop).
3. **陈旧度** — the design's 90-day staleness rule is a claim about the data, so
   it is measured, not asserted: median/p90 age, and how many conclusions are
   already past it.

## Replay: the KST-3 baseline, and why its numbers look degenerate

A three-valued model has no probabilities to calibrate, so a replay can only do
the honest thing: **predict 1.0 for `mastered`, 0.0 for `not_mastered`, and
abstain for `unassessed`**. The resulting Brier/ECE are therefore degenerate —
with a 0/1 predictor ECE collapses to the gap between predicted and observed
rate. They are still reported, because the L2/P3 gate (`Brier ≤ 0.20`,
`ECE ≤ 0.10`) needs a *number to beat*, and this is the number.

Two choices keep the baseline from flattering itself:

* The prediction is derived from **strictly prior** evidence (a point-in-time
  state), so no event is predicted by a state that has already seen it.
* Abstention is **not free**: `brier_all` scores every event, substituting the
  prevalence for the abstained ones. A model that abstains on everything then
  scores exactly the climatology baseline, and can no longer look good by
  refusing to answer.

This baseline has zero free parameters, so there is no train/test gap from
fitting; the only split is temporal, which is the real constraint.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta

from ai.knowledge import (
    Admission,
    B_LEVEL_MIN_EVIDENCE,
    Edge,
    EdgeConfidence,
    Evidence,
    Item,
    Origin,
    StateValue,
    Tier,
    Verdict,
    admit,
    compute_fringes,
    derive_state,
    is_evidence_admissible,
)

#: The design's staleness default (§06 `stale_after`). A named constant because
#: it is a *guess* awaiting calibration, and a guess in one place is one edit
#: from being corrected.
STALE_AFTER = timedelta(days=90)

#: Two records of the same item with the same verdict inside this window are
#: treated as one moment counted twice. Five minutes is deliberately loose: a
#: learner can legitimately retry a problem within a session, and this detector
#: is here to catch a loop, not to punish persistence.
DUPLICATE_WINDOW = timedelta(minutes=5)

#: How many events each side of the fringe contrast needs before the difference is
#: worth reporting as a finding. Below this the interval is wider than any effect
#: the product could act on, and a warning at n=2 is noise dressed as insight.
CONTRAST_MIN_EVENTS = 10

#: Replay is O(events²) because every event re-derives the prefix (see
#: `replay_baseline`). Beyond this many events the report says so instead of
#: quietly taking an hour — a truncated prefix would be a biased sample, so the
#: honest move is to refuse and let the caller narrow the scope.
REPLAY_EVENT_LIMIT = 2000


@dataclass(frozen=True)
class AuditRecord:
    """One evidence row as the audit needs it: the domain record, plus its
    provenance key.

    `ai.knowledge.Evidence` deliberately carries no `response_ref` — the
    derivation never reads it — but duplicate detection is *exactly* the question
    "did these two rows name the same source step", so the audit carries the
    normalised key (`"message:<uuid>"`) alongside. Normalising it in the adapter
    rather than here keeps this module free of `response_ref`'s shape.
    """

    evidence: Evidence
    ref_key: str | None = None


# --- distributions -----------------------------------------------------------


def _percentile(values: Sequence[float], q: float) -> float | None:
    """Linear-interpolated percentile. None on empty, never 0.0 as a stand-in —
    a missing distribution and a distribution centred on zero are different
    facts, and only one of them is a problem."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * q
    low = int(math.floor(position))
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _as_utc(stamp: datetime | None) -> datetime | None:
    """One clock. Rows arrive timezone-aware from Postgres and naive from a JSON
    snapshot, and mixing the two makes `sorted` raise rather than mis-sort."""
    if stamp is None:
        return None
    return stamp if stamp.tzinfo is not None else stamp.replace(tzinfo=UTC)


def _days_since(stamp: datetime | None, now: datetime) -> float | None:
    moment = _as_utc(stamp)
    return None if moment is None else (now - moment).total_seconds() / 86400.0


# --- evidence profile --------------------------------------------------------


@dataclass
class EvidenceProfile:
    """What the evidence rows are, before asking what they concluded."""

    total: int = 0
    admissible: int = 0
    #: Written, but can never move the state. Split by cause, because "we have
    #: 400 records" and "we have 400 records of which 300 cannot count" are
    #: different facts and only the second one explains a sparse state.
    inert_behaviour: int = 0
    inert_hint_success: int = 0
    inert_no_verdict: int = 0
    #: Tier B without a recorded rubric reason: refused at the write door.
    refused_tier_b_no_reason: int = 0
    #: Named an item outside the active set (deleted, retired, or never resolved).
    off_item: int = 0
    by_tier: dict[str, int] = field(default_factory=dict)
    by_verdict: dict[str, int] = field(default_factory=dict)
    #: Items whose rubric records never reached `B_LEVEL_MIN_EVIDENCE`, i.e. the
    #: evidence exists and is invisible to the derivation.
    rubric_starved_items: int = 0
    #: Same `response_ref` twice: the same step written twice. A bug, always.
    duplicate_ref: int = 0
    #: Same item + verdict inside `DUPLICATE_WINDOW`.
    duplicate_burst: int = 0
    ref_missing: int = 0

    @property
    def duplicate_share(self) -> float:
        return (self.duplicate_ref + self.duplicate_burst) / self.total if self.total else 0.0

    @property
    def inert_share(self) -> float:
        return (
            (self.inert_behaviour + self.inert_hint_success + self.inert_no_verdict) / self.total
            if self.total
            else 0.0
        )


def _classify_inert(evidence: Evidence) -> str | None:
    """Which kind of inert a non-counting row is. Read off the same predicates
    the derivation uses, so the two cannot drift."""
    if evidence.tier is Tier.C:
        return "behaviour"
    if evidence.verdict is Verdict.NO_VERDICT:
        return "no_verdict"
    if evidence.verdict is Verdict.CORRECT and (not evidence.independent or evidence.hint_used):
        return "hint_success"
    return None


def audit_evidence(records: Sequence[AuditRecord], items: Sequence[Item]) -> EvidenceProfile:
    """Classify every row: did it count, and if not, why not."""
    active_ids = {item.id for item in items if item.active}
    profile = EvidenceProfile(total=len(records))
    rubric_per_item: dict[str, int] = {}

    for record in records:
        evidence = record.evidence
        profile.by_tier[evidence.tier.value] = profile.by_tier.get(evidence.tier.value, 0) + 1
        profile.by_verdict[evidence.verdict.value] = (
            profile.by_verdict.get(evidence.verdict.value, 0) + 1
        )
        # Provenance is a fact about the row, not about whether it counted: a
        # duplicated `tier C` row is still a double write, and a row with no
        # source is still unattributable.
        if record.ref_key is None:
            profile.ref_missing += 1

        decision = admit(evidence)
        if decision.status is Admission.REFUSED:
            profile.refused_tier_b_no_reason += 1
            continue

        if evidence.item_id not in active_ids:
            profile.off_item += 1
            continue

        if is_evidence_admissible(evidence):
            profile.admissible += 1
            if evidence.tier is Tier.B:
                rubric_per_item[evidence.item_id] = rubric_per_item.get(evidence.item_id, 0) + 1
        else:
            kind = _classify_inert(evidence)
            if kind == "behaviour":
                profile.inert_behaviour += 1
            elif kind == "hint_success":
                profile.inert_hint_success += 1
            else:
                profile.inert_no_verdict += 1

    profile.rubric_starved_items = sum(
        1 for count in rubric_per_item.values() if count < B_LEVEL_MIN_EVIDENCE
    )

    profile.duplicate_ref, profile.duplicate_burst = _count_duplicates(records)
    return profile


def _count_duplicates(records: Sequence[AuditRecord]) -> tuple[int, int]:
    """(same-source duplicates, same-moment duplicates).

    Counts *extra* rows, not pairs: three rows naming one step are two
    duplicates. The key is `(item, source step)` rather than the source alone,
    because one decision can legitimately produce evidence for two different
    items — same step, different facts, and only the triple would be a duplicate.

    The burst detector skips rows that carry *distinct* source keys, because two
    different sources agreeing within five minutes is two real interactions
    rather than one counted twice.
    """
    seen: set[tuple[str, str]] = set()
    duplicate_ref = 0
    for record in records:
        if record.ref_key is None:
            continue
        key = (record.evidence.item_id, record.ref_key)
        if key in seen:
            duplicate_ref += 1
        else:
            seen.add(key)

    ordered = sorted(
        (
            (moment, index, record)
            for index, record in enumerate(records)
            if (moment := _as_utc(record.evidence.created_at)) is not None
        ),
        key=lambda triple: (triple[0], triple[1]),
    )
    last_seen: dict[tuple[str, str], tuple[datetime, str | None]] = {}
    duplicate_burst = 0
    for moment, _index, record in ordered:
        evidence = record.evidence
        if evidence.verdict is Verdict.NO_VERDICT:
            continue
        key = (evidence.item_id, evidence.verdict.value)
        previous = last_seen.get(key)
        if previous is not None and moment - previous[0] <= DUPLICATE_WINDOW:
            # Two *different* sources agreeing inside the window are two real
            # interactions. Only an unnamed row, or the same source again, can be
            # one moment counted twice.
            if record.ref_key is None or previous[1] in (None, record.ref_key):
                duplicate_burst += 1
        last_seen[key] = (moment, record.ref_key)
    return duplicate_ref, duplicate_burst


# --- structure profile -------------------------------------------------------


@dataclass
class StructureProfile:
    items_total: int = 0
    items_active: int = 0
    items_retired: int = 0
    edges: int = 0
    edges_user_confirmed: int = 0
    isolated_items: int = 0
    max_dependents: int = 0
    #: Direct contradictions between a dependent and its prerequisite (§06).
    violations: int = 0
    #: Directly observed as mastered, then pulled back by the negative rule.
    overridden: int = 0
    #: Evidence the derivation had to drop (unknown/retired item, inadmissible).
    ignored_evidence: int = 0


def audit_structure(
    items: Sequence[Item], edges: Sequence[Edge], state
) -> StructureProfile:
    active = [item for item in items if item.active]
    active_ids = {item.id for item in active}
    live = [e for e in edges if e.prerequisite_id in active_ids and e.dependent_id in active_ids]
    dependents: dict[str, int] = {}
    touched: set[str] = set()
    for edge in live:
        dependents[edge.prerequisite_id] = dependents.get(edge.prerequisite_id, 0) + 1
        touched.add(edge.prerequisite_id)
        touched.add(edge.dependent_id)
    return StructureProfile(
        items_total=len(items),
        items_active=len(active),
        items_retired=len(items) - len(active),
        edges=len(live),
        edges_user_confirmed=sum(
            1 for e in live if e.confidence is EdgeConfidence.USER_CONFIRMED
        ),
        isolated_items=len([i for i in active if i.id not in touched]),
        max_dependents=max(dependents.values(), default=0),
        violations=len(state.violations),
        overridden=len(state.overridden_ids),
        ignored_evidence=state.ignored_evidence,
    )


# --- coverage and staleness --------------------------------------------------


@dataclass
class CoverageProfile:
    """How much of the space ever reached a conclusion, and how thin it is.

    Three numbers matter and they are not the same number:

      * `observed` — concluded from this item's own records.
      * `inferred` — concluded from the prerequisite order alone (the KST win:
        knowledge of an unprobed item, without a model).
      * `unassessed` — no conclusion, and the product must say so (§08).
    """

    observed: int = 0
    inferred: int = 0
    unassessed: int = 0
    #: Items holding evidence that never counted — rubric below threshold.
    unassessed_with_evidence: int = 0
    #: Conclusions resting on zero own records. Normal for `inferred`, and a
    #: hard bug for `observed` (see `InvariantProfile.orphan_observed`).
    inferred_without_records: int = 0
    records_zero: int = 0
    records_one: int = 0
    records_three_plus: int = 0
    records_p50: float | None = None
    records_p90: float | None = None
    records_max: int = 0

    @property
    def assessed(self) -> int:
        return self.observed + self.inferred

    @property
    def active_total(self) -> int:
        return self.observed + self.inferred + self.unassessed

    @property
    def coverage(self) -> float:
        return self.assessed / self.active_total if self.active_total else 0.0


def audit_coverage(
    state, items: Sequence[Item], evidence: Sequence[Evidence]
) -> CoverageProfile:
    """Two different counts, on purpose.

    The sparsity distribution counts the records **the derivation accepted**
    (`ItemStatus.evidence_count`), because that is the answer to "how many records
    stand behind this conclusion". `unassessed_with_evidence` counts **any** row on
    the item, because the interesting case is precisely the one where rows exist
    and none of them counted (all hint-assisted, all tier C, tier B below the
    threshold) — a distribution that only saw accepted rows would report it as
    "no evidence at all" and hide the bug.
    """
    active_ids = [item.id for item in items if item.active]
    any_record: dict[str, int] = {}
    for row in evidence:
        if row.item_id in active_ids:
            any_record[row.item_id] = any_record.get(row.item_id, 0) + 1

    profile = CoverageProfile()
    accepted: list[float] = []
    for item_id in active_ids:
        status = state.statuses.get(item_id)
        counting = status.evidence_count if status else 0
        accepted.append(float(counting))

        if status is None or status.value is StateValue.UNASSESSED:
            profile.unassessed += 1
            if any_record.get(item_id, 0):
                profile.unassessed_with_evidence += 1
        elif status.origin is Origin.OBSERVED:
            profile.observed += 1
        else:
            profile.inferred += 1
            if counting == 0:
                profile.inferred_without_records += 1

        if counting == 0:
            profile.records_zero += 1
        elif counting == 1:
            profile.records_one += 1
        if counting >= 3:
            profile.records_three_plus += 1
        profile.records_max = max(profile.records_max, counting)

    profile.records_p50 = _percentile(accepted, 0.50)
    profile.records_p90 = _percentile(accepted, 0.90)
    return profile


@dataclass
class StalenessProfile:
    """How old each conclusion is — the question no current surface can answer."""

    confirmed: int = 0
    days_p50: float | None = None
    days_p90: float | None = None
    days_max: float | None = None
    stale: int = 0
    oldest_label: str | None = None
    #: Inferred conclusions carry no clock. Reported rather than given a fake
    #: date: the structure says "you can do this", nobody ever confirmed when.
    inferred_without_clock: int = 0

    @property
    def stale_share(self) -> float:
        return self.stale / self.confirmed if self.confirmed else 0.0


def audit_staleness(
    state,
    items: Sequence[Item],
    now: datetime,
    *,
    stale_after: timedelta = STALE_AFTER,
) -> StalenessProfile:
    labels = {item.id: (item.label or item.id) for item in items if item.active}
    ages: list[float] = []
    profile = StalenessProfile()
    oldest = (-1.0, None)
    for item_id, status in state.statuses.items():
        if status.value is StateValue.UNASSESSED or item_id not in labels:
            continue
        age = _days_since(status.last_confirmed_at, now)
        if age is None:
            if status.origin is not Origin.OBSERVED:
                profile.inferred_without_clock += 1
            continue
        # A row dated after `now` is a clock artefact (or a `--now` in the past),
        # not a negative age: clamping keeps it out of the percentiles instead of
        # letting one skewed row drag the median below zero.
        age = max(0.0, age)
        profile.confirmed += 1
        ages.append(age)
        if age * 86400 > stale_after.total_seconds():
            profile.stale += 1
        if age > oldest[0]:
            oldest = (age, labels[item_id])
    profile.days_p50 = _percentile(ages, 0.50)
    profile.days_p90 = _percentile(ages, 0.90)
    profile.days_max = max(ages, default=None)
    profile.oldest_label = oldest[1]
    return profile


# --- replay ------------------------------------------------------------------


@dataclass
class ReplayProfile:
    """The three-valued model scored against what actually happened next.

    `evaluated` are the events it was willing to answer; `abstained` are the ones
    it could not (the item was `unassessed` before that event). Both are facts
    about coverage: a model that abstains on 90% of events is not accurate, it is
    silent.
    """

    events: int = 0
    evaluated: int = 0
    abstained: int = 0
    hits: int = 0
    #: Share of correct verdicts among evaluated events (the climatology for them).
    base_rate: float = 0.0
    prevalence_all: float = 0.0
    brier_evaluated: float | None = None
    #: Every event scored, abstention substituted by prevalence — the baseline
    #: that cannot be beaten by refusing to answer.
    brier_all: float | None = None
    ece_evaluated: float | None = None
    auc_all: float | None = None
    mastered_precision: float | None = None
    mastered_support: int = 0
    not_mastered_precision: float | None = None
    not_mastered_support: int = 0
    skipped: int = 0
    skipped_reason: str | None = None
    #: The same events, partitioned by what the state knew at the time. Overall
    #: accuracy hides the cold-start slice, and the cold-start slice is where every
    #: early user lives — so the partition is part of the baseline, not a report.
    slices: dict[str, SliceProfile] = field(default_factory=dict)

    @property
    def abstain_share(self) -> float:
        return self.abstained / self.events if self.events else 0.0

    @property
    def accuracy(self) -> float | None:
        return self.hits / self.evaluated if self.evaluated else None

    @property
    def fringe_contrast(self) -> float | None:
        """Success on mastered items minus success on outer-fringe items.

        The one number that says whether the state is informative for the
        product's first decision ("what next"). If it is near zero, the state
        cannot tell a ready item from a settled one, and the recommendation is
        decoration. If it is negative, the state is actively misleading.
        """
        mastered = self.slices.get(SLICE_MASTERED)
        fringe = self.slices.get(SLICE_FRINGE)
        if not mastered or not fringe:
            return None
        if mastered.success_rate is None or fringe.success_rate is None:
            return None
        return mastered.success_rate - fringe.success_rate


def wilson_interval(
    successes: int, total: int, z: float = 1.96
) -> tuple[float, float] | None:
    """95% interval for a share, Wilson rather than normal-approximation.

    At the sample sizes this product has (tens, not thousands), the normal
    approximation produces intervals that run below zero and are too narrow at the
    edges; Wilson does not. Reporting a bare 33% from n=3 would be the kind of
    precision this design exists to avoid.
    """
    if total <= 0:
        return None
    share = successes / total
    denominator = 1 + z * z / total
    centre = (share + z * z / (2 * total)) / denominator
    half = (
        z
        * math.sqrt(share * (1 - share) / total + z * z / (4 * total * total))
        / denominator
    )
    return (max(0.0, centre - half), min(1.0, centre + half))


#: Slice names, in report order. `all` first because every other slice is a
#: subset of it and the reader needs the denominator before the parts.
SLICE_ALL = "all"
SLICE_COLD_START = "cold_start"
SLICE_SPARSE = "sparse"
SLICE_ABSTAINED = "abstained"
SLICE_MASTERED = "mastered"
SLICE_NOT_MASTERED = "not_mastered"
SLICE_FRINGE = "outer_fringe"

SLICE_NAMES = (
    SLICE_ALL,
    SLICE_COLD_START,
    SLICE_SPARSE,
    SLICE_ABSTAINED,
    SLICE_MASTERED,
    SLICE_NOT_MASTERED,
    SLICE_FRINGE,
)


def _empty_slices() -> dict[str, SliceProfile]:
    """Every slice, present even at zero events.

    A report's shape must not depend on its data: a consumer that reads
    `slices["cold_start"]` should get an empty slice, not a KeyError, and a diff of
    two reports should show a number changing rather than a key appearing.
    """
    return {name: SliceProfile(name=name) for name in SLICE_NAMES}


@dataclass
class SliceProfile:
    """One partition of the replay, scored on both questions it can answer.

    `accuracy` is "was the model right when it spoke"; `success_rate` is "how
    often did the learner actually succeed here". The cold-start slice needs the
    second and almost never has the first — that asymmetry is the whole point of
    keeping them in one object instead of one number.
    """

    name: str
    events: int = 0
    evaluated: int = 0
    abstained: int = 0
    hits: int = 0
    successes: int = 0

    @property
    def accuracy(self) -> float | None:
        return self.hits / self.evaluated if self.evaluated else None

    @property
    def accuracy_ci(self) -> tuple[float, float] | None:
        return wilson_interval(self.hits, self.evaluated)

    @property
    def success_rate(self) -> float | None:
        return self.successes / self.events if self.events else None

    @property
    def success_ci(self) -> tuple[float, float] | None:
        return wilson_interval(self.successes, self.events)


@dataclass(frozen=True)
class _Observation:
    """One replayed event, with the facts the slices partition on."""

    prediction: float | None  # None = the state abstained
    outcome: int
    first_event_for_item: bool
    counting_before: int
    in_outer_fringe: bool


def _outcome(evidence: Evidence) -> int | None:
    """1/0 for a real verdict, None for `no_verdict`. The outcome is the row's
    own verdict regardless of admissibility: a hint-assisted success still
    happened, and predicting it is fair game."""
    if evidence.verdict is Verdict.CORRECT:
        return 1
    if evidence.verdict is Verdict.INCORRECT:
        return 0
    return None


def replay_baseline(
    items: Sequence[Item],
    edges: Sequence[Edge],
    records: Sequence[AuditRecord],
    *,
    limit: int = REPLAY_EVENT_LIMIT,
) -> ReplayProfile:
    """Point-in-time replay: predict each event from strictly prior evidence.

    Every event re-derives the prefix, which is O(n²) — kept that way on purpose.
    An incremental fold would be faster and would also be a second implementation
    of `derive_state`, i.e. a second thing that can disagree with production about
    what a learner knows. Measuring the real function matters more than the
    speed of measuring it.

    The structure is **not** replayed through `revise`: the edges passed in are
    the ones storage holds today, including their accumulated counterexample
    counts. Replaying revisions would need every historical counterexample count,
    which is derived rather than stored, and would make the result depend on when
    the audit ran.

    "Strictly prior" is enforced by **time**, not by input order. The caller's
    order is not trusted: a report is only worth something if handing it the same
    rows shuffled produces the same numbers, and a positional prefix would quietly
    feed each event the records that happened to be listed before it.
    """
    def sort_key(pair: tuple[int, AuditRecord]) -> tuple[datetime, int]:
        # Undated rows sort last rather than raising: a snapshot with a missing
        # timestamp is still worth measuring, and it cannot be earlier than the
        # rows that do have one.
        return (
            _as_utc(pair[1].evidence.created_at) or datetime.max.replace(tzinfo=UTC),
            pair[0],
        )

    chronological_ids = [index for index, _record in sorted(enumerate(records), key=sort_key)]
    position = {index: slot for slot, index in enumerate(chronological_ids)}
    events = sorted(
        (
            (position[index], record, _outcome(record.evidence))
            for index, record in enumerate(records)
            if _outcome(record.evidence) is not None
        ),
        key=lambda triple: triple[0],
    )

    profile = ReplayProfile(events=len(events), slices=_empty_slices())
    if not events:
        return profile
    if len(events) > limit:
        profile.skipped = len(events)
        profile.skipped_reason = f"more_than_{limit}_events"
        return profile

    by_original = {index: record for index, record in enumerate(records)}
    chronological = [by_original[index] for index in chronological_ids]

    # `None` is an abstention, and it is kept in the list instead of being
    # dropped: the whole point of `brier_all` is that refusing to answer must
    # still be scored.
    observations: list[_Observation] = []
    seen_items: set[str] = set()
    for slot, record, outcome in events:
        # Everything strictly earlier in *time*, whatever order it arrived in.
        prior = [r.evidence for r in chronological[:slot]]
        state = derive_state(items, edges, prior)
        item_id = record.evidence.item_id
        value = state.value(item_id)
        prediction = (
            None
            if value is StateValue.UNASSESSED
            else (1.0 if value is StateValue.MASTERED else 0.0)
        )
        status = state.statuses.get(item_id)
        observations.append(
            _Observation(
                prediction=prediction,
                outcome=outcome,
                first_event_for_item=item_id not in seen_items,
                counting_before=status.evidence_count if status else 0,
                # Outer fringe = every prerequisite held, item not yet mastered.
                # Computed per event because the slice is about what the state knew
                # *then*, not what it concluded at the end.
                in_outer_fringe=item_id in set(compute_fringes(state, items, edges).outer),
            )
        )
        seen_items.add(item_id)

    by_prediction: dict[float, list[int]] = {}
    for observation in observations:
        if observation.prediction is None:
            continue
        profile.evaluated += 1
        by_prediction.setdefault(observation.prediction, []).append(observation.outcome)
        if (observation.prediction == 1.0) == (observation.outcome == 1):
            profile.hits += 1

    profile.abstained = profile.events - profile.evaluated
    profile.prevalence_all = sum(o.outcome for o in observations) / profile.events
    if profile.evaluated:
        evaluated_outcomes = [o.outcome for o in observations if o.prediction is not None]
        profile.base_rate = sum(evaluated_outcomes) / profile.evaluated
        profile.brier_evaluated = (
            sum((o.prediction - o.outcome) ** 2 for o in observations if o.prediction is not None)
            / profile.evaluated
        )
        profile.ece_evaluated = _ece(by_prediction, profile.evaluated)
        profile.mastered_support = len(by_prediction.get(1.0, []))
        profile.not_mastered_support = len(by_prediction.get(0.0, []))
        if profile.mastered_support:
            profile.mastered_precision = sum(by_prediction[1.0]) / profile.mastered_support
        if profile.not_mastered_support:
            profile.not_mastered_precision = (
                sum(1 for y in by_prediction[0.0] if y == 0) / profile.not_mastered_support
            )

    # Abstention is answered with the prevalence, not with a free guess: a model
    # that says nothing then scores exactly the climatology baseline.
    scored = [
        (profile.prevalence_all if o.prediction is None else o.prediction, o.outcome)
        for o in observations
    ]
    profile.brier_all = sum((p - y) ** 2 for p, y in scored) / len(scored)
    profile.auc_all = _auc(scored)
    profile.slices = _slice_observations(observations)
    return profile


def _slice_observations(observations: Sequence[_Observation]) -> dict[str, SliceProfile]:
    """Partition the replay by what the state knew at the time.

    Seven slices, each answering a question the overall number cannot:

      * `all`           — the denominator, and the only one that is not a subset.
      * `cold_start`    — the item's first event ever. Where every new user lives.
      * `sparse`        — exactly one counting record before the event. Enough to
                          conclude, barely enough to trust.
      * `abstained`     — the state said nothing. Its success rate is the price of
                          abstaining, stated as a number instead of an excuse.
      * `mastered` / `not_mastered` — the two directions, never averaged together:
                          the rules are asymmetric, so one merged precision would
                          describe neither.
      * `outer_fringe`  — ready to learn. The success rate here is what "next
                          step" is worth.
    """
    buckets = _empty_slices()

    def add(profile: SliceProfile, observation: _Observation) -> None:
        profile.events += 1
        if observation.outcome == 1:
            profile.successes += 1
        if observation.prediction is None:
            profile.abstained += 1
            return
        profile.evaluated += 1
        if (observation.prediction == 1.0) == (observation.outcome == 1):
            profile.hits += 1

    for observation in observations:
        add(buckets[SLICE_ALL], observation)
        if observation.first_event_for_item:
            add(buckets[SLICE_COLD_START], observation)
        if observation.counting_before == 1:
            add(buckets[SLICE_SPARSE], observation)
        if observation.prediction is None:
            add(buckets[SLICE_ABSTAINED], observation)
        elif observation.prediction == 1.0:
            add(buckets[SLICE_MASTERED], observation)
        else:
            add(buckets[SLICE_NOT_MASTERED], observation)
        if observation.in_outer_fringe:
            add(buckets[SLICE_FRINGE], observation)
    return buckets


def _ece(by_prediction: dict[float, list[int]], total: int) -> float | None:
    """Expected calibration error over the predictor's distinct outputs.

    Degenerate by construction: a 0/1 predictor has two bins, so ECE reduces to
    the weighted gap between each bin's predicted and observed rate. Reported
    anyway — it is the number the P3 gate is written against, and pretending the
    metric does not exist would hide the gap rather than close it.
    """
    if not total:
        return None
    error = 0.0
    for prediction, values in by_prediction.items():
        weight = len(values) / total
        error += weight * abs(prediction - (sum(values) / len(values)))
    return error


def _auc(scores: Sequence[tuple[float, int]]) -> float | None:
    """Rank AUC with ties at 0.5. None when only one class is present, because
    AUC is undefined there and 0.5 would be a fabricated number."""
    positives = [s for s, y in scores if y == 1]
    negatives = [s for s, y in scores if y == 0]
    if not positives or not negatives:
        return None
    wins = 0.0
    for positive in positives:
        for negative in negatives:
            if positive > negative:
                wins += 1.0
            elif positive == negative:
                wins += 0.5
    return wins / (len(positives) * len(negatives))


# --- invariants -------------------------------------------------------------


@dataclass
class InvariantProfile:
    """The claims §05 makes, checked against the data instead of trusted.

    `deterministic` is cheap and always true; it is here because the whole
    argument for a computed state is that a second run cannot disagree.
    `orphan_observed` is the one that would be a real bug: a conclusion observed
    on an item with no admissible record of its own would be a state bit with no
    evidence under it, which is the exact failure the design forbids.
    """

    deterministic: bool = True
    lower_set: bool = True
    orphan_observed: int = 0
    #: Observed items where removing **all** their records leaves both value and
    #: origin unchanged. Must be 0: if nothing moved, the records did nothing and
    #: the "observed" label came from somewhere else.
    drop_all_insensitive: int = 0
    sensitive_records: int = 0
    record_total: int = 0
    #: Records that claimed an attempt another row already claimed. Read off the
    #: derivation (`KnowledgeState.duplicate_attempts`) rather than recounted here,
    #: so the audit and the fold cannot disagree about how many were merged.
    attempts_collapsed: int = 0

    @property
    def sensitivity_share(self) -> float:
        return self.sensitive_records / self.record_total if self.record_total else 0.0


def audit_invariants(
    items: Sequence[Item], edges: Sequence[Edge], records: Sequence[AuditRecord]
) -> InvariantProfile:
    evidence = [record.evidence for record in records]
    active_ids = {item.id for item in items if item.active}
    admissible = [row for row in evidence if is_evidence_admissible(row) and row.item_id in active_ids]

    first = derive_state(items, edges, evidence)
    again = derive_state(items, edges, evidence)
    profile = InvariantProfile(
        deterministic=_values(first) == _values(again),
        lower_set=first.is_lower_set(edges),
        attempts_collapsed=first.duplicate_attempts,
    )

    own: dict[str, int] = {}
    for row in admissible:
        own[row.item_id] = own.get(row.item_id, 0) + 1
    profile.orphan_observed = sum(
        1
        for item_id, status in first.statuses.items()
        if status.origin is Origin.OBSERVED and own.get(item_id, 0) == 0
    )

    profile.record_total = len(admissible)
    # Dropping *all* of an item's records must change its status — value **or**
    # provenance. Checking only the value would pass the wrong cases: an item can
    # stay `mastered` purely because a dependent was observed, and then its
    # "observed" origin is a claim with nothing behind it. Requiring the origin to
    # move as well makes that show up instead of hiding behind the same word.
    for item_id in own:
        without = [row for row in evidence if row.item_id != item_id]
        after = derive_state(items, edges, without).statuses.get(item_id)
        before = first.statuses[item_id]
        unchanged = (
            before.value is (after.value if after else StateValue.UNASSESSED)
            and before.origin is (after.origin if after else None)
        )
        if unchanged and before.origin is Origin.OBSERVED:
            profile.drop_all_insensitive += 1

    # Per-record sensitivity: is this row load-bearing on its own? Low shares are
    # normal (a second identical success is redundant by design), so this is a
    # diagnostic, not a gate.
    for row in admissible:
        without = _remove_one(evidence, row)
        if _values(first) != _values(derive_state(items, edges, without)):
            profile.sensitive_records += 1
    return profile


def _remove_one(evidence: Sequence[Evidence], target: Evidence) -> list[Evidence]:
    """Drop exactly one *instance* (identity, not equality — two identical rows
    are two rows and the invariant is about rows)."""
    removed = False
    kept: list[Evidence] = []
    for row in evidence:
        if not removed and row is target:
            removed = True
            continue
        kept.append(row)
    return kept


def _values(state) -> dict[str, str]:
    return {item_id: status.value.value for item_id, status in state.statuses.items()}


# --- snapshot input ----------------------------------------------------------


class SnapshotError(ValueError):
    """A snapshot that cannot be read *without guessing*.

    Refused rather than defaulted: an unknown tier or a missing `created_at`
    would silently change a coverage number, and a coverage number that is wrong
    is worse than one that is absent.
    """


def _optional_int(value: object) -> int | None:
    """A snapshot field that may be absent, null, or a number.

    Anything else is refused: `"3"` silently becoming 3 would make a hand-edited
    snapshot look like a clean one, and the number feeds the fold.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise SnapshotError(f"expected an integer, got {value!r}")
    return value


def _optional_bool(value: object) -> bool | None:
    """`None` means "not stated" and is preserved as such — see §05."""
    if value is None or isinstance(value, bool):
        return value
    raise SnapshotError(f"expected true/false, got {value!r}")


def parse_snapshot(payload: Mapping[str, object]) -> tuple[list[Item], list[Edge], list[AuditRecord], str]:
    """JSON snapshot -> (items, edges, records, space name).

    The format is the one `services/knowledge_audit_service.py` dumps and the one
    a dump of the three tables can be shaped into by hand; it exists so the audit
    can run on a laptop with no database and still produce the same report. No
    file is opened here — the caller reads the bytes, this decides what they mean.
    """
    if not isinstance(payload, dict):
        raise SnapshotError("snapshot must be an object")

    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        raise SnapshotError("snapshot.items must be a list")
    items = []
    for index, row in enumerate(raw_items):
        if not isinstance(row, dict) or not row.get("id"):
            raise SnapshotError(f"items[{index}] needs an id")
        items.append(
            Item(
                id=str(row["id"]),
                label=str(row.get("label") or ""),
                active=bool(row.get("active", True)),
            )
        )

    raw_edges = payload.get("edges") or []
    if not isinstance(raw_edges, list):
        raise SnapshotError("snapshot.edges must be a list")
    edges = []
    for index, row in enumerate(raw_edges):
        if not isinstance(row, dict):
            raise SnapshotError(f"edges[{index}] must be an object")
        try:
            confidence = EdgeConfidence(str(row.get("confidence", "agent_drafted")))
        except ValueError as exc:
            raise SnapshotError(f"edges[{index}].confidence is not a known value") from exc
        edges.append(
            Edge(
                prerequisite_id=str(row["prerequisite_id"]),
                dependent_id=str(row["dependent_id"]),
                counterexample_count=int(row.get("counterexample_count", 0)),
                confidence=confidence,
            )
        )

    raw_evidence = payload.get("evidence") or []
    if not isinstance(raw_evidence, list):
        raise SnapshotError("snapshot.evidence must be a list")
    records = []
    for index, row in enumerate(raw_evidence):
        if not isinstance(row, dict):
            raise SnapshotError(f"evidence[{index}] must be an object")
        try:
            verdict = Verdict(str(row["verdict"]))
            tier = Tier(str(row.get("tier", "A")))
        except (KeyError, ValueError) as exc:
            raise SnapshotError(
                f"evidence[{index}] has an unknown verdict or tier"
            ) from exc
        created_at = row.get("created_at")
        try:
            stamp = datetime.fromisoformat(str(created_at)) if created_at else None
        except ValueError as exc:
            raise SnapshotError(f"evidence[{index}].created_at is not ISO-8601") from exc
        records.append(
            AuditRecord(
                evidence=Evidence(
                    item_id=str(row.get("item_id") or ""),
                    verdict=verdict,
                    tier=tier,
                    independent=bool(row.get("independent", True)),
                    hint_used=bool(row.get("hint_used", False)),
                    reasoning=row.get("reasoning"),
                    created_at=stamp,
                    attempt_no=_optional_int(row.get("attempt_no")),
                    transfer=_optional_bool(row.get("transfer")),
                    elapsed_ms=_optional_int(row.get("elapsed_ms")),
                    hint_level=_optional_int(row.get("hint_level")),
                ),
                ref_key=(str(row["ref"]) if row.get("ref") else None),
            )
        )

    return items, edges, records, str(payload.get("space") or "snapshot")


# --- the report --------------------------------------------------------------


@dataclass(frozen=True)
class ItemAuditLine:
    """One item's line in the audit: the state, and what it stands on.

    This is the gate made literal — value, provenance, record count, age — and it
    is deliberately the same four facts `ItemStateOut` already carries on the wire,
    plus the age that no surface can currently report.
    """

    item_id: str
    label: str
    value: str
    origin: str | None
    evidence_count: int
    days_since_confirmed: float | None


@dataclass
class AuditReport:
    """Everything P0 has to be able to say about one scope.

    `headline()` is the gate's answer in plain sentences; the profiles are what a
    later stage will plot, gate and regression-test against.
    """

    space: str
    generated_at: datetime
    structure: StructureProfile
    evidence: EvidenceProfile
    coverage: CoverageProfile
    staleness: StalenessProfile
    replay: ReplayProfile
    invariants: InvariantProfile
    items: list[ItemAuditLine] = field(default_factory=list)
    #: Things a human should look at, written as facts rather than verdicts.
    findings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        """JSON-ready view. Derived rates are spelled out so a report is readable
        without re-deriving them from two counts (and without a spreadsheet)."""
        return {
            "space": self.space,
            "generatedAt": self.generated_at.isoformat(),
            "structure": asdict(self.structure),
            "evidence": asdict(self.evidence),
            "coverage": asdict(self.coverage),
            "staleness": asdict(self.staleness),
            "replay": asdict(self.replay),
            "invariants": asdict(self.invariants),
            "items": [asdict(line) for line in self.items],
            "findings": list(self.findings),
            "derived": {
                "coverageRatio": self.coverage.coverage,
                "inertShare": self.evidence.inert_share,
                "duplicateShare": self.evidence.duplicate_share,
                "staleShare": self.staleness.stale_share,
                "abstainShare": self.replay.abstain_share,
                "replayAccuracy": self.replay.accuracy,
                "sensitivityShare": self.invariants.sensitivity_share,
            },
        }

    def headline(self) -> list[str]:
        """The gate: every status must be able to name its record count and age."""
        return [
            f"结构：{self.structure.items_active} 个在用知识点，{self.structure.edges} 条先修边"
            f"（{self.structure.edges_user_confirmed} 条人工确认），"
            f"{self.structure.isolated_items} 个孤立点。",
            f"证据：{self.evidence.total} 条记录，其中 {self.evidence.admissible} 条可计数，"
            f"{self.evidence.inert_behaviour + self.evidence.inert_hint_success + self.evidence.inert_no_verdict}"
            f" 条写入但不计数，{self.evidence.refused_tier_b_no_reason} 条被写入闸拒绝。",
            f"覆盖：已判定 {self.coverage.assessed} / {self.coverage.active_total} 项"
            f"（{self.coverage.coverage:.0%}），其中直接观测 {self.coverage.observed} 项、"
            f"由先修推出 {self.coverage.inferred} 项，未测 {self.coverage.unassessed} 项。",
            f"稀疏：每项证据数 中位 {_fmt(self.coverage.records_p50)}、"
            f"p90 {_fmt(self.coverage.records_p90)}、最多 {self.coverage.records_max}；"
            f"{self.coverage.records_zero} 项没有自己的记录。",
            f"陈旧：有确认时间的 {self.staleness.confirmed} 项里，中位 {_fmt_days(self.staleness.days_p50)}、"
            f"最久 {_fmt_days(self.staleness.days_max)}，{self.staleness.stale} 项已过 90 天；"
            f"{self.staleness.inferred_without_clock} 项由结构推出、没有时钟。",
            f"重放：{self.replay.events} 个事件，可判 {self.replay.evaluated}、"
            f"弃权 {self.replay.abstained}（{self.replay.abstain_share:.0%}）；"
            f"准确率 {_fmt_pct(self.replay.accuracy)}，Brier {_fmt(self.replay.brier_evaluated)}"
            f"（全事件 {_fmt(self.replay.brier_all)}），AUC {_fmt(self.replay.auc_all)}。",
            *self._slice_headline(),
        ]

    def _slice_headline(self) -> list[str]:
        """The two numbers a single accuracy cannot carry.

        Cold start is the slice every new learner is in, and its number is a
        *success rate*, not an accuracy — the state abstains there by design, so an
        accuracy would be undefined exactly where the answer matters. The fringe
        contrast is what "next step" is worth: if a ready item succeeds as often as
        a settled one, the recommendation is decoration.
        """
        lines: list[str] = []
        cold = self.replay.slices.get(SLICE_COLD_START)
        if cold and cold.events:
            lines.append(
                f"冷启动：未测项首次作答正确率 {_fmt_pct(cold.success_rate)}"
                f"（n={cold.events}，95% 区间 {_fmt_ci(cold.success_ci)}）—— 弃权的代价。"
            )
        contrast = self.replay.fringe_contrast
        fringe = self.replay.slices.get(SLICE_FRINGE)
        mastered = self.replay.slices.get(SLICE_MASTERED)
        if fringe and mastered and fringe.events and mastered.events:
            lines.append(
                f"决策信息量：已掌握 {_fmt_pct(mastered.success_rate)}"
                f"（n={mastered.events}）− 可学 {_fmt_pct(fringe.success_rate)}"
                f"（n={fringe.events}）= {_fmt_pct(contrast)}。"
            )
        return lines


def _fmt(value: float | int | None) -> str:
    if value is None:
        return "—"
    if isinstance(value, int):
        return str(value)
    return f"{value:.1f}"


def _fmt_pct(value: float | None) -> str:
    return "—" if value is None else f"{value:.0%}"


def _fmt_days(value: float | None) -> str:
    return "—" if value is None else f"{value:.0f} 天"


def _fmt_ci(interval: tuple[float, float] | None) -> str:
    """A share's interval, always as a range. A point estimate at n=3 is not a
    measurement, and printing one invites a decision it cannot support."""
    if interval is None:
        return "—"
    return f"{interval[0]:.0%}–{interval[1]:.0%}"


def _findings(
    structure: StructureProfile,
    evidence: EvidenceProfile,
    coverage: CoverageProfile,
    staleness: StalenessProfile,
    replay: ReplayProfile,
    invariants: InvariantProfile,
) -> list[str]:
    """Facts worth a human's attention, ordered by how much they block P1."""
    findings: list[str] = []
    if evidence.duplicate_ref:
        findings.append(
            f"{evidence.duplicate_ref} 条记录的 response_ref 与另一条相同 —— 同一步被写了两次，"
            "这不是稀疏，是重复计数。"
        )
    if evidence.duplicate_burst:
        findings.append(
            f"{evidence.duplicate_burst} 条记录与同一项、同一结论的另一条相隔不足 "
            f"{int(DUPLICATE_WINDOW.total_seconds() // 60)} 分钟 —— 需确认是否在循环里重复记。"
        )
    if evidence.rubric_starved_items:
        findings.append(
            f"{evidence.rubric_starved_items} 项的 B 级证据只有 1 条，永远达不到 "
            f"{B_LEVEL_MIN_EVIDENCE} 条的门槛 —— 这些记录写了等于没写。"
        )
    if coverage.unassessed_with_evidence:
        findings.append(
            f"{coverage.unassessed_with_evidence} 项有证据却仍是未测 —— 检查是否全是提示成功或 B 级不足。"
        )
    if invariants.attempts_collapsed:
        findings.append(
            f"{invariants.attempts_collapsed} 条记录与同一项的同一次尝试重复 —— 已按一次计数，"
            "但上游在重复写，值得查。"
        )
    if invariants.orphan_observed:
        findings.append(
            f"{invariants.orphan_observed} 项被标为直接观测，却没有任何属于它自己的可计数记录 —— 这是硬 bug。"
        )
    if invariants.drop_all_insensitive:
        findings.append(
            f"{invariants.drop_all_insensitive} 项删掉自己的全部记录后状态不变 —— 结论不是这些记录支撑的。"
        )
    if not invariants.deterministic:
        findings.append("同一组输入两次推导结果不同 —— 纯函数承诺已被破坏。")
    if not invariants.lower_set:
        findings.append("推导出的状态不是下闭集 —— 先修闭包已被破坏。")
    if structure.violations:
        findings.append(
            f"{structure.violations} 条先修边被直接证据反驳 —— 结构本身值得复核，不是学习者的错。"
        )
    if replay.skipped:
        findings.append(
            f"事件数 {replay.skipped} 超过重放上限 {REPLAY_EVENT_LIMIT}，本次未重放 —— "
            "截断前缀会引入偏差，宁可拒绝也不给一个偏样本。"
        )
    if staleness.stale:
        findings.append(
            f"{staleness.stale} 项已过 {STALE_AFTER.days} 天未确认 —— 按设计应进入复测队列，"
            "而不是静默降级。"
        )
    if coverage.coverage < 0.25 and coverage.active_total:
        findings.append(
            f"覆盖率仅 {coverage.coverage:.0%} —— 这是冷启动的真实形状，产品必须显示「未测」，不能补一个先验。"
        )
    contrast = replay.fringe_contrast
    mastered_slice = replay.slices.get(SLICE_MASTERED)
    fringe_slice = replay.slices.get(SLICE_FRINGE)
    enough = (
        mastered_slice is not None
        and fringe_slice is not None
        and mastered_slice.events >= CONTRAST_MIN_EVENTS
        and fringe_slice.events >= CONTRAST_MIN_EVENTS
    )
    if contrast is not None and contrast <= 0 and enough:
        findings.append(
            f"已掌握项的成功率不比可学项高（差 {contrast:+.0%}，各 n≥{CONTRAST_MIN_EVENTS}）—— "
            "状态区分不了「准备好了」与「已经会了」，此时「下一步」的建议没有依据。"
        )
    return findings


def audit(
    items: Sequence[Item],
    edges: Sequence[Edge],
    records: Sequence[AuditRecord],
    *,
    space: str = "space",
    now: datetime | None = None,
    replay_limit: int = REPLAY_EVENT_LIMIT,
) -> AuditReport:
    """Run every measurement over one scope. Pure; no I/O, no model, no DB.

    `now` is injected rather than read so two runs over one snapshot agree on
    every age, which is what makes the report a regression test and not a
    weather report.
    """
    moment = _as_utc(now) or datetime.now(UTC)
    evidence = [record.evidence for record in records]
    state = derive_state(items, edges, evidence)

    structure = audit_structure(items, edges, state)
    evidence_profile = audit_evidence(records, items)
    coverage = audit_coverage(state, items, evidence)
    staleness = audit_staleness(state, items, moment)
    replay = replay_baseline(items, edges, records, limit=replay_limit)
    invariants = audit_invariants(items, edges, records)

    labels = {item.id: (item.label or item.id) for item in items if item.active}
    lines = [
        ItemAuditLine(
            item_id=item_id,
            label=labels[item_id],
            value=status.value.value,
            origin=status.origin.value if status.origin else None,
            evidence_count=status.evidence_count,
            days_since_confirmed=_days_since(status.last_confirmed_at, moment),
        )
        for item_id, status in state.statuses.items()
        if item_id in labels
    ]

    return AuditReport(
        space=space,
        generated_at=moment,
        structure=structure,
        evidence=evidence_profile,
        coverage=coverage,
        staleness=staleness,
        replay=replay,
        invariants=invariants,
        items=lines,
        findings=_findings(
            structure, evidence_profile, coverage, staleness, replay, invariants
        ),
    )
