"""Values the rules layer derives on read (日程本里没有算出来的东西). Pure."""

from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta

from services.schedule.types import DayLoad, SourceRef, Task, TaskStatus


def task_status(planned_date: date, completed_at: datetime | None, *, today: date) -> TaskStatus:
    """完成 when completed_at is set; 过期 when planned before today and not
    done; otherwise 待办."""
    if completed_at is not None:
        return "done"
    return "overdue" if planned_date < today else "todo"


def remaining_weight(task: Task) -> float:
    """份量 × (1 − 进度): what is left of one task."""
    return task.weight * (1 - task.progress)


def daily_load(
    tasks: Sequence[Task],
    *,
    start: date,
    end: date,
    exclude_source: SourceRef | None = None,
) -> list[DayLoad]:
    """负荷 for every day from start to end inclusive: the unfinished weight
    of that day's tasks, each counted weight × (1 − progress), leaving out
    `exclude_source`. Summed one task at a time in the given order (as the
    handoff doc's code does)."""
    load: dict[date, float] = {}
    for task in tasks:
        if task.source == exclude_source or task.completed_at is not None:
            continue
        if start <= task.planned_date <= end:
            load[task.planned_date] = load.get(task.planned_date, 0) + remaining_weight(task)
    return [
        DayLoad(day=start + timedelta(days=offset), load=load.get(start + timedelta(days=offset), 0))
        for offset in range((end - start).days + 1)
    ]


def overdue(task: Task, *, today: date) -> bool:
    return task_status(task.planned_date, task.completed_at, today=today) == "overdue"


def sources_in_placement_order(
    sources: Sequence[SourceRef], first_placed: Mapping[SourceRef, datetime]
) -> list[SourceRef]:
    """The given sources, each once, ordered by when each first placed a
    task (the earliest created_at among its tasks still on record); ties by
    kind and id so the order never depends on how rows came back."""
    unique = list(dict.fromkeys(sources))
    return sorted(unique, key=lambda s: (first_placed[s], s.kind, s.id))


def overdue_sources(
    unfinished: Sequence[Task], first_placed: Mapping[SourceRef, datetime], *, today: date
) -> list[SourceRef]:
    """Sources with at least one overdue task, in first-placement order.
    `unfinished` is the user's unfinished tasks; `first_placed` holds the
    earliest created_at per source (one aggregate query)."""
    return sources_in_placement_order(
        [task.source for task in unfinished if overdue(task, today=today)], first_placed
    )
