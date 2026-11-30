"""交叉核对: compare 图一 with the redrawn 图二, read the ruling, settle 图一.
Pure. reaches / diff / settle follow the doc's code line for line.
"""

from dataclasses import dataclass
from typing import Literal

from services.course_builder.types import RulingAnswer, RulingChoice
from services.course_library import EdgeInput, KnowledgeMapInput

Edge = tuple[str, str]  # (before, after)
GapKind = Literal["方向相反", "只有图一有", "只有图二有"]


@dataclass(frozen=True)
class Gap:
    """方向相反: a → b is 图一's direction. 只有图X有: the edge a → b."""

    kind: GapKind
    a: str
    b: str


def edges_of(knowledge_map: KnowledgeMapInput) -> list[Edge]:
    return [(edge.before, edge.after) for edge in knowledge_map.edges]


def with_edges(knowledge_map: KnowledgeMapInput, edges: list[Edge]) -> KnowledgeMapInput:
    return KnowledgeMapInput(
        points=list(knowledge_map.points),
        edges=[EdgeInput(before=a, after=b) for a, b in edges],
    )


def reaches(edges: list[Edge], a: str, b: str) -> bool:
    """On this map, can one walk from a to b along the edges."""
    seen: list[str] = []
    todo = [a]
    while todo:
        k = todo.pop()
        for x, y in edges:
            if x != k or y in seen:
                continue
            if y == b:
                return True
            seen.append(y)
            todo.append(y)
    return False


def diff(one: list[Edge], two: list[Edge]) -> list[Gap]:
    """比对: the gaps between 图一 and 图二."""
    out: list[Gap] = []

    def noted(a: str, b: str) -> bool:
        return any(
            g.kind == "方向相反" and ((g.a == a and g.b == b) or (g.a == b and g.b == a))
            for g in out
        )

    for a, b in one:
        if reaches(two, b, a):
            if not noted(a, b):
                out.append(Gap("方向相反", a, b))
        elif not reaches(two, a, b):
            out.append(Gap("只有图一有", a, b))
    for a, b in two:
        if reaches(one, b, a):
            if not noted(a, b):
                out.append(Gap("方向相反", b, a))
        elif not reaches(one, a, b):
            out.append(Gap("只有图二有", a, b))
    return out


def ruling_of(gap: Gap, choice: RulingChoice) -> Edge | None:
    """A = a → b, B = b → a, C = 不连."""
    if choice == "A":
        return (gap.a, gap.b)
    if choice == "B":
        return (gap.b, gap.a)
    return None


def ruling_problems(gap_count: int, answers: list[RulingAnswer]) -> list[str]:
    """Every gap answered exactly once, and only gaps that exist."""
    problems: list[str] = []
    counts: dict[int, int] = {}
    for answer in answers:
        if not 1 <= answer.gap <= gap_count:
            problems.append(f"没有第 {answer.gap} 条分歧（一共 {gap_count} 条）")
        else:
            counts[answer.gap] = counts.get(answer.gap, 0) + 1
    for number in range(1, gap_count + 1):
        count = counts.get(number, 0)
        if count == 0:
            problems.append(f"第 {number} 条分歧没有回答")
        elif count > 1:
            problems.append(f"第 {number} 条分歧回答了 {count} 次")
    return problems


def rulings_from(gaps: list[Gap], answers: list[RulingAnswer]) -> dict[int, Edge | None]:
    """Gap index (from 0) -> the edge to keep, or None for 不连. Answers
    must have passed ruling_problems."""
    return {a.gap - 1: ruling_of(gaps[a.gap - 1], a.choice) for a in answers}


def settle(one: list[Edge], gaps: list[Gap], rulings: dict[int, Edge | None]) -> list[Edge]:
    """照着定夺改图一: between the two points keep only the ruled edge."""
    out = list(one)
    for index, gap in enumerate(gaps):
        if index not in rulings:
            continue
        ruled = rulings[index]
        if ruled is not None and ruled in out:
            out = [e for e in out if e != (ruled[1], ruled[0])]
            continue
        out = [e for e in out if e != (gap.a, gap.b) and e != (gap.b, gap.a)]
        if ruled is not None:
            out.append(ruled)
    return out
