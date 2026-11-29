"""The course scheduling handoff doc's computed samples, reproduced exactly:
8 first plans, 5 replans and both step-by-step walkthroughs."""

import pytest

from services.course_scheduling.algorithm import (
    Slot,
    ideal_amounts,
    ideal_days,
    place,
    plan,
    water_level,
)
from services.course_scheduling.periods import end_date_for, study_days
from tests.course_scheduling.samples import day, end, load, offset, samples

WEEKDAYS = [0, 1, 2, 3, 4]


def _plan(weights: list[float], start: int, end_offset: int | None, load_name: str):  # noqa: ANN202
    return plan(
        weights,
        start=day(start),
        end=end(end_offset),
        study_weekdays=samples()["study_weekdays"],
        load=load(load_name),
        comfort=samples()["comfort"],
    )


@pytest.mark.parametrize("case", samples()["first"], ids=lambda c: f"{c['load']}-{c['period']}")
def test_first_plans_match_doc(case: dict) -> None:
    result = _plan(samples()["weights"], case["start"], case["end"], case["load"])
    assert [offset(d) for d in result.dates] == case["days"]
    assert result.peak == case["peak"]


def test_first_plans_cover_all_eight_rows() -> None:
    assert len(samples()["first"]) == 8


@pytest.mark.parametrize("case", samples()["relevel"], ids=lambda c: c["key"])
def test_replans_match_doc(case: dict) -> None:
    result = _plan(case["weights"], case["start"], case["end"], case["load"])
    assert [offset(d) for d in result.dates] == case["days"]
    assert result.peak == case["peak"]


def test_replan_a_keeps_lessons_3_to_7_on_their_days() -> None:
    lin = samples()["lin_plan"]["days"]
    first_case = next(c for c in samples()["relevel"] if c["key"] == "甲")
    assert samples()["a_same"] is True
    assert first_case["days"][1:] == lin[2:]


def test_lin_and_math_month_plans_match_doc() -> None:
    lin = _plan(samples()["weights"], 0, 29, "none")
    assert [offset(d) for d in lin.dates] == samples()["lin_plan"]["days"]
    with_math = _plan(samples()["weights"], 0, 29, "math")
    assert [offset(d) for d in with_math.dates] == samples()["with_math_one_month"]["days"]


def test_walkthrough_two_weeks_with_maths() -> None:
    walk = samples()["walkthrough_two_weeks_math"]
    weights = samples()["weights"]
    existing = load("math")
    slots = [Slot(d, existing.get(d, 0.0)) for d in study_days(day(walk["start"]), day(walk["end"]), WEEKDAYS)]
    assert [{"day": offset(s.day), "existing": s.existing} for s in slots] == walk["slots"]
    assert water_level([s.existing for s in slots], sum(weights)) == walk["level"]
    assert ideal_amounts(weights, slots) == walk["ideal_amounts"]
    assert ideal_days(weights, slots) == walk["ideal_days"]
    placement = place(weights, slots)
    assert [offset(slots[j].day) for j in placement] == walk["days"]
    totals = [s.existing + sum(w for w, j in zip(weights, placement) if j == index) for index, s in enumerate(slots)]
    assert totals == walk["totals"]
    flat = 0.0
    for total in totals:
        flat += total**2
    assert flat == walk["flat"] == 82
    result = _plan(weights, walk["start"], walk["end"], "math")
    assert result.peak == walk["peak"]


def test_walkthrough_unlimited_physics_only() -> None:
    walk = samples()["walkthrough_unlimited"]
    result = _plan(samples()["weights"], walk["start"], None, "none")
    assert [list(t) for t in result.tried] == walk["tried"] == [[3, 7], [4, 5]]
    assert [offset(d) for d in result.dates] == walk["days"]
    assert result.peak == walk["peak"]


def test_end_dates_follow_the_period_lengths() -> None:
    params = {"two_weeks_days": samples()["two_weeks_days"], "one_month_days": samples()["one_month_days"]}
    assert end_date_for("two_weeks", start=day(0), deadline=None, **params) == day(13)
    assert end_date_for("one_month", start=day(0), deadline=None, **params) == day(29)
    assert end_date_for("until_date", start=day(0), deadline=day(4), **params) == day(4)
    assert end_date_for("unlimited", start=day(0), deadline=None, **params) is None
    ends = {c["period"]: c["end"] for c in samples()["first"]}
    assert ends["2 周"] == 13 and ends["1 个月"] == 29
