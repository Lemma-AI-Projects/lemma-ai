"""The course library handoff doc's samples (fixtures/handoff_samples.json,
written by scripts/export_handoff_samples.py) as library input types."""

import json
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any

from services.course_library import ChapterInput, LessonInput, SyllabusInput, UnitInput

_FIXTURE = Path(__file__).parent / "fixtures" / "handoff_samples.json"


@cache
def samples() -> dict[str, Any]:
    return json.loads(_FIXTURE.read_text("utf-8"))


def names() -> list[str]:
    return list(samples()["names"])


def edges() -> list[tuple[str, str]]:
    return [(a, b) for a, b in samples()["edges"]]


def syllabus(
    edit: Callable[[str, list[str]], list[str]] = lambda title, points: points,
) -> SyllabusInput:
    """Xiao Lin's syllabus; `edit(title, points)` may change a lesson's points."""
    raw = samples()["syllabus"]
    return SyllabusInput(
        name=raw["name"],
        chapters=[
            ChapterInput(
                name=chapter["name"],
                units=[
                    UnitInput(
                        name=unit["name"],
                        lessons=[
                            LessonInput(
                                title=lesson["title"],
                                goal=lesson["goal"],
                                points=edit(lesson["title"], list(lesson["kps"])),
                            )
                            for lesson in unit["lessons"]
                        ],
                    )
                    for unit in chapter["units"]
                ],
            )
            for chapter in raw["chapters"]
        ],
    )
