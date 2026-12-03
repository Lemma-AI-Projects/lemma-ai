"""过目 and 修改: what the course chat asks once a version of the course is
ready (or a run failed), how the user's answer is read, what changed between
two versions, and the check a revision must pass. Pure.

The questionnaires asked here are fixed by the program, title and options
alike: the course chat sends them with its own tool, as ordinary
questionnaire cards, and the answer is read by comparing what the user
submitted with these fixed option texts. Only three options make the program
act (confirm, try again, keep the previous version); anything the user wrote
in 「其他」 is his own words, which the course chat reads like a typed
message.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from services.course_builder import map_checks, syllabus_checks
from services.course_builder.types import ReviseOutput
from services.course_library import EdgeInput, KnowledgeMapInput, SyllabusInput

# review: a version is ready; retry: the build failed; revise_failed: a
# revision failed and the previous version is still there.
DecisionKind = Literal["review", "retry", "revise_failed"]
# confirm / retry / keep_previous: the program acts. hold: nothing to do.
# own_words: the user wrote in 「其他」. none: nothing answered.
Choice = Literal["confirm", "hold", "retry", "keep_previous", "own_words", "none"]

CONFIRM = "确认，就按这一版"
HOLD_REVIEW = "先不确认，我再看看"
RETRY = "再试一次"
HOLD_RETRY = "先不试了"
KEEP_PREVIOUS = "不改了，用上一版"


@dataclass(frozen=True)
class DecisionQuestion:
    title: str
    options: tuple[str, ...]
    choices: tuple[Choice, ...]  # what each option means, in order


DECISIONS: dict[DecisionKind, DecisionQuestion] = {
    "review": DecisionQuestion(
        "这版课程可以吗？要改的话，在「其他」里写想怎么改。", (CONFIRM, HOLD_REVIEW), ("confirm", "hold")
    ),
    "retry": DecisionQuestion("课程这次没有生成成功。要再试一次吗？", (RETRY, HOLD_RETRY), ("retry", "hold")),
    "revise_failed": DecisionQuestion(
        "这次修改没有成功，课程还是上一版。要再试一次吗？", (RETRY, KEEP_PREVIOUS), ("retry", "keep_previous")
    ),
}
# The choices the program carries out when the answer is submitted.
EXECUTED: frozenset[Choice] = frozenset({"confirm", "retry", "keep_previous"})


def decision_args(kind: DecisionKind) -> dict[str, Any]:
    """The ask_questionnaire payload of a decision questionnaire."""
    question = DECISIONS[kind]
    return {"questions": [{"title": question.title, "options": list(question.options), "multiple": False}]}


@dataclass(frozen=True)
class Decision:
    choice: Choice
    own_words: str | None = None  # set when choice is own_words
    option: str | None = None  # the fixed option picked, verbatim

    @property
    def executes(self) -> bool:
        return self.choice in EXECUTED


def read_decision(kind: DecisionKind, answers: Sequence[str]) -> Decision:
    """The user's answer to the single question of a decision questionnaire:
    a fixed option means what it says; anything else is his own words."""
    picked = [answer.strip() for answer in answers if answer.strip()]
    if not picked:
        return Decision("none")
    question = DECISIONS[kind]
    value = picked[0]
    if value in question.options:
        return Decision(question.choices[question.options.index(value)], option=value)
    return Decision("own_words", own_words=value)


# ---------- two versions ----------


def same_map(a: KnowledgeMapInput, b: KnowledgeMapInput) -> bool:
    """The same points and edges, whatever the order."""
    return set(a.points) == set(b.points) and {(e.before, e.after) for e in a.edges} == {
        (e.before, e.after) for e in b.edges
    }


def same_syllabus(a: SyllabusInput, b: SyllabusInput) -> bool:
    return a.model_dump() == b.model_dump()


def _titles(syllabus: SyllabusInput) -> list[str]:
    return [lesson.title for chapter in syllabus.chapters for unit in chapter.units for lesson in unit.lessons]


def _units(syllabus: SyllabusInput) -> list[str]:
    return [unit.name for chapter in syllabus.chapters for unit in chapter.units]


def lesson_count(syllabus: SyllabusInput) -> int:
    return len(_titles(syllabus))


@dataclass(frozen=True)
class VersionDiff:
    """What changed from one version to the next, by name."""

    points_added: list[str]
    points_removed: list[str]
    points_now: int
    lessons_before: int
    lessons_after: int
    chapters_added: list[str]
    chapters_removed: list[str]
    units_added: list[str]
    units_removed: list[str]
    titles_changed: int  # lessons of the old version whose title is gone
    order_changed: bool  # lessons kept by title come in another order
    name_before: str
    name_after: str


def version_diff(
    old_map: KnowledgeMapInput, old: SyllabusInput, new_map: KnowledgeMapInput, new: SyllabusInput
) -> VersionDiff:
    old_titles, new_titles = _titles(old), _titles(new)
    kept = [title for title in old_titles if title in new_titles]
    old_chapters = [chapter.name for chapter in old.chapters]
    new_chapters = [chapter.name for chapter in new.chapters]
    old_units, new_units = _units(old), _units(new)
    return VersionDiff(
        points_added=[p for p in new_map.points if p not in old_map.points],
        points_removed=[p for p in old_map.points if p not in new_map.points],
        points_now=len(new_map.points),
        lessons_before=len(old_titles),
        lessons_after=len(new_titles),
        chapters_added=[c for c in new_chapters if c not in old_chapters],
        chapters_removed=[c for c in old_chapters if c not in new_chapters],
        units_added=[u for u in new_units if u not in old_units],
        units_removed=[u for u in old_units if u not in new_units],
        titles_changed=len(old_titles) - len(kept),
        order_changed=kept != [title for title in new_titles if title in old_titles],
        name_before=old.name,
        name_after=new.name,
    )


def _names(names: list[str]) -> str:
    return "".join(f"「{name}」" for name in names)


def diff_text(diff: VersionDiff) -> str:
    """The diff as the course chat reads it in a 系统通知, one line each."""
    added = f"增加了{_names(diff.points_added)}" if diff.points_added else "没有增加"
    removed = f"去掉了{_names(diff.points_removed)}" if diff.points_removed else "没有去掉"
    lines = [f"- 知识点：{removed}；{added}。现在 {diff.points_now} 个。"]
    if diff.lessons_before != diff.lessons_after:
        lines.append(f"- 课数：{diff.lessons_before} 节变成 {diff.lessons_after} 节。")
    else:
        lines.append(f"- 课数：还是 {diff.lessons_after} 节。")
    parts = []
    if diff.chapters_removed:
        parts.append(f"去掉了章{_names(diff.chapters_removed)}")
    if diff.chapters_added:
        parts.append(f"增加了章{_names(diff.chapters_added)}")
    if diff.units_removed:
        parts.append(f"去掉了单元{_names(diff.units_removed)}")
    if diff.units_added:
        parts.append(f"增加了单元{_names(diff.units_added)}")
    lines.append("- 章和单元：" + ("；".join(parts) if parts else "名称没有变") + "。")
    lesson_parts = []
    if diff.titles_changed:
        lesson_parts.append(f"原来的 {diff.lessons_before} 节里有 {diff.titles_changed} 节换了标题或去掉了")
    if diff.order_changed:
        lesson_parts.append("课的先后有调整")
    if lesson_parts:
        lines.append("- 课：" + "；".join(lesson_parts) + "。")
    if diff.name_before != diff.name_after:
        lines.append(f"- 课程名：「{diff.name_before}」改成了「{diff.name_after}」。")
    return "\n".join(lines)


def outline_text(syllabus: SyllabusInput, point_count: int) -> str:
    """The version as the course chat is told about it: name, size, and every
    chapter and unit with its lesson count and its lessons' titles, numbered
    through the course as read_course_outline numbers them. Goals and points
    are read_course_outline's."""
    units = sum(len(chapter.units) for chapter in syllabus.chapters)
    lines = [
        f"课程名：{syllabus.name}",
        f"规模：{len(syllabus.chapters)} 章，{units} 个单元，{lesson_count(syllabus)} 节课，{point_count} 个知识点",
    ]
    lesson_number = 0
    for number, chapter in enumerate(syllabus.chapters, start=1):
        lines.append(f"第 {number} 章「{chapter.name}」：{sum(len(unit.lessons) for unit in chapter.units)} 节课")
        for unit in chapter.units:
            lines.append(f"  单元「{unit.name}」：{len(unit.lessons)} 节课")
            for lesson in unit.lessons:
                lesson_number += 1
                lines.append(f"    第 {lesson_number} 课「{lesson.title}」")
    return "\n".join(lines)


