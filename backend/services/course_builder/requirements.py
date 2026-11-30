"""六项: the fixed slots a course needs before it is generated, whether each
has somewhere to land, and the qa pairs handed to the course library. Pure.

A slot has landed when the user stated it — a pair the course chat wrote
with that slot — or answered a questionnaire question that asked about it.
The questionnaire half is read from what the user actually submitted, so a
model can't count a slot as asked when it wasn't.
"""

from collections.abc import Sequence
from typing import get_args

from services.course_builder.types import AnsweredQuestion, Slot, StatedPair
from services.course_library import QAPair

SLOTS: tuple[str, ...] = get_args(Slot)


def missing_slots(written: Sequence[StatedPair], answered: Sequence[AnsweredQuestion]) -> list[str]:
    """Fixed slots with neither a written pair nor an answered question, in
    slot order."""
    landed = {pair.slot for pair in written} | {q.slot for q in answered if q.answers}
    return [slot for slot in SLOTS if slot not in landed]


def qa_pairs(written: Sequence[StatedPair], answered: Sequence[AnsweredQuestion]) -> list[QAPair]:
    """问答对 for the course library: the written pairs, then every answered
    question in the order asked (question text, answers joined with 、).
    Unanswered questions give no pair; slots are dropped."""
    pairs = [QAPair(question=pair.question, answer=pair.answer) for pair in written]
    pairs.extend(
        QAPair(question=q.title, answer="、".join(q.answers)) for q in answered if q.answers
    )
    return pairs
