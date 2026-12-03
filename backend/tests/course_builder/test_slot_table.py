"""槽位表: the rules of the slot table, on the sentence-to-schedule doc's two
samples. Pure."""

from typing import Any

import pytest

from services.course_builder import slot_table as st
from services.course_builder import texts
from tests.course_builder import samples as s

NOW = "2026-12-03T00:00:00+00:00"


def questions(who: str, rounds: int = 2) -> list[st.Question]:
    """The doc's rounds as submitted questionnaires: 1.x the first, 2.x the second."""
    steps = ["② 第一轮", "④ 第二轮"][:rounds]
    return [
        st.Question(ref=f"{n}.{m}", key=f"qn{n}:q{m}", title=row["question"], answers=(row["answer"],))
        for n, step in enumerate(steps, start=1)
        for m, row in enumerate(s.rows(who, step), start=1)
    ]


def written(table: st.Table, asked: list[st.Question], args: dict[str, Any]) -> st.Table:
    changes, errors = st.write(table, asked, args, now=NOW)
    assert errors == [], errors
    return changes.onto(table)


def refused(table: st.Table, asked: list[st.Question], args: dict[str, Any]) -> list[str]:
    changes, errors = st.write(table, asked, args, now=NOW)
    assert errors and not changes
    return [f"{e['loc']}: {e['msg']}" for e in errors]


stated = s.stated


def full_table(who: str) -> tuple[st.Table, list[st.Question]]:
    asked = questions(who)
    table = written({}, asked, stated(who))
    return written(table, asked, s.from_questions(who)), asked


def test_the_slots_are_the_docs_six() -> None:
    assert st.SLOTS == tuple(s.samples()["slots"]) == tuple(st.SLOT_TITLES)


def test_an_empty_table_misses_every_slot() -> None:
    assert st.missing_slots({}, []) == list(st.SLOTS)


@pytest.mark.parametrize("who", ["lin", "zhou"])
def test_the_samples_fill_every_slot_and_hand_over_the_docs_pairs_in_the_fixed_order(who: str) -> None:
    doc = s.samples()["questionnaires"][who]
    table, asked = full_table(who)
    assert st.missing_slots(table, asked) == []
    pairs = st.qa_pairs(table, asked)
    assert len(pairs) == doc["qa_count"]
    # Six slots in slot order (stated ones under the fixed titles, asked ones
    # under the question the user answered), the extras, then the follow-up
    # questions nobody put into a slot.
    rows = {r["slot"]: r for r in doc["rows"] if r["slot"]}
    assert [(p.question, p.answer) for p in pairs[:6]] == [(rows[slot]["question"], rows[slot]["answer"]) for slot in st.SLOTS]
    extras = [(r["question"], r["answer"]) for r in s.rows(who, "① AI 写") if not r["slot"]]
    follow_ups = [(r["question"], r["answer"]) for r in s.rows(who, "④ 第二轮")]
    assert [(p.question, p.answer) for p in pairs[6:]] == [*extras, *follow_ups]
    # The same pairs as the doc's, only the extras moved behind the slots.
    assert sorted(texts.need_text(doc["words"], pairs).splitlines()) == sorted(doc["need_text"].splitlines())


def test_a_slot_from_a_questionnaire_carries_what_the_user_submitted() -> None:
    asked = [st.Question(ref="1.1", key="k:q1", title="想练哪几类？", answers=("边界", "旋转数组"))]
    table = written({}, asked, {"slots": [{"slot": "范围", "from_question": "1.1"}]})
    [row] = st.slot_rows(table, asked)
    assert (row.slot, row.question, row.answer, row.ref) == ("范围", "想练哪几类？", "边界、旋转数组", "1.1")
    # Only the reference is stored: the words stay the user's.
    assert table["slot:范围"] == {"from": "k:q1"}


def test_a_question_reference_must_exist_and_be_answered() -> None:
    asked = [
        st.Question(ref="1.1", key="k:q1", title="学到哪？", answers=("全部",)),
        st.Question(ref="1.2", key="k:q2", title="还有吗？", answers=()),
    ]
    assert "没有 2.1 这道题" in refused({}, asked, {"slots": [{"slot": "深度", "from_question": "2.1"}]})[0]
    assert "没有作答" in refused({}, asked, {"slots": [{"slot": "深度", "from_question": "1.2"}]})[0]
    # A number is read as the reference it spells.
    assert st.missing_slots(written({}, asked, {"slots": [{"slot": "深度", "from_question": 1.1}]}), asked) == [
        slot for slot in st.SLOTS if slot != "深度"
    ]


