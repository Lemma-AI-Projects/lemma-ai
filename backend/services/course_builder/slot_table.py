"""槽位表: what a course conversation has settled so far — the six fixed
slots, the extras the slots don't cover — and its rules. Pure.

The table is one flat JSON object (ai_conversations.course_requirements_json),
so a turn's edits can be merged key by key onto whatever the row holds:

    "slot:<槽位>"        {"answer": "..."}   the user said it; the chat wrote it
                         {"from": "<key>"}   a questionnaire question answered it
    "extra:<名目>"       {"answer": "...", "at": "<when written>"}
    "used:<key>"         true                this question was put into a slot
                                             at some point (never removed)

A question's <key> is "<questionnaire id>:<question id>". The chat names a
question by its 题号 ("1.2": the 2nd question of the 1st questionnaire the
user submitted); the question's text and the answer are always read from
what the user submitted, never from the chat.

An answered question is in exactly one of three places:
- in a slot now;
- never put into a slot: handed over as it is (the fallback);
- put into a slot once, then replaced or cleared: not handed over, and free
  to be put into any slot again. "used" decides the fallback and nothing
  else.

A turn does not rewrite the table. It collects Changes (keys to put, keys
to remove); the table the chat sees is the row's table with the turn's
changes on top, and the turn's end merges the changes onto the row.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, get_args

from pydantic import BaseModel, Field, ValidationError, field_validator

from services.course_builder.types import Question, Slot
from services.course_library import QAPair

SLOTS: tuple[str, ...] = get_args(Slot)
# The question a slot is handed over under when the user stated it.
SLOT_TITLES: dict[str, str] = {
    "主题": "学习主题",
    "范围": "学习范围",
    "目的": "学习目的",
    "深度": "学习深度",
    "起点": "现有基础",
    "讲解风格": "讲解风格",
}
MAX_ANSWER_CHARS = 500
MAX_EXTRA_NAME_CHARS = 60
MAX_EXTRAS = 10

Table = dict[str, Any]

_SLOT = "slot:"
_EXTRA = "extra:"
_USED = "used:"


@dataclass
class Changes:
    """A turn's edits to the table: keys to put and keys to remove. Merged
    as (table - remove) + put, in the turn and in the database alike."""

    put: Table = field(default_factory=dict)
    remove: set[str] = field(default_factory=set)

    def __bool__(self) -> bool:
        return bool(self.put or self.remove)

    def onto(self, table: Table) -> Table:
        out = {key: value for key, value in table.items() if key not in self.remove}
        out.update(self.put)
        return out

    def then(self, later: "Changes") -> "Changes":
        """These edits followed by `later`, as one."""
        put = {key: value for key, value in self.put.items() if key not in later.remove}
        put.update(later.put)
        return Changes(put=put, remove=(self.remove - later.put.keys()) | later.remove)


# ---------- reading a table ----------


@dataclass(frozen=True)
class SlotRow:
    slot: str
    question: str  # what it is handed over under
    answer: str
    ref: str | None  # 题号 when a questionnaire question answered it


def _by_key(questions: Sequence[Question]) -> dict[str, Question]:
    return {question.key: question for question in questions}


def _joined(question: Question) -> str:
    return "、".join(question.answers)


def slot_rows(table: Table, questions: Sequence[Question]) -> list[SlotRow]:
    """The filled slots, in slot order. A slot naming a question that isn't
    among the submitted ones, or one left unanswered, counts as empty."""
    by_key = _by_key(questions)
    rows = []
    for slot in SLOTS:
        entry = table.get(_SLOT + slot)
        if not isinstance(entry, dict):
            continue
        if entry.get("answer"):
            rows.append(SlotRow(slot, SLOT_TITLES[slot], entry["answer"], None))
            continue
        question = by_key.get(entry.get("from", ""))
        if question is not None and question.answers:
            rows.append(SlotRow(slot, question.title, _joined(question), question.ref))
    return rows


def missing_slots(table: Table, questions: Sequence[Question]) -> list[str]:
    """The slots still empty, in slot order."""
    filled = {row.slot for row in slot_rows(table, questions)}
    return [slot for slot in SLOTS if slot not in filled]


def extras(table: Table) -> list[tuple[str, str]]:
    """(名目, 内容) of every extra, in the order first written."""
    found = [
        (str(value.get("at", "")), key[len(_EXTRA) :], str(value.get("answer", "")))
        for key, value in table.items()
        if key.startswith(_EXTRA) and isinstance(value, dict)
    ]
    return [(name, answer) for _, name, answer in sorted(found)]


def _in_slots(table: Table) -> dict[str, list[str]]:
    """Question key -> the slots that name it."""
    out: dict[str, list[str]] = {}
    for slot in SLOTS:
        entry = table.get(_SLOT + slot)
        if isinstance(entry, dict) and not entry.get("answer") and entry.get("from"):
            out.setdefault(entry["from"], []).append(slot)
    return out


def never_used(table: Table, questions: Sequence[Question]) -> list[Question]:
    """Answered questions never put into a slot, in the order asked: the
    hand-over takes them along as they are."""
    return [q for q in questions if q.answers and _USED + q.key not in table]


def set_aside(table: Table, questions: Sequence[Question]) -> list[Question]:
    """Answered questions that were in a slot once and are in none now. Not
    handed over; free to be put into a slot again."""
    placed = _in_slots(table)
    return [q for q in questions if q.answers and _USED + q.key in table and q.key not in placed]


def doubled(table: Table, questions: Sequence[Question]) -> list[str]:
    """One sentence per question that sits in more than one slot (two turns
    whose writes were merged can leave that behind)."""
    by_key = _by_key(questions)
    return [
        f"题 {by_key[key].ref if key in by_key else key} 同时在「{'」「'.join(slots)}」里"
        for key, slots in _in_slots(table).items()
        if len(slots) > 1
    ]


def qa_pairs(table: Table, questions: Sequence[Question]) -> list[QAPair]:
    """问答对 for the course library: the six slots in slot order, the
    extras in the order written, then every answered question never put into
    a slot, in the order asked."""
    pairs = [QAPair(question=row.question, answer=row.answer) for row in slot_rows(table, questions)]
    pairs.extend(QAPair(question=name, answer=answer) for name, answer in extras(table))
    pairs.extend(QAPair(question=q.title, answer=_joined(q)) for q in never_used(table, questions))
    return pairs


def table_text(table: Table, questions: Sequence[Question]) -> str:
    """The table as the course chat reads it, every turn and in the return
    of every write."""
    rows = {row.slot: row for row in slot_rows(table, questions)}
    lines = []
    for slot in SLOTS:
        row = rows.get(slot)
        if row is None:
            lines.append(f"{slot}：（空）")
        elif row.ref is None:
            lines.append(f"{slot}：{row.answer}（用户自己说的）")
        else:
            lines.append(f"{slot}：{row.question} → {row.answer}（问卷 {row.ref}）")
    listed = extras(table)
    lines.extend(f"补充：{name}：{answer}" for name, answer in listed)
    if not listed:
        lines.append("补充：（无）")

    def question_lines(found: list[Question]) -> list[str]:
        return [f"  {q.ref} {q.title} → {_joined(q)}" for q in found]

    unused = never_used(table, questions)
    lines.append("问卷里答了、从没填进过任何一项的题：" + ("" if unused else "（无）"))
    lines.extend(question_lines(unused))
    aside = set_aside(table, questions)
    if aside:
        lines.append("填进过、后来被换掉或清掉的题（交接时不带，还要用就重新填）：")
        lines.extend(question_lines(aside))
    lines.append("还空着：" + ("、".join(missing_slots(table, questions)) or "（无）"))
    return "\n".join(lines)


# ---------- writing ----------


def _text(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


class _SlotWrite(BaseModel):
    slot: str
    answer: str | None = None
    from_question: str | None = None

    @field_validator("slot", mode="before")
    @classmethod
    def _strip(cls, value: object) -> object:
        return _text(value)

    @field_validator("answer", "from_question", mode="before")
    @classmethod
    def _blank_is_absent(cls, value: object) -> object:
        # An empty string for the field not used means "not given"; a 题号
        # written as a number (1.2) is taken as its text.
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
        return (value.strip() or None) if isinstance(value, str) else value


class _ExtraWrite(BaseModel):
    question: str
    answer: str

    @field_validator("question", "answer", mode="before")
    @classmethod
    def _strip(cls, value: object) -> object:
        return _text(value)


class _WriteArgs(BaseModel):
    slots: list[_SlotWrite] = Field(default_factory=list)
    extras: list[_ExtraWrite] = Field(default_factory=list)
    clear: list[str] = Field(default_factory=list)


def _error(loc: str, msg: str) -> dict[str, str]:
    return {"loc": loc, "msg": msg}


def write(
    table: Table, questions: Sequence[Question], args: dict[str, Any], *, now: str
) -> tuple[Changes, list[dict[str, str]]]:
    """One write_course_slots call against the table as it stands: (the
    edits, []) or (no edits, the problems as {loc, msg}). All or nothing.

    Within a call `clear` is done first, then `slots` and `extras`, so a
    question moves from one slot to another in a single call. "One question,
    one slot" is checked on the table as the call leaves it; a question that
    was replaced or cleared may be put into any slot again.
    `now` orders the extras (an existing extra keeps its place).
    """
    try:
        parsed = _WriteArgs.model_validate(args)
    except ValidationError as exc:
        return Changes(), [
            _error(".".join(str(part) for part in e["loc"]), e["msg"]) for e in exc.errors()
        ]
    errors: list[dict[str, str]] = []
    if not (parsed.slots or parsed.extras or parsed.clear):
        return Changes(), [_error("", "slots、extras、clear 都是空的，没有要写的内容")]
    by_ref = {question.ref: question for question in questions}
    changes = Changes()

    for index, name in enumerate(parsed.clear):
        name = name.strip()
        if name in SLOTS:
            changes.remove.add(_SLOT + name)
        elif _EXTRA + name in table:
            changes.remove.add(_EXTRA + name)
        else:
            errors.append(_error(f"clear.{index}", f"没有「{name}」这一项：clear 里只能写六项之一，或者已有的补充的名目"))

    seen_slots: set[str] = set()
    for index, item in enumerate(parsed.slots):
        loc = f"slots.{index}"
        if item.slot not in SLOTS:
            errors.append(_error(f"{loc}.slot", f"slot 只能是 {'、'.join(SLOTS)} 之一；别的内容填进 extras"))
            continue
        if item.slot in seen_slots:
            errors.append(_error(f"{loc}.slot", f"「{item.slot}」在这次调用里填了两次"))
            continue
        seen_slots.add(item.slot)
        if (item.answer is None) == (item.from_question is None):
            errors.append(_error(loc, "answer 和 from_question 要填一个，而且只填一个"))
        elif item.answer is not None:
            if len(item.answer) > MAX_ANSWER_CHARS:
                errors.append(_error(f"{loc}.answer", f"最多 {MAX_ANSWER_CHARS} 个字"))
            else:
                changes = changes.then(Changes(put={_SLOT + item.slot: {"answer": item.answer}}))
        else:
            question = by_ref.get(item.from_question or "")
            if question is None:
                errors.append(_error(f"{loc}.from_question", f"没有 {item.from_question} 这道题；能用的题号列在槽位表里"))
            elif not question.answers:
                errors.append(_error(f"{loc}.from_question", f"题 {question.ref} 用户没有作答，不能填"))
            else:
                changes = changes.then(
                    Changes(put={_SLOT + item.slot: {"from": question.key}, _USED + question.key: True})
                )

    seen_names: set[str] = set()
    for index, extra in enumerate(parsed.extras):
        loc = f"extras.{index}"
        if not extra.question or len(extra.question) > MAX_EXTRA_NAME_CHARS:
            errors.append(_error(f"{loc}.question", f"名目要写，最多 {MAX_EXTRA_NAME_CHARS} 个字"))
        elif extra.question in SLOTS:
            errors.append(_error(f"{loc}.question", f"「{extra.question}」是六项之一，填进 slots"))
        elif extra.question in seen_names:
            errors.append(_error(f"{loc}.question", f"「{extra.question}」在这次调用里写了两次"))
        elif not extra.answer or len(extra.answer) > MAX_ANSWER_CHARS:
            errors.append(_error(f"{loc}.answer", f"内容要写，最多 {MAX_ANSWER_CHARS} 个字"))
        else:
            seen_names.add(extra.question)
            before = table.get(_EXTRA + extra.question)
            at = before.get("at") if isinstance(before, dict) and before.get("at") else f"{now}#{index:02d}"
            changes = changes.then(Changes(put={_EXTRA + extra.question: {"answer": extra.answer, "at": at}}))

    after = changes.onto(table)
    if len(extras(after)) > MAX_EXTRAS:
        errors.append(_error("extras", f"补充最多 {MAX_EXTRAS} 条"))
    errors.extend(
        _error("slots", f"{sentence}；一道题同一时间只能在一项里，先用 clear 清掉其中一项，或者给它填别的")
        for sentence in doubled(after, questions)
    )
    return (Changes(), errors) if errors else (changes, [])
