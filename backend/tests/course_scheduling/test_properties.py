"""Properties of the scheduling algorithm on generated inputs.

- The four results the doc says must always hold (结果必须满足), on random
  lessons, study days, existing load and end dates (fixed seed).
- On small inputs, 落课 finds the best (flatness, nearness) pair over every
  order-keeping arrangement. Only the two numbers are compared: equally good
  arrangements may differ.
"""

import random
from datetime import date, timedelta
from itertools import combinations_with_replacement

from services.course_scheduling.algorithm import EPS, Slot, ideal_days, place, plan

START = date(2026, 11, 30)


def _random_case(rng: random.Random) -> dict:
    lessons = rng.randint(1, 9)
    weights = [rng.choice([1, 2, 3, 4, 5, 0.5, 1.5, 2.5]) for _ in range(lessons)]
    weekdays = sorted(rng.sample(range(7), rng.randint(1, 7)))
    load = {START + timedelta(days=d): float(rng.randint(1, 8)) for d in rng.sample(range(60), rng.randint(0, 20))}
    end = None if rng.random() < 0.35 else START + timedelta(days=rng.randint(-5, 45))
    start = START + timedelta(days=rng.randint(0, 6))
    return {"weights": weights, "weekdays": weekdays, "load": load, "end": end, "start": start}


def test_results_always_satisfy_the_four_rules() -> None:
    rng = random.Random(20261130)
    for _ in range(400):
        case = _random_case(rng)
        dates = plan(
            case["weights"],
            start=case["start"],
            end=case["end"],
            study_weekdays=case["weekdays"],
            load=case["load"],
            comfort=6,
        ).dates
        assert len(dates) == len(case["weights"]), case
        assert all(a <= b for a, b in zip(dates, dates[1:])), case
        assert all(d.weekday() in case["weekdays"] and d >= case["start"] for d in dates), case
        end_in_use = case["end"] is not None and any(
            (case["start"] + timedelta(days=i)).weekday() in case["weekdays"]
            for i in range((case["end"] - case["start"]).days + 1)
        )
        if end_in_use:
            assert all(d <= case["end"] for d in dates), case


def _score(weights: list[float], slots: list[Slot], placement: list[int], target: list[int]) -> tuple[float, float]:
    flat = 0.0
    for j, slot in enumerate(slots):
        total = slot.existing + sum(w for w, at in zip(weights, placement) if at == j)
        flat += total * total
    near = float(sum((at - target[i]) ** 2 for i, at in enumerate(placement)))
    return flat, near


def _better(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return a[0] < b[0] - EPS or (abs(a[0] - b[0]) < EPS and a[1] < b[1] - EPS)


def test_placement_is_optimal_on_small_inputs() -> None:
    rng = random.Random(7)
    for _ in range(300):
        lessons = rng.randint(1, 5)
        days = rng.randint(1, 5)
        weights = [rng.choice([1, 2, 3, 0.5, 2.5]) for _ in range(lessons)]
        slots = [Slot(START + timedelta(days=i), float(rng.choice([0, 0, 1, 3, 4]))) for i in range(days)]
        target = ideal_days(weights, slots)
        best: tuple[float, float] | None = None
        for arrangement in combinations_with_replacement(range(days), lessons):
            score = _score(weights, slots, list(arrangement), target)
            if best is None or _better(score, best):
                best = score
        got = _score(weights, slots, place(weights, slots), target)
        assert best is not None
        assert abs(got[0] - best[0]) < EPS and abs(got[1] - best[1]) < EPS, (weights, slots, got, best)
