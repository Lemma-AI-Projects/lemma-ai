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
        AIUseCase.COURSE_CHAT,
        {"settings": "课程体量：中度", "course_state": "还没有交接", "slot_table": "主题：（空）"},
    )
    assert course.startswith(chat + "\n\n")
    assert "课程生成模式" in course and "课程体量：中度" in course and "还没有交接" in course
    assert "主题：（空）" in course
    assert "$" not in course


def test_the_sop_fixes_the_order_of_a_turn() -> None:
    """Write the slots alone first; then one of three: speak and ask, hand
    over and then speak, or only speak."""
    sop = render_system_prompt(AIUseCase.COURSE_CHAT, {"settings": "", "course_state": "", "slot_table": ""})
    assert "先单独调用 write_course_slots。这一步只调用这一个工具，不说话。" in sop
    assert "要发问卷：先说一两句（不超过 60 个字），再调用 ask_questionnaire。" in sop
    assert "要交接：先调用 start_course_generation，看到返回成功之后再说话。" in sop
    assert "不需要工具时（比如用户只是问了别的问题）：只说话。" in sop
    assert "放在同一步里" not in sop and "written" not in sop


@pytest.mark.parametrize(
    ("name", "variables"),
    [
        ("questionnaire_pending", {}),
        ("questionnaire_pending_listed", {"questions": "1. 题"}),
        ("tool_one_card", {}),
        ("course_state_asking", {}),
        ("course_start_rejected", {"missing": "起点"}),
        ("course_start_doubled", {"problems": "题 1.1 同时在「深度」「起点」里"}),
        ("course_start_first_turn", {}),
        ("course_start_started", {}),
        ("course_slots_invalid", {}),
        ("tool_record_args_dropped", {}),
        ("tool_record_skill_loaded", {}),
        ("tool_record_spec_required", {}),
        ("tool_record_graph_read", {}),
        ("tool_record_outline_read", {}),
        ("tool_record_questionnaire_answered", {}),
        ("tool_record_questionnaire_open", {}),
        ("tool_record_questionnaire_superseded", {}),
    ],
)
def test_templates_fill_in_completely(name: str, variables: dict[str, str]) -> None:
    text = render_template(name, variables)
    assert text and "$" not in text


def test_template_names_are_plain() -> None:
    with pytest.raises(AIConfigError):
        render_template("../secrets")
