"""The sentence-to-schedule handoff doc's samples (fixtures/handoff_samples.json,
written by scripts/export_handoff_samples.py) as builder types."""

import json
from functools import cache
from pathlib import Path
from typing import Any

from services.course_builder import AnsweredQuestion, StatedPair, texts
from services.course_builder.types import (
    ChapterOutput,
    DrawOutput,
    LessonOutput,
    MapEdge,
    RedrawOutput,
    RulingAnswer,
    RulingOutput,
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


def written(who: str) -> list[StatedPair]:
    """The pairs the doc's AI wrote from the user's words, as the course
    chat hands them over (start_course_generation's written)."""
    return [
        StatedPair(question=r["question"], answer=r["answer"], slot=r["slot"] or None)
        for r in rows(who, "① AI 写")
    ]


def questionnaire(who: str, step: str) -> list[dict[str, Any]]:
    """One of the doc's two rounds as questionnaire questions (the
    ask_questionnaire payload's shape)."""
    return [
        {"title": r["question"], "options": r["options"], **({"slot": r["slot"]} if r["slot"] else {})}
        for r in rows(who, step)
    ]


def answers(who: str, step: str) -> list[str]:
    """The doc user's answer to each question of one round, in order."""
    return [r["answer"] for r in rows(who, step)]


def answered(who: str) -> list[AnsweredQuestion]:
    """Both of the doc's rounds, answered as the doc's user did."""
    return [
        AnsweredQuestion(title=r["question"], answers=[r["answer"]], slot=r["slot"] or None)
        for r in [*rows(who, "② 第一轮"), *rows(who, "④ 第二轮")]
    ]


def draw_output(which: str) -> DrawOutput:
    return DrawOutput(points=names(), edges=[MapEdge(before=a, after=b) for a, b in edges(which)])


def redraw_output(which: str) -> RedrawOutput:
    return RedrawOutput(edges=[MapEdge(before=a, after=b) for a, b in edges(which)])


def ruling(*choices: str) -> RulingOutput:
    """Answers for gaps 1, 2, ... in order. The doc's ruling is A, A, C."""
    return RulingOutput(
        answers=[RulingAnswer(gap=i, choice=c) for i, c in enumerate(choices, start=1)]  # type: ignore[arg-type]
    )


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
