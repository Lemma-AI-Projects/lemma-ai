"""The course scheduling handoff doc's samples (fixtures/handoff_samples.json,
written by scripts/export_handoff_samples.py). Day 0 is the Monday BASE."""

import json
from datetime import date, timedelta
from functools import cache
from pathlib import Path
from typing import Any

_FIXTURE = Path(__file__).parent / "fixtures" / "handoff_samples.json"

BASE = date(2026, 11, 30)  # a Monday


@cache
def samples() -> dict[str, Any]:
    return json.loads(_FIXTURE.read_text("utf-8"))


def day(offset: int) -> date:
    return BASE + timedelta(days=offset)


def offset(value: date) -> int:
    return (value - BASE).days


def load(name: str) -> dict[date, float]:
    """"none" or "math" (the fictional maths course's existing load)."""
    if name == "none":
        return {}
    return {day(int(k)): float(v) for k, v in samples()["math_load"].items()}


def end(value: int | None) -> date | None:
    return None if value is None else day(value)
