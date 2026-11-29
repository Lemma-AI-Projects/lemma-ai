"""API contract for the schedule reads (rules 第十章). Wire format is camelCase."""

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class _Wire(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class SourceOut(_Wire):
    """Who placed the task: kind (e.g. "course") and that source's own id."""

    kind: str
    id: str


class TaskOut(_Wire):
    id: uuid.UUID
    source: SourceOut
    item_ref: str  # 事项: the source's own handle, e.g. a lesson id
    title: str
    weight: int  # 份量
    sequence: int | None  # 先后 within the source
    planned_date: date
    original_planned_date: date
    progress: float  # 0..1
    completed_at: datetime | None
    status: Literal["done", "overdue", "todo"]


class DayLoadOut(_Wire):
    day: date
    load: float  # unfinished weight that day


class LoadOut(_Wire):
    comfort_load: float  # 舒适量: days above it are marked as heavy
    days: list[DayLoadOut]