# ---------- a revision ----------


@dataclass(frozen=True)
class Revision:
    """A revision as it will be written: the map after (the current one when
    the map was left alone), the whole syllabus, and what was not done."""

    knowledge_map: KnowledgeMapInput
    syllabus: SyllabusInput
    unmet: list[str]
    map_changed: bool
    changed: bool  # the map or the syllabus differs from the current version


UNCHANGED_WITHOUT_REASON = (
    "交出的知识地图和课表和现有的一模一样，没有照修改意见改。照意见改；"
    "确实做不到的，地图和课表照现有的交，把原因写进 unmet。"
)


def revision_of(output: ReviseOutput, current_map: KnowledgeMapInput, current: SyllabusInput) -> Revision:
    given = KnowledgeMapInput(
        points=list(output.map.points),
        edges=[EdgeInput(before=e.before, after=e.after) for e in output.map.edges],
    )
    # Both lists empty: the map is left as it is.
    map_given = bool(given.points or given.edges)
    map_changed = map_given and not same_map(given, current_map)
    knowledge_map = given if map_changed else current_map
    syllabus = syllabus_checks.to_syllabus_input(output.syllabus)
    unmet = [line.strip() for line in output.unmet if line.strip()]
    return Revision(
        knowledge_map=knowledge_map,
        syllabus=syllabus,
        unmet=unmet,
        map_changed=map_changed,
        changed=map_changed or not same_syllabus(syllabus, current),
    )


def revision_problems(
    output: ReviseOutput,
    current_map: KnowledgeMapInput,
    current: SyllabusInput,
    point_range: tuple[int, int],
    max_lessons: int,
) -> list[str]:
    """The structure check when the map changed, the syllabus check against
    the map it will sit on, and: nothing changed with no reason given."""
    revision = revision_of(output, current_map, current)
    problems: list[str] = []
    if revision.map_changed:
        problems.extend(map_checks.map_problems(revision.knowledge_map, point_range))
    problems.extend(syllabus_checks.syllabus_problems(revision.syllabus, revision.knowledge_map, max_lessons))
    if not revision.changed and not revision.unmet:
        problems.append(UNCHANGED_WITHOUT_REASON)
    return problems
