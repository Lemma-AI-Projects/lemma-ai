"""What each schedule-book action decides, before it writes. Pure;
schedule-book layer (never imports the rules layer).

The actions read one source's tasks under the user's schedule lock, ask here,
and either write exactly what was decided or raise the returned code.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from services.schedule.errors import TASK_COMPLETED, TASK_NOT_FOUND, TASK_ORDER_VIOLATION
from services.schedule.ordering import order_violations
from services.schedule.types import NewTask, OrderKey, TaskMove


@dataclass(frozen=True)
class Existing:
    """One stored task of the source the action is about."""

    key: OrderKey
    completed: bool


def _unfinished(existing: Sequence[Existing]) -> dict[str, OrderKey]:
    return {task.key.item_ref: task.key for task in existing if not task.completed}


def placement(existing: Sequence[Existing], tasks: Sequence[NewTask]) -> tuple[list[NewTask], str | None]:
    """放入: (tasks to insert, refusal code).

    Items the source already has a task for are skipped, finished or not;
    within the batch the first task for an item wins. Refused as a whole
    (task_order_violation) when the source's unfinished tasks would then be
    out of order.
    """
    known = {task.key.item_ref for task in existing}
    new: list[NewTask] = []
    for task in tasks:
        if task.item_ref in known:
            continue
        known.add(task.item_ref)
        new.append(task)
    after = [
        *_unfinished(existing).values(),
        *(OrderKey(item_ref=t.item_ref, sequence=t.sequence, planned_date=t.planned_date) for t in new),
    ]
    return new, (TASK_ORDER_VIOLATION if order_violations(after) else None)


def move_refusal(existing: Sequence[Existing], moves: Sequence[TaskMove]) -> str | None:
    """改期: every item must be an unfinished task of this source and the
    result must keep order; otherwise the refusal code for the whole batch."""
    by_item = {task.key.item_ref: task for task in existing}
    for move in moves:
        task = by_item.get(move.item_ref)
        if task is None:
            return TASK_NOT_FOUND
        if task.completed:
            return TASK_COMPLETED
    after = _unfinished(existing)
    for move in moves:
        after[move.item_ref] = after[move.item_ref].model_copy(update={"planned_date": move.planned_date})
    return TASK_ORDER_VIOLATION if order_violations(list(after.values())) else None


def withdrawal(
    existing: Sequence[Existing], item_refs: Sequence[str] | None
) -> tuple[list[str], str | None]:
    """撤走: (item_refs to delete, refusal code).

    None means every unfinished task. A named item that is completed refuses
    the batch; a named item that does not exist counts as already withdrawn.
    """
    if item_refs is None:
        return list(_unfinished(existing)), None
    by_item = {task.key.item_ref: task for task in existing}
    if any(by_item[ref].completed for ref in item_refs if ref in by_item):
        return [], TASK_COMPLETED
    return [ref for ref in dict.fromkeys(item_refs) if ref in by_item], None


def valid_progress(reported: float) -> bool:
    return math.isfinite(reported) and 0 <= reported <= 1


def progress_to_store(*, current: float, completed: bool, reported: float) -> float | None:
    """记进度: the value to store, or None to leave the task unchanged
    (already completed, or not larger than what is stored — progress only
    grows, so a repeated or late report changes nothing)."""
    if completed or reported <= current:
        return None
    return reported
