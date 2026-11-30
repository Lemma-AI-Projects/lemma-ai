"""结构检查 of a knowledge map: the course library's 检查知识地图 first, then
the builder's own two rules (point count within the volume's range, every
point has an edge). Pure.
"""

from services.course_library import KnowledgeMapInput, check_knowledge_map


def point_count_problems(points: list[str], point_range: tuple[int, int]) -> list[str]:
    low, high = point_range
    if low <= len(points) <= high:
        return []
    return [f"知识点有 {len(points)} 个，不在 {low} 到 {high} 个之间"]


def isolated_point_problems(knowledge_map: KnowledgeMapInput) -> list[str]:
    """Points no edge touches. Empty and repeated names are left to the
    library's findings (as in the doc's checkMap)."""
    names = [name.strip() for name in knowledge_map.points]
    touched = {
        name.strip() for edge in knowledge_map.edges for name in (edge.before, edge.after)
    }
    problems: list[str] = []
    for i, name in enumerate(names):
        if name and names.index(name) == i and name not in touched:
            problems.append(f"「{name}」没有任何连线")
    return problems


def map_problems(knowledge_map: KnowledgeMapInput, point_range: tuple[int, int]) -> list[str]:
    """Course library's findings, then the point count, then isolated points."""
    return [
        *check_knowledge_map(knowledge_map),
        *point_count_problems(knowledge_map.points, point_range),
        *isolated_point_problems(knowledge_map),
    ]
