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
    FollowupOutput,
    FollowupQuestion,
    IntakeOutput,
    IntakePair,
    IntakeQuestion,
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


def intake_output(who: str) -> IntakeOutput:
    """What the intake AI would have handed back for the doc's sample."""
    return IntakeOutput(
        pairs=[
            IntakePair(question=r["question"], answer=r["answer"], slot=r["slot"] or None)
            for r in rows(who, "① AI 写")
        ],
        questions=[
            IntakeQuestion(question=r["question"], options=r["options"], slot=r["slot"])
            for r in rows(who, "② 第一轮")
        ],
    )


def followup_output(who: str) -> FollowupOutput:
    return FollowupOutput(
        questions=[
            FollowupQuestion(question=r["question"], options=r["options"])
            for r in rows(who, "④ 第二轮")
        ]
    )


def intake_without(slot: str) -> IntakeOutput:
    """Xiao Lin's intake with one slot's question dropped (check one fails)."""
    intake = intake_output("lin")
    intake.questions = [q for q in intake.questions if q.slot != slot]
    return intake


def all_slots_written() -> IntakeOutput:
    """Every fixed slot written as a pair: round 1 has no question."""
    intake = intake_output("lin")
    return IntakeOutput(
        pairs=[
            *intake.pairs,
            IntakePair(question="学到什么程度", answer="会做课本上的常规题", slot="深度"),
            IntakePair(question="现在会多少", answer="初中物理还记得", slot="起点"),
            IntakePair(question="讲解风格", answer="多举生活里的例子", slot="讲解风格"),
        ],
        questions=[],
    )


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
