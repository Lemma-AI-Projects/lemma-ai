"""Data written as text for the AI: 课程需求 and a map by name. Pure. Only
data lives here; every instruction to the model is in ai/prompts/templates/.

Strings are written as JSON strings, so a quote inside the user's words
cannot break the layout; for plain text that is the doc's "…" form.
"""

import json

from services.course_library import KnowledgeMapInput, QAPair


def _s(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def need_text(original: str, pairs: list[QAPair]) -> str:
    """课程需求: 原话, then every pair in order (doc needText)."""
    rows = "\n".join(f"    [{_s(p.question)}: {_s(p.answer)}]," for p in pairs)
    return f"课程需求 = {{\n  原话: {_s(original)},\n  问答对: [\n{rows}\n  ]\n}}"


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
