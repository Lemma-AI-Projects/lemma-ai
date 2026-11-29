"""The scheduling algorithm (排期算法), ported line for line from the course
scheduling handoff doc's code: pour the lessons' weight like water into the
emptiest days to get each lesson's ideal day, then place whole lessons by
dynamic programming, comparing (flatness, nearness) lexicographically. Pure
and deterministic: no database, no clock, no AI.

Used by preview, placement and replanning alike. Replacing the algorithm
means replacing plan_dates.

Weights may be fractional (a half-finished lesson counts only what is left).
Sums run one term at a time in the doc's order (not Python's compensated
sum()), so results match the doc's JavaScript to the last bit.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from itertools import islice
from typing import NamedTuple

from services.course_scheduling.periods import study_days, study_days_from

# Two numbers closer than this are equal (part of the algorithm's definition).
EPS = 1e-9


class Slot(NamedTuple):
    """One available study day and the load already on it."""

    day: date
    existing: float


def _sum(values: Sequence[float]) -> float:
    total = 0.0
    for value in values:
        total += value
    return total


def water_level(existing: Sequence[float], total: float) -> float:
    """水位: the height at which pouring `total` into the emptiest days levels
    them exactly."""
    ordered = sorted(existing)
    acc = 0.0
    for k in range(1, len(ordered) + 1):
        acc += ordered[k - 1]
        level = (total + acc) / k
        if k == len(ordered) or level <= ordered[k]:
            return level
    return 0.0


def ideal_amounts(weights: Sequence[float], slots: Sequence[Slot]) -> list[float]:
    """理想量 per slot: max(0, water level − existing load)."""
    level = water_level([slot.existing for slot in slots], _sum(weights))
    return [max(0.0, level - slot.existing) for slot in slots]


def ideal_days(weights: Sequence[float], slots: Sequence[Slot]) -> list[int]:
    """理想日: for each lesson in order, the index of the first slot whose
    cumulative ideal amount exceeds the weight of the lessons before it
    (the last slot when none does)."""
    cumulative: list[float] = []
    running = 0.0
    for amount in ideal_amounts(weights, slots):
        running += amount
        cumulative.append(running)
    before = 0.0
    out: list[int] = []
    for weight in weights:
        j = next((i for i, value in enumerate(cumulative) if value > before + EPS), -1)
        if j < 0:
            j = len(slots) - 1
        before += weight
        out.append(j)
    return out


def place(weights: Sequence[float], slots: Sequence[Slot]) -> list[int]:
    """落课: the slot index of each lesson, order kept, minimising first the
    sum of squared day totals, then the sum of squared distances to the ideal
    day. Ties keep the arrangement tried first (k from i downwards)."""
    n, m = len(weights), len(slots)
    prefix = [0.0]
    for weight in weights:
        prefix.append(prefix[-1] + weight)
    target = ideal_days(weights, slots)
    flat = [[math.inf] * (n + 1) for _ in range(m + 1)]
    near = [[math.inf] * (n + 1) for _ in range(m + 1)]
    came = [[0] * (n + 1) for _ in range(m + 1)]
    flat[0][0] = 0.0
    near[0][0] = 0.0
    for j in range(1, m + 1):
        existing = slots[j - 1].existing
        for i in range(n + 1):
            far = 0.0
            for k in range(i, -1, -1):
                if k < i:
                    far += (j - 1 - target[k]) ** 2
                if flat[j - 1][k] == math.inf:
                    continue
                load = existing + prefix[i] - prefix[k]
                a = flat[j - 1][k] + load * load
                b = near[j - 1][k] + far
                if a < flat[j][i] - EPS or (abs(a - flat[j][i]) < EPS and b < near[j][i] - EPS):
                    flat[j][i] = a
                    near[j][i] = b
                    came[j][i] = k
    out = [0] * n
    i = n
    for j in range(m, 0, -1):
        k = came[j][i]
        for x in range(k, i):
            out[x] = j - 1
        i = k
    return out


def peak_of(weights: Sequence[float], slots: Sequence[Slot], placement: Sequence[int]) -> float:
    """最忙的一天: the largest day total among the slots that got lessons."""
    added: dict[int, float] = {}
    for i, j in enumerate(placement):
        added[j] = added.get(j, 0.0) + weights[i]
    return max(slots[j].existing + value for j, value in sorted(added.items()))


@dataclass
class Plan:
    """排期 result: one date per lesson, the peak day total, the slots used,
    and (no end date) every day count tried with its peak."""

    dates: list[date]
    peak: float
    slots: list[Slot]
    tried: list[tuple[int, float]] = field(default_factory=list)


def plan(
    weights: Sequence[float],
    *,
    start: date,
    end: date | None,
    study_weekdays: Sequence[int],
    load: Mapping[date, float],
    comfort: float,
) -> Plan:
    """排期, as plan_dates but with the doc's intermediate results."""
    if comfort <= 0:
        raise ValueError("comfort load must be positive")
    if not weights:
        return Plan(dates=[], peak=0.0, slots=[])
    fixed = (
        [Slot(day, load.get(day, 0.0)) for day in study_days(start, end, study_weekdays)]
        if end is not None
        else []
    )
    if fixed:
        placement = place(weights, fixed)
        return Plan(
            dates=[fixed[j].day for j in placement],
            peak=peak_of(weights, fixed, placement),
            slots=fixed,
        )

    # No end date, or the end date has already passed.
    days = study_days_from(start, study_weekdays)
    available: list[Slot] = []

    def first(count: int) -> list[Slot]:
        while len(available) < count:
            day = next(days)
            available.append(Slot(day, load.get(day, 0.0)))
        return available[:count]

    total = _sum(weights)
    m0 = 0
    room = 0.0
    while room < total - EPS:
        room += max(0.0, comfort - first(m0 + 1)[m0].existing)
        m0 += 1
    best: tuple[list[int], float, int] | None = None
    tried: list[tuple[int, float]] = []
    for m in range(max(m0, 1), max(m0, 1) + len(weights) + 1):
        slots = first(m)
        placement = place(weights, slots)
        peak = peak_of(weights, slots, placement)
        tried.append((m, peak))
        if best is None or peak < best[1] - EPS:
            best = (placement, peak, m)
        if peak <= comfort + EPS:
            break
    assert best is not None
    placement, peak, m = best
    slots = list(islice(available, m))
    return Plan(dates=[slots[j].day for j in placement], peak=peak, slots=slots, tried=tried)


def plan_dates(
    weights: Sequence[float],
    *,
    start: date,
    end: date | None,
    study_weekdays: Sequence[int],
    load: Mapping[date, float],
    comfort: float,
) -> list[date]:
    """排期: one planned date per lesson, in lesson order.

    With an end date and at least one study day between start and end: place
    into those days. Otherwise (no end date, or the end date already passed):
    find the smallest m whose first m study days have room for the total
    weight below `comfort`, then try m .. m + number of lessons days, keep
    the arrangement with the lowest peak, and stop as soon as the peak is at
    most `comfort`. Study days are generated as far ahead as needed (the
    doc's code looked 400 days ahead; existing load is finite, so this always
    ends).

    The result always satisfies: one date per lesson; earlier lessons never
    later than later ones; every date a study day not before start; with an
    end date in use, none after it.
    """
    return plan(
        weights, start=start, end=end, study_weekdays=study_weekdays, load=load, comfort=comfort
    ).dates
