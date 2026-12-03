"""Questionnaire contracts: the ask_questionnaire payload VERDICT and the
answer the frontend submits (camelCase).

Same split as schemas/desmos.py: the tool declaration (ai/tools) only hints
the shape, this module is the only enforcement. Every payload the model
produces is validated here before a card goes out; failures go back to the
model as structured errors so it can correct itself within the turn.

Card and answer shapes follow frontend/src/features/conversation/
questionnaire/questionnaire.ts: a question is {id, title, options, multiple};
an answer is the list of strings recorded for one question, where a string
that is not one of the options is the user's own words.

The questionnaire knows nothing about what it is used for: a question is a
title, options and whether several may be picked, in every conversation
alike. What an answer means to its caller (the course chat's slot table) is
the caller's record, made after the answer.
"""

import uuid
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from pydantic.alias_generators import to_camel

MAX_QUESTIONS = 6
MIN_OPTIONS = 2
MAX_OPTIONS = 6
MAX_TITLE_CHARS = 120
MAX_OPTION_CHARS = 60
MAX_ANSWER_CHARS = 500
# A multiple-choice question takes every option plus this many own answers.
EXTRA_OWN_ANSWERS = 5
# The frontend adds its own 「其他」 row to every question.
RESERVED_OPTIONS = frozenset({"其他", "其它", "自己写", "自定义", "其他答案", "其他回答"})

Text = Annotated[str, StringConstraints(strip_whitespace=True)]


class QuestionIn(BaseModel):
    """One question as the model writes it."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")

    title: Text = Field(min_length=1, max_length=MAX_TITLE_CHARS)
    options: list[Text] = Field(min_length=MIN_OPTIONS, max_length=MAX_OPTIONS)
    multiple: bool = False

    @field_validator("options")
    @classmethod
    def options_usable(cls, options: list[str]) -> list[str]:
        for option in options:
            if not option:
                raise ValueError("选项不能是空的")
            if len(option) > MAX_OPTION_CHARS:
                raise ValueError(f"每个选项最多 {MAX_OPTION_CHARS} 个字：「{option[:20]}…」太长")
            if option in RESERVED_OPTIONS:
                raise ValueError(f"不要写「{option}」这样的选项，界面自带「其他」，用户可以自己写")
        if len(set(options)) != len(options):
            raise ValueError("同一道题里的选项不能重复")
        return options


class QuestionnairePayload(BaseModel):
    """The validated ask_questionnaire payload."""

    model_config = ConfigDict(extra="forbid")

    questions: list[QuestionIn] = Field(min_length=1, max_length=MAX_QUESTIONS)


class QuestionnaireAnswerIn(BaseModel):
    """POST /api/v1/chat `questionnaireAnswer`: what the user recorded for
    each question, by question id. Questions left out (or with an empty list)
    are unanswered. Checked against the questionnaire's own questions by
    services/questionnaire_service.check_answers."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    questionnaire_id: uuid.UUID
    answers: dict[
        str,
        list[Annotated[str, Field(max_length=MAX_ANSWER_CHARS)]],
    ] = Field(max_length=MAX_QUESTIONS)

    @field_validator("answers")
    @classmethod
    def answer_lists_bounded(cls, answers: dict[str, list[str]]) -> dict[str, list[str]]:
        for answer_list in answers.values():
            if len(answer_list) > MAX_OPTIONS + EXTRA_OWN_ANSWERS:
                raise ValueError("too many answers for one question")
        return answers
