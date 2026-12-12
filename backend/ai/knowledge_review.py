"""Review queue — the time dimension, without a forgetting curve.

`learner-state-design.html` §07 is blunt about what not to build: KST has no
clock, and the obvious repair (decay mastery with a forgetting curve) turns "you
have not reviewed" into "you no longer know", which is false and, worse, silent.
The repair this module implements is the one the design asks for:

    mark stale -> schedule a re-check -> let new evidence decide

So nothing here writes a state, lowers a value, or invents a probability. It only
answers one question for the product: **which mastered items are overdue, and in
what order should they be re-checked?** The answer is derived from three facts
already on hand — `last_confirmed_at`, the counting evidence behind it, and how
many items rest on it — plus a difficulty factor that is *neutral until P2 has
item parameters*.

## The three numbers, and why each is a guess with one home

* `REVIEW_INTERVAL_DAYS = (7, 30, 90)` — the design's starting ladder. Not
  "optimal"; the same document says the参数 must be calibrated on this product's
  own delayed re-tests. One tuple, one edit.
* `MAX_REVIEW_PER_DAY = 8` — §07's cap. A queue that can grow unbounded is a
  backlog, and a backlog is what makes learners stop opening the app.
* `DEFAULT_DIFFICULTY = 1.0` — until `item_instance` exists (P2), difficulty is
  neutral rather than fabricated. A hard-coded 0.7 would be a number nobody
  measured pretending to be an item parameter.

The priority is `过期天数 × (1 + 直接依赖数) × 难度`. Multiplicative because the
design says so and because it degrades correctly: an item nobody depends on and
that is only a day overdue scores low and simply waits; an overloaded prerequisite
that has been stale for a month jumps the queue without anyone tuning a weight.

## What it deliberately does not do

* **No push, no interruption.** The queue is a read surface. §07's "不打断当前
  线程" is enforced by there being no notify call in here — a caller can read the
  queue, and nothing can be delivered from it.
* **No unschedulable silence.** An item inferred from the prerequisite order has
  no `last_confirmed_at` (nobody ever confirmed it), so it cannot be dated. Those
  are returned in `unschedulable` with a reason instead of being dropped: a queue
  that hides what it cannot schedule looks complete when it is not.
* **No mixed purposes.** `not_mastered` and `unassessed` items are counted and
  excluded: those belong to "what to learn", not "what to review". Merging the two
  lists is how a review queue turns into a second curriculum.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from ai.knowledge import (
    Edge,
    Item,
    KnowledgeState,
    StateValue,
)

#: Re-check intervals by how much independent evidence an item already has. The
#: first number applies to one confirmation, the second to two, the third to
#: three or more — more evidence earns a longer leash, which is the whole point of
#: retrieval practice rather than a fixed calendar.
REVIEW_INTERVAL_DAYS: tuple[int, int, int] = (7, 30, 90)

#: How many items a day may be put in front of a learner (§07).
MAX_REVIEW_PER_DAY = 8

#: Neutral until P2 ships item parameters. Named, not inlined, so the day it stops
#: being 1.0 is a one-line change with a date attached.
DEFAULT_DIFFICULTY = 1.0


def interval_for(
    evidence_count: int, intervals: tuple[int, int, int] = REVIEW_INTERVAL_DAYS
) -> int:
    """Days until this item is due again, from the evidence behind it.

    Clamped rather than interpolated: there is no evidence for a curve, and a
    smooth function would imply precision nobody measured.
    """
    if evidence_count <= 1:
        return intervals[0]
    if evidence_count == 2:
        return intervals[1]
    return intervals[2]


@dataclass(frozen=True)
class ReviewCandidate:
    """One item that is due, with the facts its position was computed from.

    `reasons` is what the inspector shows verbatim, and every line in it is a
    count or a date — never a probability, and never an adjective about the
    learner.
    """

    item_id: str
    label: str
    last_confirmed_at: datetime | None
    interval_days: int
    due_at: datetime
    overdue_days: float
    dependents: int
    difficulty: float
    score: float
    evidence_count: int
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Unschedulable:
    """A mastered item the queue cannot date, and why.

    Only one cause exists today, and it is structural rather than a bug: the value
    came from the prerequisite order, so there is no confirmation to anchor an
    interval to. Listing them is how the product avoids appearing to have checked
    something it never scheduled.
    """

    item_id: str
    label: str
    reason: str


@dataclass
class ReviewQueue:
    """Today's re-checks. A read; holding it changes nothing."""

    generated_at: datetime
    items: list[ReviewCandidate] = field(default_factory=list)
    unschedulable: list[Unschedulable] = field(default_factory=list)
    #: Counted, not silently skipped: these belong to "to learn", not "to review".
    not_mastered: int = 0
    unassessed: int = 0
    #: Due but past the daily cap. Reported so the queue can say "还有 N 项".
    deferred: int = 0

    @property
    def due_total(self) -> int:
        return len(self.items) + self.deferred


