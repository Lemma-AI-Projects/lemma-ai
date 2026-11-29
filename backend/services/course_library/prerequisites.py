"""Prerequisites (前置). Pure; works on point ids or names alike."""

from collections.abc import Sequence

Edge = tuple[str, str]  # (before, after)


def direct_prerequisites(point: str, edges: Sequence[Edge]) -> list[str]:
    """直接前置: points with an edge straight into `point`."""
    return [a for a, b in edges if b == point]


def all_prerequisites(point: str, edges: Sequence[Edge]) -> list[str]:
    """全部前置: every point reachable by walking edges backwards."""
    seen: list[str] = []
    todo = [point]
    while todo:
        current = todo.pop()
        for a in direct_prerequisites(current, edges):
            if a in seen:
                continue
            seen.append(a)
            todo.append(a)
    return seen


def lesson_prerequisites(
    lesson_points: Sequence[str], edges: Sequence[Edge], *, map_order: Sequence[str]
) -> tuple[list[str], list[str]]:
    """一节课的前置: (direct, all) of the lesson's points combined, minus the
    points already in the lesson, each list in `map_order`."""

    def outside(found: set[str]) -> list[str]:
        return [p for p in map_order if p in found and p not in lesson_points]

    direct = {a for p in lesson_points for a in direct_prerequisites(p, edges)}
    every = {a for p in lesson_points for a in all_prerequisites(p, edges)}
    return outside(direct), outside(every)
