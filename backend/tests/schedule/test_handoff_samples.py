"""The schedule system handoff doc's week tables and load query, reproduced."""

import pytest

from services.schedule.derived import daily_load, overdue_sources, task_status
from tests.schedule.samples import FIRST_PLACED, SOURCES, day, samples, tasks

# The doc's status words (完成 / 过期 / 待办) <- TaskStatus.
_STATUS_WORD = {"done": "完成", "overdue": "过期", "todo": "待办"}


@pytest.mark.parametrize(
    ("week_name", "tasks_name", "week", "today"),
    [
        ("start_week1", "tasks_start", 0, None),
        ("sat_before_week1", "tasks_sat_before", 0, 5),
        ("sat_after_week2", "tasks_sat_after", 1, 5),
    ],
)
def test_week_tables_match_doc(week_name: str, tasks_name: str, week: int, today: int | None) -> None:
    all_tasks = tasks(tasks_name)
    loads = daily_load(all_tasks, start=day(week * 7), end=day(week * 7 + 6))
    computed = []
    for offset, load in zip(range(week * 7, week * 7 + 7), loads, strict=True):
        on_day = [t for t in all_tasks if t.planned_date == day(offset)]
        computed.append(
            {
                "day": offset,
                "study_day": offset % 7 < 5,
                "tasks": [
                    {
                        "course": t.item_ref.split("-")[0],
                        "number": t.sequence,
                        "status": None
                        if today is None
                        else _STATUS_WORD[task_status(t.planned_date, t.completed_at, today=day(today))],
                    }
                    for t in on_day
                ],
                "load": load.load,
            }
        )
    assert computed == samples()["weeks"][week_name]


def test_load_query_week2_weekdays_matches_doc() -> None:
    loads = daily_load(tasks("tasks_sat_after"), start=day(7), end=day(11))
    assert [{"day": (d.day - day(0)).days, "load": d.load} for d in loads] == samples()["load_week2_weekdays"]
    assert [d.load for d in loads] == [2, 3, 3, 3, 0]


def test_saturday_only_physics_is_overdue() -> None:
    unfinished = [t for t in tasks("tasks_sat_before") if t.completed_at is None]
    assert overdue_sources(unfinished, FIRST_PLACED, today=day(samples()["today"])) == [SOURCES["物理"]]


def test_saturday_replan_only_moves_physics_lesson_2() -> None:
    before = {t.item_ref: t.planned_date for t in tasks("tasks_sat_before")}
    after = {t.item_ref: t.planned_date for t in tasks("tasks_sat_after")}
    moved = {ref for ref in before if before[ref] != after[ref]}
    assert moved == {"物理-2"} and after["物理-2"] == day(samples()["moved_to"])
