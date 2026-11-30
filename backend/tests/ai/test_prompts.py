"""Prompt composition: the course chat prompt is the chat prompt plus the SOP,
and every template the course chat and the questionnaire use fills in
completely."""

import pytest

from ai import AIUseCase, render_template
from ai.errors import AIConfigError
from ai.prompts.registry import render_system_prompt


def test_course_chat_is_the_chat_prompt_then_the_sop() -> None:
    chat = render_system_prompt(AIUseCase.TEXT_CHAT)
    course = render_system_prompt(
        AIUseCase.COURSE_CHAT, {"settings": "课程体量：中度", "course_state": "还没有交接"}
    )
    assert course.startswith(chat + "\n\n")
    assert "课程生成模式" in course and "课程体量：中度" in course and "还没有交接" in course
    assert "$" not in course


@pytest.mark.parametrize(
    ("name", "variables"),
    [
        ("questionnaire_pending", {"questions": "1. 题"}),
        ("tool_one_card", {}),
        ("course_state_asking", {}),
        ("course_start_rejected", {"missing": "起点"}),
        ("course_start_first_turn", {}),
        ("course_start_started", {}),
    ],
)
def test_templates_fill_in_completely(name: str, variables: dict[str, str]) -> None:
    text = render_template(name, variables)
    assert text and "$" not in text


def test_template_names_are_plain() -> None:
    with pytest.raises(AIConfigError):
        render_template("../secrets")
