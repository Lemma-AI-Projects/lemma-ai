"""Data written as text for the AI: 课程需求, the point list, a map by name,
the gaps. Pure. Only data lives here; every instruction to the model is in
ai/prompts/templates/.

Strings are written as JSON strings, so a quote inside the user's words
cannot break the layout; for plain text that is the doc's "…" form.
"""

import json

from services.course_builder.cross_check import Gap
from services.course_library import KnowledgeMapInput, QAPair


def _s(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def need_text(original: str, pairs: list[QAPair]) -> str:
    """课程需求: 原话, then every pair in order (doc needText)."""
    rows = "\n".join(f"    [{_s(p.question)}: {_s(p.answer)}]," for p in pairs)
    return f"课程需求 = {{\n  原话: {_s(original)},\n  问答对: [\n{rows}\n  ]\n}}"


def names_text(points: list[str]) -> str:
    """The point list for redrawing edges, four names per row."""
    rows = [
        "  " + ", ".join(_s(name) for name in points[i : i + 4]) + ","
        for i in range(0, len(points), 4)
    ]
    return "知识点名单 = [\n" + "\n".join(rows) + "\n]"


def map_text(knowledge_map: KnowledgeMapInput) -> str:
    """A map by name for the syllabus AI (doc draftText layout)."""
    rows = [
        "    " + ", ".join(_s(name) for name in knowledge_map.points[i : i + 4]) + ","
        for i in range(0, len(knowledge_map.points), 4)
    ]
    edges = [
        f"    {{ 先: {_s(edge.before)}, 后: {_s(edge.after)} }},"
        for edge in knowledge_map.edges
    ]
    return (
        "知识地图 = {\n  知识点: [\n"
        + "\n".join(rows)
        + "\n  ],\n  连线: [\n"
        + "\n".join(edges)
        + "\n  ]\n}"
    )


def map_answer_json(knowledge_map: KnowledgeMapInput) -> str:
    """图一 as the drawing AI's own answer (its output structure), for
    handing the gaps back to it."""
    return json.dumps(
        {
            "points": list(knowledge_map.points),
            "edges": [{"before": e.before, "after": e.after} for e in knowledge_map.edges],
        },
        ensure_ascii=False,
    )


def gap_text(gap: Gap) -> str:
    if gap.kind == "方向相反":
        return f"方向相反：{gap.a}、{gap.b}"
    return f"{gap.kind}：{gap.a} → {gap.b}"


def gaps_text(gaps: list[Gap]) -> str:
    """Every gap, numbered from 1, with its three choices (cross_check.ruling_of)."""
    return "\n".join(
        f"第 {number} 条：{gap_text(gap)}\n"
        f"  A. {gap.a} → {gap.b}\n"
        f"  B. {gap.b} → {gap.a}\n"
        "  C. 不连"
        for number, gap in enumerate(gaps, start=1)
    )