def build_review_queue(
    state: KnowledgeState,
    items: Sequence[Item],
    edges: Sequence[Edge],
    now: datetime,
    *,
    per_day: int = MAX_REVIEW_PER_DAY,
    difficulty: Mapping[str, float] | None = None,
    intervals: tuple[int, int, int] = REVIEW_INTERVAL_DAYS,
) -> ReviewQueue:
    """Derive today's queue. Pure: same inputs, same order, every time.

    `difficulty` is a lookup rather than a model: P2 will fill it from item
    parameters, and until then the default applies. Passing it in keeps this
    module from growing a second source of truth about item hardness.
    """
    moment = now if now.tzinfo is not None else now.replace(tzinfo=UTC)
    active = [item for item in items if item.active]
    active_ids = {item.id for item in active}
    labels = {item.id: (item.label or item.id) for item in active}

    dependents: dict[str, int] = {}
    for edge in edges:
        if edge.prerequisite_id in active_ids and edge.dependent_id in active_ids:
            dependents[edge.prerequisite_id] = dependents.get(edge.prerequisite_id, 0) + 1

    queue = ReviewQueue(generated_at=moment)
    due: list[ReviewCandidate] = []

    for item in active:
        status = state.statuses.get(item.id)
        if status is None:
            continue
        if status.value is StateValue.NOT_MASTERED:
            queue.not_mastered += 1
            continue
        if status.value is StateValue.UNASSESSED:
            queue.unassessed += 1
            continue

        if status.last_confirmed_at is None:
            # Mastered with no clock: the value came from the order, not from a
            # confirmation. There is nothing to schedule, and pretending otherwise
            # would put a fabricated date in front of a learner.
            queue.unschedulable.append(
                Unschedulable(
                    item_id=item.id,
                    label=labels[item.id],
                    reason="由先修关系推出，没有确认时间，无法排期",
                )
            )
            continue

        confirmed = (
            status.last_confirmed_at
            if status.last_confirmed_at.tzinfo is not None
            else status.last_confirmed_at.replace(tzinfo=UTC)
        )
        span = interval_for(status.evidence_count, intervals)
        due_at = confirmed + timedelta(days=span)
        overdue = (moment - due_at).total_seconds() / 86400.0
        if overdue <= 0:
            continue

        dependents_count = dependents.get(item.id, 0)
        hard = difficulty.get(item.id, DEFAULT_DIFFICULTY) if difficulty else DEFAULT_DIFFICULTY
        score = overdue * (1 + dependents_count) * hard
        due.append(
            ReviewCandidate(
                item_id=item.id,
                label=labels[item.id],
                last_confirmed_at=confirmed,
                interval_days=span,
                due_at=due_at,
                overdue_days=overdue,
                dependents=dependents_count,
                difficulty=hard,
                score=score,
                evidence_count=status.evidence_count,
                reasons=_reasons(
                    overdue=overdue,
                    interval=span,
                    evidence_count=status.evidence_count,
                    dependents=dependents_count,
                    difficulty=hard,
                ),
            )
        )

    # Deterministic: score first, then the label, so two runs over the same data
    # cannot disagree and a test can assert an exact order.
    due.sort(key=lambda row: (-row.score, row.label))
    queue.items = due[:per_day]
    queue.deferred = max(0, len(due) - per_day)
    return queue


def _reasons(
    *,
    overdue: float,
    interval: int,
    evidence_count: int,
    dependents: int,
    difficulty: float,
) -> tuple[str, ...]:
    """The facts behind this item's position, in descending usefulness.

    Every line is checkable against the database, which is what makes "凭什么"
    answerable. No percentage appears anywhere, because none has been calibrated.
    """
    reasons = [
        f"已过期 {overdue:.0f} 天（上次确认后 {interval} 天到期）",
        f"共有 {evidence_count} 条可计证据",
    ]
    if dependents:
        reasons.append(f"有 {dependents} 项直接依赖它")
    if difficulty != DEFAULT_DIFFICULTY:
        reasons.append(f"难度系数 {difficulty:g}（来自题目参数，尚未校准）")
    return tuple(reasons)
