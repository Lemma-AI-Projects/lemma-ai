"""Whether a knowledge map / syllabus makes sense (说得通). Pure.

These are the library's own checks (invariants 2-6), run on every write and
offered read-only through check_knowledge_map / check_syllabus. Product rules
(point count per volume, "every point has an edge", lessons per unit) belong
to the course builder, not here.

Points are identified by canonical name. Findings, their wording and their
order follow the course library handoff doc's code line for line (except the
two cycle-search fixes noted in find_cycle); an empty list means it passes.
"""

from collections.abc import Sequence

from services.course_library.point_ids import canonical_point_name
from services.course_library.types import (
    ChapterInput,
    KnowledgeMapInput,
    LessonInput,
    SyllabusInput,
    UnitInput,
)

Edge = tuple[str, str]  # (before, after)


def find_cycle(points: Sequence[str], edges: Sequence[Edge]) -> list[str] | None:
    """One cycle as [a, b, ..., a], or None.

    Repeatedly remove a point no edge points to (with its outgoing edges);
    if points remain, walk backwards along edges from one of them until a
    point repeats — that stretch is the cycle.

    Two deliberate departures from the handoff doc's code: self-loops are
    ignored (they are reported as 连到了自己), and an empty name is a point
    like any other instead of stopping the search early (it is reported as
    没有名称). Neither now adds a spurious 连线绕圈了.
    """
    left = list(points)
    remaining = [(a, b) for a, b in edges if a != b]
    while True:
        free = next((k for k in left if not any(b == k for _, b in remaining)), None)
        if free is None:
            break
        left = [k for k in left if k != free]
        remaining = [(a, b) for a, b in remaining if a != free]
    if not left:
        return None
    path = [left[0]]
    while True:
        current = path[-1]
        prev = next((a for a, b in remaining if b == current), None)
        if prev is None:
            return path
        if prev in path:
            at = path.index(prev)
            return [prev, *reversed(path[at + 1 :]), prev]
        path.append(prev)


def knowledge_map_problems(points: Sequence[str], edges: Sequence[Edge]) -> list[str]:
    """At least one point; names non-empty and unique; both ends of every edge
    are listed points, not the same point, edge not repeated; no cycle (only
    looked for when no edge has a dangling end)."""
    problems: list[str] = []
    if not points:
        problems.append("知识地图里没有知识点")
    for i, name in enumerate(points):
        if not name:
            problems.append("有一个知识点没有名称")
        elif points.index(name) != i:
            problems.append(f"名称重复：「{name}」")
    broken = False
    for i, (a, b) in enumerate(edges):
        if a not in points or b not in points:
            problems.append(f"连线的一头不是这份地图里的知识点：{a} → {b}")
            broken = True
        elif a == b:
            problems.append(f"「{a}」连到了自己")
        elif list(edges).index((a, b)) != i:
            problems.append(f"连线重复：{a} → {b}")
    loop = None if broken else find_cycle(points, edges)
    if loop:
        problems.append(f"连线绕圈了：{' → '.join(loop)}")
    return problems


def syllabus_problems(
    syllabus: SyllabusInput, points: Sequence[str], edges: Sequence[Edge]
) -> list[str]:
    """Checked against the course's stored map.

    Course name present and at least one chapter; every chapter / unit has a
    name and at least one child; every lesson has title, goal and at least one
    point; reading the tree top to bottom, every point in it belongs to the
    map and every map point appears exactly once; for every edge, `before`
    comes earlier than `after` in that reading order.
    """
    problems: list[str] = []
    order: list[str] = []
    if not syllabus.name:
        problems.append("课程没有名称")
    if not syllabus.chapters:
        problems.append("没有章节")
    for chapter in syllabus.chapters:
        if not chapter.name:
            problems.append("有一个章节没有名称")
        if not chapter.units:
            problems.append(f"章节「{chapter.name}」是空的")
        for unit in chapter.units:
            if not unit.name:
                problems.append("有一个单元没有名称")
            if not unit.lessons:
                problems.append(f"单元「{unit.name}」是空的")
            for lesson in unit.lessons:
                if not lesson.title or not lesson.goal:
                    problems.append("有一节课缺标题或目标")
                if not lesson.points:
                    problems.append(f"课「{lesson.title}」是空的")
                for point in lesson.points:
                    if point not in points:
                        problems.append(f"「{point}」不是这门课的知识点")
                    order.append(point)
    for name in points:
        count = order.count(name)
        if count == 0:
            problems.append(f"「{name}」没有位置")
        if count > 1:
            problems.append(f"「{name}」有 {count} 个位置")
    for a, b in edges:
        ia = order.index(a) if a in order else -1
        ib = order.index(b) if b in order else -1
        if ia >= 0 and ib >= 0 and ia > ib:
            problems.append(f"「{a}」应该排在「{b}」前面")
    return problems


def canonical_map(knowledge_map: KnowledgeMapInput) -> tuple[list[str], list[Edge]]:
    """Point names and edges in canonical form, order kept."""
    return (
        [canonical_point_name(name) for name in knowledge_map.points],
        [
            (canonical_point_name(edge.before), canonical_point_name(edge.after))
            for edge in knowledge_map.edges
        ],
    )


def canonical_syllabus(syllabus: SyllabusInput) -> SyllabusInput:
    """Names, titles, goals and point names stripped; whitespace-only counts
    as empty."""
    return SyllabusInput(
        name=syllabus.name.strip(),
        chapters=[
            ChapterInput(
                name=chapter.name.strip(),
                units=[
                    UnitInput(
                        name=unit.name.strip(),
                        lessons=[
                            LessonInput(
                                title=lesson.title.strip(),
                                goal=lesson.goal.strip(),
                                points=[canonical_point_name(p) for p in lesson.points],
                            )
                            for lesson in unit.lessons
                        ],
                    )
                    for unit in chapter.units
                ],
            )
            for chapter in syllabus.chapters
        ],
    )


def check_knowledge_map(knowledge_map: KnowledgeMapInput) -> list[str]:
    """检查知识地图: findings for a map as it would be passed to
    write_knowledge_map. Writes nothing."""
    points, edges = canonical_map(knowledge_map)
    return knowledge_map_problems(points, edges)


def check_syllabus_with_map(
    syllabus: SyllabusInput, knowledge_map: KnowledgeMapInput
) -> list[str]:
    """检查课表 against a map the caller already holds (e.g. read before an
    AI call), without touching the database. Same check as check_syllabus /
    write_syllabus, so for the course's stored map the findings are
    identical."""
    points, edges = canonical_map(knowledge_map)
    return syllabus_problems(canonical_syllabus(syllabus), points, edges)
