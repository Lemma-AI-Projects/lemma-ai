"""Prompt composition: the course chat prompt is the chat prompt plus the SOP,
and every template the course chat and the questionnaire use fills in
completely."""

import pytest

from ai import AIUseCase, render_template
from ai.errors import AIConfigError
from ai.prompts.registry import render_system_prompt


def asking_sop() -> str:
    """The course chat's prompt while asking: the SOP's header with the
    asking part."""
    stage = render_template("course_stage_asking")
    return render_system_prompt(
        AIUseCase.COURSE_CHAT, {"settings": "", "course_state": "", "slot_table": "", "stage_guide": stage}
    )


def test_course_chat_is_the_chat_prompt_then_the_sop() -> None:
    chat = render_system_prompt(AIUseCase.TEXT_CHAT)
    course = render_system_prompt(
        AIUseCase.COURSE_CHAT,
        {"settings": "课程体量：中度", "course_state": "还没有交接", "slot_table": "主题：（空）", "stage_guide": "【六项】"},
    )
    assert course.startswith(chat + "\n\n")
    assert "课程生成模式" in course and "课程体量：中度" in course and "还没有交接" in course
    assert "主题：（空）" in course and "【六项】" in course and "【不要做的事】" in course
    assert "$" not in course


def test_the_sop_fixes_the_order_of_a_turn() -> None:
    """Write the slots alone first; then one of three: speak and ask, hand
    over and then speak, or only speak."""
    sop = asking_sop()
    assert "先单独调用 write_course_slots。这一步只调用这一个工具，不说话。" in sop
    assert "要发问卷：先说一两句（不超过 60 个字），再调用 ask_questionnaire。" in sop
    assert "要交接：先调用 start_course_generation，看到返回成功之后再说话。" in sop
    assert "不需要工具时（比如交接之后用户问进度，或者用户明确说不想继续建课了）：只说话。" in sop
    assert "放在同一步里" not in sop and "written" not in sop


@pytest.mark.parametrize(
    ("name", "variables"),
    [
        ("questionnaire_closed", {}),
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
        ("course_decision_not_needed", {}),
        ("course_revise_started", {}),
        ("course_revise_used_up", {"limit": "5"}),
        ("course_revise_too_long", {"limit": "2000"}),
        ("course_revise_no_words", {}),
        ("course_revise_error", {"code": "x"}),
        ("course_revise_one_card", {}),
        ("course_confirmed_note", {"name": "N", "schedule": "S"}),
        ("course_schedule_on_confirm", {"schedule": "S"}),
        ("course_schedule_none_on_confirm", {}),
        ("course_schedule_placed", {"schedule": "S"}),
        ("course_schedule_not_placed", {}),
        ("course_just_retried", {}),
        ("course_just_kept", {}),
        ("course_just_wrote", {}),
        ("course_just_held", {"option": "O"}),
        ("tool_record_questionnaire_answered", {}),
        ("tool_record_questionnaire_closed", {}),
    ],
)
def test_templates_fill_in_completely(name: str, variables: dict[str, str]) -> None:
    text = render_template(name, variables)
    assert text and "$" not in text


def test_the_sop_says_a_questionnaire_typed_past_is_closed_and_the_empty_slots_are_asked_again() -> None:
    sop = asking_sop()
    assert (
        "- 用户不答问卷、直接打字时，那份问卷就关闭了，不能再交。"
        "不管他说的是什么（答了其中一部分、问了一个问题、说了一句不相干的话），都先回应他这句话，然后在这一轮重新发一份问卷："
        "他话里说清了的项，先填进槽位表；填完还空着的项放进新问卷，只问空着的，已经清楚的不再问。"
        "不要让他回去填旧问卷，也不要改成在文字里请他自己说。"
    ) in sop
    assert "- 例外只有一种：用户明确说不想继续建课了，只回应他，不发问卷。" in sop
    assert "- 用户问别的问题，先把问题答完（这时不受 60 个字的限制）；槽位表里还有空着的项，就接着在这一轮发问卷问。" in sop
    assert "- 用户说的不是问题时，简短回应就行，不要说「我先回答你这个问题」这样的话。" in sop
    assert "用户交了的问卷一般不超过两份；被关闭的不算。" in sop
    # Nothing left that says a question, or a typed turn, is answered with words only.
    assert "不用再拿问卷问一遍" not in sop and "问卷一共一般不超过两份" not in sop
    assert "然后回到需求上" not in sop and "用户只是问了别的问题" not in sop


def test_the_sop_overrides_the_one_sentence_of_the_closed_note_it_names() -> None:
    """The note a typed turn gets is the questionnaire tool's own, the same
    in every conversation; it allows asking in words. The course chat does
    not, and says so by quoting it: the quote must still be in the note."""
    sop = asking_sop()
    assert "说明里的「可以在文字里问」在课程生成模式里不适用：这里一律重新发问卷。" in sop
    assert "可以在文字里问" in render_template("questionnaire_closed")


def test_the_questionnaire_tool_says_typing_closes_it() -> None:
    from ai import questionnaire_tool_spec

    assert "用户不交、直接打字，这份问卷就关闭，不能再交。" in questionnaire_tool_spec().description


def test_removed_templates_are_gone() -> None:
    removed = (
        "questionnaire_pending",
        "questionnaire_pending_listed",
        "tool_record_questionnaire_open",
        "tool_record_questionnaire_superseded",
        "course_state_running",
        "course_state_failed",
        "course_state_review",
    )
    for name in removed:
        with pytest.raises(AIConfigError):
            render_template(name)


def test_template_names_are_plain() -> None:
    with pytest.raises(AIConfigError):
        render_template("../secrets")