def test_one_question_sits_in_one_slot_at_a_time() -> None:
    asked = questions("lin", rounds=1)
    both = {"slots": [{"slot": "深度", "from_question": "1.1"}, {"slot": "起点", "from_question": "1.1"}]}
    assert any("同时在「深度」「起点」里" in problem for problem in refused({}, asked, both))
    table = written({}, asked, {"slots": [{"slot": "深度", "from_question": "1.1"}]})
    assert any("同时在" in problem for problem in refused(table, asked, {"slots": [{"slot": "起点", "from_question": "1.1"}]}))


def test_a_question_moves_to_another_slot_in_one_call_clear_first() -> None:
    asked = questions("lin", rounds=1)
    table = written({}, asked, {"slots": [{"slot": "深度", "from_question": "1.1"}]})
    moved = written(table, asked, {"clear": ["深度"], "slots": [{"slot": "起点", "from_question": "1.1"}]})
    assert [(row.slot, row.ref) for row in st.slot_rows(moved, asked)] == [("起点", "1.1")]


def test_a_cleared_or_replaced_question_may_be_put_back_but_is_not_handed_over_on_its_own() -> None:
    asked = questions("lin", rounds=1)
    table = written({}, asked, {"slots": [{"slot": "深度", "from_question": "1.1"}]})
    assert [q.ref for q in st.never_used(table, asked)] == ["1.2", "1.3"]

    cleared = written(table, asked, {"clear": ["深度"]})
    assert st.slot_rows(cleared, asked) == []
    assert [q.ref for q in st.set_aside(cleared, asked)] == ["1.1"]
    assert [q.ref for q in st.never_used(cleared, asked)] == ["1.2", "1.3"]
    assert "学到什么程度算够？" not in [p.question for p in st.qa_pairs(cleared, asked)]

    replaced = written(table, asked, {"slots": [{"slot": "深度", "answer": "会做难题"}]})
    assert [q.ref for q in st.set_aside(replaced, asked)] == ["1.1"]
    assert [(p.question, p.answer) for p in st.qa_pairs(replaced, asked)][0] == ("学习深度", "会做难题")
    assert "学到什么程度算够？" not in [p.question for p in st.qa_pairs(replaced, asked)]

    # Back into the slot it left, or into another one: handed over as that slot.
    for slot in ("深度", "起点"):
        back = written(cleared, asked, {"slots": [{"slot": slot, "from_question": "1.1"}]})
        assert [(row.slot, row.ref) for row in st.slot_rows(back, asked)] == [(slot, "1.1")]
        assert st.set_aside(back, asked) == []
        assert ("学到什么程度算够？", "会做课本上的常规题") in [(p.question, p.answer) for p in st.qa_pairs(back, asked)]


def test_any_problem_leaves_the_table_as_it_was() -> None:
    asked = questions("lin", rounds=1)
    args = {
        "slots": [{"slot": "主题", "answer": "高中物理"}, {"slot": "深度", "from_question": "9.9"}],
        "extras": [{"question": "学习期限", "answer": "开学前"}],
    }
    changes, errors = st.write({}, asked, args, now=NOW)
    assert errors and not changes and changes.onto({}) == {}


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ({}, "没有要写的内容"),
        ({"slots": [{"slot": "兴趣", "answer": "x"}]}, "slot 只能是"),
        ({"slots": [{"slot": "主题", "answer": "x", "from_question": "1.1"}]}, "只填一个"),
        ({"slots": [{"slot": "主题"}]}, "只填一个"),
        ({"slots": [{"slot": "主题", "answer": "x"}, {"slot": "主题", "answer": "y"}]}, "填了两次"),
        ({"slots": [{"slot": "主题", "answer": "字" * 501}]}, "最多 500"),
        ({"extras": [{"question": "主题", "answer": "x"}]}, "是六项之一"),
        ({"extras": [{"question": "", "answer": "x"}]}, "名目要写"),
        ({"extras": [{"question": "期限", "answer": " "}]}, "内容要写"),
        ({"extras": [{"question": f"事{n}", "answer": "x"} for n in range(11)]}, "补充最多 10 条"),
        ({"clear": ["兴趣"]}, "没有「兴趣」这一项"),
        ({"slots": "主题"}, "slots"),
    ],
)
def test_a_call_that_breaks_a_rule_is_refused_with_the_reason(args: dict[str, Any], expected: str) -> None:
    assert any(expected in problem for problem in refused({}, questions("lin", rounds=1), args))


