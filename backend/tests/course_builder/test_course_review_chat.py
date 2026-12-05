"""The course chat at review, the pure parts: the SOP split by stage, what
the 系统通知 and the progress say, and the two tools (state in memory)."""

import uuid
from typing import Any

import pytest

from ai import AIUseCase, ToolCall, render_template
from ai.prompts.registry import _load
from services import course_builder
from services import course_conversation_service as ccs
from services.conversation_tool_service import TurnToolContext
from services.course_builder import CourseSettings, ScheduleChoice, read_decision
from services.course_builder.syllabus_checks import to_syllabus_input
from tests.course_builder import samples as s

LIN = CourseSettings(volume="medium", schedule=ScheduleChoice(weekdays=[0, 1, 2, 3, 4], period="1m"))
MAP = s.knowledge_map("checked")
SYLLABUS = to_syllabus_input(s.syllabus_output())


async def call(handler: Any) -> Any:
    return [result async for result in handler(ToolCall(name="x", args={}))][0]


# ---------- the SOP ----------


def test_the_asking_stage_holds_the_five_sections_and_says_who_tells_about_the_result() -> None:
    asking = ccs.stage_guide("asking")
    assert [mark for mark in ("【六项】", "【每一轮的先后】", "【怎么填槽位表】", "【怎么问】", "【交接】") if mark in asking] == [
        "【六项】",
        "【每一轮的先后】",
        "【怎么填槽位表】",
        "【怎么问】",
        "【交接】",
    ]
    assert "要一两分钟，进度显示在对话里的课程卡片上。告诉用户已经开始生成，好了以后你会向他介绍，然后结束这一轮。" in asking
    assert "【交接之后】" not in asking and "在卡片上过目、确认" not in asking


@pytest.mark.parametrize("stage", ["asking", "building", "review", "failed"])
def test_the_header_takes_exactly_one_stage(stage: str) -> None:
    header = _load("course_chat.system.txt")
    sop = header.safe_substitute(settings="S", course_state="P", slot_table="T", stage_guide=ccs.stage_guide(stage))  # type: ignore[arg-type]
    assert "$" not in sop and "【不要做的事】" in sop and "【系统通知】" in sop
    others = {"asking": "【六项】", "building": "【现在：系统正在生成或修改课程】", "review": "【现在：课程生成好了，等用户过目】", "failed": "【现在：生成或修改没有成功】"}
    assert [name for name, mark in others.items() if mark in sop] == [stage]


def test_the_review_stage_says_how_to_tell_a_revision_from_anything_else() -> None:
    review = ccs.stage_guide("review")
    assert "只有用户在过目问卷里亲手选了「确认，就按这一版」" in review
    assert "他写的不是修改意见（比如是个问题，或者只是一句闲话），不要调用 revise_course" in review
    assert "修改意见有两个来处" in review


# ---------- what the course chat is told ----------


def test_the_ready_notification_carries_the_outline_and_the_schedule() -> None:
    text = ccs.event_ready(SYLLABUS, MAP, LIN)
    assert text.startswith("【系统通知】") and "$" not in text
    assert "规模：3 章，6 个单元，7 节课，16 个知识点" in text
    assert "    第 7 课「自由落体」" in text
    assert "排期：每周一、周二、周三、周四、周五学；一共 1 个月。确认之后按这个排期排进日程。" in text
    unscheduled = ccs.event_ready(SYLLABUS, MAP, CourseSettings(volume="deep", schedule=None))
    assert "排期：不排期。确认之后课程就定下来，不排进日程。" in unscheduled and "按这个排期" not in unscheduled


def test_the_confirmed_note_says_what_was_placed_and_promises_nothing_more() -> None:
    placed = ccs.confirmed_note(name="N", settings=LIN)
    assert "已经按「每周一、周二、周三、周四、周五学；一共 1 个月」排进日程。" in placed
    assert "不要承诺系统做不到的事" in placed and "$" not in placed
    unscheduled = ccs.confirmed_note(name="N", settings=CourseSettings(volume="deep", schedule=None))
    assert "这门课不排期，没有排进日程。" in unscheduled


