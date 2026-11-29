"""API contract for course library reads (rules 第十章). Wire format is camelCase."""

import uuid

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class _Wire(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class KnowledgePointOut(_Wire):
    id: str
    name: str


class SyllabusLessonOut(_Wire):
    id: uuid.UUID
    number: int  # 第几课, counted top to bottom
    title: str
    goal: str
    weight: int  # 份量 = number of points
    points: list[KnowledgePointOut]


class SyllabusUnitOut(_Wire):
    id: uuid.UUID
    name: str
    lessons: list[SyllabusLessonOut]


class SyllabusChapterOut(_Wire):
    id: uuid.UUID
    name: str
    units: list[SyllabusUnitOut]


class SyllabusOut(_Wire):
    """查课表. Before the syllabus is written: name null, chapters empty."""

    name: str | None
    chapters: list[SyllabusChapterOut]


class KnowledgeEdgeOut(_Wire):
    """`before` / `after` are point ids: learning `after` requires `before`."""

    before: str
    after: str


class KnowledgeMapOut(_Wire):
    """查知识地图. Before the map is written: both lists empty."""

    points: list[KnowledgePointOut]
    edges: list[KnowledgeEdgeOut]
