"""The sentence-to-schedule handoff doc's samples (fixtures/handoff_samples.json,
written by scripts/export_handoff_samples.py) as builder types."""

import json
from functools import cache
from pathlib import Path
from typing import Any

from services.course_builder import texts
from services.course_builder.types import (
    ChapterOutput,
    DrawOutput,
    LessonOutput,
    MapEdge,
    SyllabusOutput,
    UnitOutput,
)
from services.course_library import EdgeInput, KnowledgeMapInput, QAPair

_FIXTURE = Path(__file__).parent / "fixtures" / "handoff_samples.json"


@cache
def samples() -> dict[str, Any]:
    return json.loads(_FIXTURE.read_text("utf-8"))


def rows(who: str, step: str) -> list[dict[str, Any]]:
    return [r for r in samples()["questionnaires"][who]["rows"] if r["step"] == step]


def questionnaire(who: str, step: str) -> list[dict[str, Any]]:
    """One of the doc's two rounds as questionnaire questions (the
    ask_questionnaire payload's shape)."""
    return [{"title": r["question"], "options": r["options"]} for r in rows(who, step)]


def answers(who: str, step: str) -> list[str]:
    """The doc user's answer to each question of one round, in order."""
    return [r["answer"] for r in rows(who, step)]


def stated(who: str) -> dict[str, Any]:
    """What the doc's AI wrote from the user's own words, as one
    write_course_slots call: the slots it covers, the rest as extras."""
    found = rows(who, "① AI 写")
    return {
        "slots": [{"slot": r["slot"], "answer": r["answer"]} for r in found if r["slot"]],
        "extras": [{"question": r["question"], "answer": r["answer"]} for r in found if not r["slot"]],
    }


def asked_slots(who: str) -> list[str]:
    """The slots the doc's first round asks, in the order of its questions."""
    return [r["slot"] for r in rows(who, "② 第一轮")]


def from_questions(who: str, questionnaire_number: int = 1) -> dict[str, Any]:
    """The write_course_slots call that fills the first round's slots from
    the answers to that questionnaire (题号 <n>.1, <n>.2, ...)."""
    return {
        "slots": [
            {"slot": slot, "from_question": f"{questionnaire_number}.{position}"}
            for position, slot in enumerate(asked_slots(who), start=1)
        ]
    }


def draw_output(which: str) -> DrawOutput:
    return DrawOutput(points=names(), edges=[MapEdge(before=a, after=b) for a, b in edges(which)])


def need_text(original: str, pairs: list[QAPair]) -> str:
    return texts.need_text(original, pairs)


def names() -> list[str]:
    return list(samples()["names"])


def edges(which: str) -> list[tuple[str, str]]:
    return [(e["before"], e["after"]) for e in samples()["edges"][which]]


def knowledge_map(which: str) -> KnowledgeMapInput:
    return KnowledgeMapInput(
        points=names(),
        edges=[EdgeInput(before=a, after=b) for a, b in edges(which)],
    )


def syllabus_output(key: str = "syllabus") -> SyllabusOutput:
    raw = samples()[key]
    return SyllabusOutput(
        name=raw["name"],
        chapters=[
            ChapterOutput(
                name=c["name"],
                units=[
                    UnitOutput(
                        name=u["name"],
                        lessons=[
                            LessonOutput(title=l["title"], goal=l["goal"], points=l["kps"])
                            for l in u["lessons"]
                        ],
                    )
                    for u in c["units"]
                ],
            )
            for c in raw["chapters"]
        ],
    )
