"""The schedule system handoff doc's samples (fixtures/handoff_samples.json,
written by scripts/export_handoff_samples.py) as schedule types.

Day 0 of the doc is the Monday BASE; the physics course placed its tasks
before the (fictional) maths course.
"""

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any

from services.schedule import SourceRef, Task

_FIXTURE = Path(__file__).parent / "fixtures" / "handoff_samples.json"

BASE = date(2026, 11, 30)  # a Monday
USER = uuid.UUID("22222222-2222-2222-2222-222222222222")
SOURCES = {
    "物理": SourceRef(kind="course", id="9c41e07b"),
    "数学": SourceRef(kind="course", id="5d20b6f3"),
}
FIRST_PLACED = {
    SOURCES["物理"]: datetime(2026, 11, 30, 9, 0, tzinfo=UTC),
    SOURCES["数学"]: datetime(2026, 11, 30, 9, 5, tzinfo=UTC),
}


@cache
def samples() -> dict[str, Any]:
    return json.loads(_FIXTURE.read_text("utf-8"))


def day(offset: int) -> date:
    return BASE + timedelta(days=offset)


def tasks(name: str) -> list[Task]:
    """tasks_start / tasks_sat_before / tasks_sat_after as Task objects."""
    start = {(t["course"], t["number"]): t["day"] for t in samples()["tasks_start"]}
    out = []
    for raw in samples()[name]:
        source = SOURCES[raw["course"]]
        out.append(
            Task(
                id=uuid.uuid5(uuid.NAMESPACE_URL, f"{raw['course']}/{raw['number']}"),
                user_id=USER,
                source=source,
                item_ref=f"{raw['course']}-{raw['number']}",
                title=raw["title"],
                weight=raw["weight"],
                sequence=raw["number"],
                planned_date=day(raw["day"]),
                original_planned_date=day(start[(raw["course"], raw["number"])]),
                overdue_policy="replan_by_source",
                progress=raw["progress"],
                completed_at=FIRST_PLACED[source] if raw["progress"] >= 1 else None,
                created_at=FIRST_PLACED[source],
            )
        )
    return out