def test_the_revised_notification_carries_the_words_the_diff_and_what_was_not_done() -> None:
    fewer = s.syllabus_output().model_copy(deep=True)
    fewer.chapters[-1].units = fewer.chapters[-1].units[:1]
    gone = {"自由落体模型", "重力加速度"}
    new_map = MAP.model_copy(
        update={"points": [p for p in MAP.points if p not in gone], "edges": [e for e in MAP.edges if e.before not in gone and e.after not in gone]}
    )
    after = to_syllabus_input(fewer)
    diff = course_builder.diff_text(course_builder.version_diff(MAP, SYLLABUS, new_map, after))
    text = ccs.event_revised(
        number=1, request="自由落体先不要", diff=diff, unmet=[], syllabus=after, knowledge_map=new_map
    )
    assert "这是第 1 次修改，还可以改 4 次" in text and "用户的修改意见（原文）：自由落体先不要" in text
    assert "去掉了「自由落体模型」「重力加速度」" in text and "修改时没有照做的地方：（无）" in text
    assert "规模：3 章，5 个单元，6 节课，14 个知识点" in text and "$" not in text


def test_the_other_notifications_fill_in() -> None:
    for text in (
        ccs.event_unchanged(done=1, request="砍到 5 个", unmet=["中度至少 11 个"]),
        ccs.event_failed(step="draw_map", code="ai_timeout", has_map=False),
        ccs.event_revise_failed(code="ai_timeout", request="砍到 5 个"),
    ):
        assert text.startswith("【系统通知】") and "$" not in text
    assert "这一次不算在修改次数里，还可以改 4 次" in ccs.event_unchanged(done=1, request="x", unmet=["y"])
    assert "停在「画知识地图」这一步，原因代码 ai_timeout。课程里还没有内容。" in ccs.event_failed(step="draw_map", code="ai_timeout", has_map=False)


def test_the_progress_lines() -> None:
    assert ccs.progress_review(done=0) == "课程生成好了，等用户过目。还没有改过，最多可以改 5 次。"
    assert "已经改过 2 次，还可以改 3 次" in ccs.progress_review(done=2)
    assert "修改次数用完了" in ccs.progress_review(done=5)
    assert "第 1 次修改" in ccs.progress_revising(number=1, request="x")
    assert "「排课」" in ccs.progress_building("arrange_syllabus")
    for line in (ccs.progress_closing(), ccs.progress_failed(step="draw_map", code="stalled"), ccs.progress_revise_failed(code="x", request="y")):
        assert line and "$" not in line
    assert "「再试一次」" in ccs.just_now(read_decision("retry", ["再试一次"]))
    assert "「先不确认，我再看看」" in ccs.just_now(read_decision("review", ["先不确认，我再看看"]))
    assert "在「其他」里自己写了一句话" in ccs.just_now(read_decision("review", ["改一下标题"]))


# ---------- the two tools ----------


async def test_the_decision_questionnaire_is_fixed_by_the_program() -> None:
    ctx = TurnToolContext()
    result = await call(ccs.decision_handler(ctx, kind="review"))
    assert result.end_turn and result.fallback_text and ctx.card_emitted
    [question] = result.card["questions"]
    assert question["options"] == ["确认，就按这一版", "先不确认，我再看看"] and question["multiple"] is False
    assert result.response == {"status": "sent", "kind": "review", "questionnaireId": result.card["questionnaireId"]}
    again = await call(ccs.decision_handler(ctx, kind="review"))
    assert again.response["status"] == "rejected" and again.card is None
    nothing = await call(ccs.decision_handler(TurnToolContext(), kind=None))
    assert nothing.response["status"] == "rejected" and nothing.card is None


async def test_a_silent_failed_closing_still_says_where_it_stopped() -> None:
    result = await call(ccs.decision_handler(TurnToolContext(), kind="retry", failed_step="arrange_syllabus"))
    assert result.fallback_text == "课程这次没有生成成功，停在「排课」这一步。要不要再试一次，请看下面的问卷。"
    assert "停在「按意见修改」这一步" in ccs.decision_fallback_text("revise_failed")
    with pytest.raises(ValueError):
        ccs.decision_fallback_text("retry")