def test_an_empty_string_in_the_field_not_used_means_not_given() -> None:
    asked = questions("lin", rounds=1)
    table = written({}, asked, {"slots": [{"slot": "深度", "answer": "", "from_question": "1.1"}, {"slot": "主题", "answer": " 物理 ", "from_question": ""}]})
    assert [(row.slot, row.answer, row.ref) for row in st.slot_rows(table, asked)] == [
        ("主题", "物理", None),
        ("深度", "会做课本上的常规题", "1.1"),
    ]


def test_extras_are_kept_by_name_in_the_order_first_written() -> None:
    table = written({}, [], {"extras": [{"question": "学习期限", "answer": "开学前"}, {"question": "偏好", "answer": "多做题"}]})
    table = written(table, [], {"extras": [{"question": "学习期限", "answer": "寒假结束前"}]})
    assert st.extras(table) == [("学习期限", "寒假结束前"), ("偏好", "多做题")]
    table = written(table, [], {"clear": ["学习期限"]})
    assert st.extras(table) == [("偏好", "多做题")]


def test_a_turns_edits_merge_key_by_key_onto_a_table_that_moved_on() -> None:
    """The turn before was written late: this turn started from the older
    table, and its edits land on the newer one without undoing it."""
    asked = questions("lin", rounds=1)
    older: st.Table = {}
    this_turn, errors = st.write(older, asked, {"slots": [{"slot": "深度", "from_question": "1.1"}]}, now=NOW)
    assert errors == []
    newer = written({}, asked, stated("lin"))  # what the late write put in the row
    merged = this_turn.onto(newer)
    assert st.missing_slots(merged, asked) == ["起点", "讲解风格"]
    assert st.extras(merged) == [("学习期限", "开学前")]


def test_edits_made_one_after_another_in_a_turn_add_up() -> None:
    asked = questions("lin", rounds=1)
    first, _ = st.write({}, asked, {"slots": [{"slot": "深度", "from_question": "1.1"}, {"slot": "主题", "answer": "物理"}]}, now=NOW)
    second, _ = st.write(first.onto({}), asked, {"clear": ["深度"], "slots": [{"slot": "起点", "from_question": "1.2"}]}, now=NOW)
    both = first.then(second)
    assert both.onto({}) == second.onto(first.onto({}))
    assert "slot:深度" in both.remove and "slot:深度" not in both.put
    # Cleared, then filled again within the turn: the put wins.
    third, _ = st.write(both.onto({}), asked, {"slots": [{"slot": "深度", "answer": "会做题"}]}, now=NOW)
    assert "slot:深度" not in both.then(third).remove


def test_two_merged_turns_that_left_one_question_in_two_slots_are_caught() -> None:
    asked = questions("lin", rounds=1)
    one, _ = st.write({}, asked, {"slots": [{"slot": "深度", "from_question": "1.1"}]}, now=NOW)
    other, _ = st.write({}, asked, {"slots": [{"slot": "起点", "from_question": "1.1"}]}, now=NOW)
    merged = other.onto(one.onto({}))
    assert st.doubled(merged, asked) == ["题 1.1 同时在「深度」「起点」里"]
    assert st.doubled(one.onto({}), asked) == []


def test_the_table_as_the_chat_reads_it() -> None:
    asked = questions("lin", rounds=1)
    assert st.table_text({}, []) == "\n".join(
        [
            "主题：（空）",
            "范围：（空）",
            "目的：（空）",
            "深度：（空）",
            "起点：（空）",
            "讲解风格：（空）",
            "补充：（无）",
            "问卷里答了、从没填进过任何一项的题：（无）",
            "还空着：主题、范围、目的、深度、起点、讲解风格",
        ]
    )
    table = written({}, asked, stated("lin"))
    table = written(table, asked, {"slots": [{"slot": "深度", "from_question": "1.1"}, {"slot": "起点", "from_question": "1.2"}]})
    table = written(table, asked, {"clear": ["起点"]})
    assert st.table_text(table, asked) == "\n".join(
        [
            "主题：高中物理（用户自己说的）",
            "范围：必修第一册（用户自己说的）",
            "目的：预习新课（用户自己说的）",
            "深度：学到什么程度算够？ → 会做课本上的常规题（问卷 1.1）",
            "起点：（空）",
            "讲解风格：（空）",
            "补充：学习期限：开学前",
            "问卷里答了、从没填进过任何一项的题：",
            "  1.3 你喜欢老师怎么讲？ → 多举生活里的例子",
            "填进过、后来被换掉或清掉的题（交接时不带，还要用就重新填）：",
            "  1.2 你说「基础还行」。更接近哪一种？ → 学过，但速度、力这些要翻书才想得起来",
            "还空着：起点、讲解风格",
        ]
    )