RUN_CARD = {"type": "course_build", "courseId": "c-1", "runId": "r-2", "kind": "revise"}


def starting(started: list[str], outcome: dict[str, Any] | str = RUN_CARD) -> Any:
    """revise_course's start: notes the words; the run's course card when it
    started, or the code of why it did not."""

    async def start(words: str) -> dict[str, Any] | str:
        started.append(words)
        return outcome

    return start


async def test_revising_hands_over_the_users_words_verbatim_and_sends_the_runs_card() -> None:
    started: list[str] = []
    ctx = TurnToolContext()
    result = await call(ccs.revise_handler(ctx, words="自由落体那部分先不要，开学不讲", done=0, start=starting(started)))
    assert result.response["status"] == "started" and started == ["自由落体那部分先不要，开学不讲"]
    # The course card of the revision's run: the turn's one card; the model speaks after it.
    assert result.card == RUN_CARD and ctx.card_emitted and not result.end_turn
    assert result.fallback_text == ccs.REVISION_STARTED_TEXT


@pytest.mark.parametrize(
    ("words", "done", "says"),
    [
        (None, 0, "没有用户亲手写的话"),
        ("字" * 2001, 0, "超过 2000 个字"),
        ("改一下标题", 5, "修改次数已经用完"),
    ],
)
async def test_revising_is_refused_without_words_past_the_length_or_the_limit(words: str | None, done: int, says: str) -> None:
    started: list[str] = []
    result = await call(ccs.revise_handler(TurnToolContext(), words=words, done=done, start=starting(started)))
    assert result.response["status"] == "rejected" and says in result.response["instruction"] and started == []


async def test_revising_is_refused_before_it_starts_on_a_turn_that_already_has_a_card() -> None:
    started: list[str] = []
    result = await call(ccs.revise_handler(TurnToolContext(card_emitted=True), words="改一下标题", done=0, start=starting(started)))
    assert result.response["status"] == "rejected" and "修改没有开始" in result.response["instruction"]
    assert started == [] and result.card is None


async def test_a_revision_that_could_not_start_says_so() -> None:
    ctx = TurnToolContext()
    result = await call(ccs.revise_handler(ctx, words="改一下", done=0, start=starting([], "resource_busy")))
    assert result.response["status"] == "error" and "resource_busy" in result.response["instruction"]
    assert result.card is None and not ctx.card_emitted


def test_the_course_card_names_its_run_and_kind() -> None:
    course, run = uuid.uuid4(), uuid.uuid4()
    assert ccs.course_card(course, run_id=run, kind="retry") == {"type": "course_build", "courseId": str(course), "runId": str(run), "kind": "retry"}
    assert ccs.course_card(course, run_id=None, kind=None) == {"type": "course_build", "courseId": str(course), "runId": None, "kind": None}


def test_revise_course_is_only_bound_at_review_on_a_turn_with_the_users_own_words() -> None:
    def names(**kwargs: Any) -> list[str]:
        return [b.spec.name for b in ccs.review_tools(TurnToolContext(), start=starting([]), outline=None, done=0, **kwargs)]

    assert names(kind="review", words="改标题") == ["ask_course_decision", "revise_course"]
    assert names(kind="review", words=None) == ["ask_course_decision"]
    assert names(kind="retry", words="再试") == ["ask_course_decision"]
    assert names(kind="revise_failed", words="再试") == ["ask_course_decision"]


def test_the_new_use_case_has_its_prompts() -> None:
    from ai.prompts.registry import render_system_prompt, render_user_prompt

    system = render_system_prompt(AIUseCase.COURSE_REVISE, {"max_lessons": "5"})
    user = render_user_prompt(AIUseCase.COURSE_REVISE, {"need": "N", "volume_line": "V", "map": "M", "syllabus": "S", "request": "R"})
    assert "$" not in system and "$" not in user and "unmet" in system
    assert render_template("course_revise_started")
