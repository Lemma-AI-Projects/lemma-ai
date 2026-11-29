"""Knowledge point ids. Pure: no database, no clock."""

import hashlib
import uuid
from collections.abc import Iterable, Mapping


def canonical_point_name(name: str) -> str:
    """The form a point name is stored and compared in: leading and trailing
    whitespace removed, otherwise unchanged. Ids, uniqueness and every check
    use this form."""
    return name.strip()


def point_id(course_id: uuid.UUID, name: str, *, length: int) -> str:
    """编号 = 哈希(课程编号 + 名称) 的前 `length` 位.

    Lowercase hex prefix of sha256(f"{course_id}|{canonical name}"). Same
    course and name always give the same id, so rewriting the map keeps the
    ids of points whose names did not change.
    """
    digest = hashlib.sha256(
        f"{course_id}|{canonical_point_name(name)}".encode("utf-8")
    ).hexdigest()
    return digest[:length]


def point_ids_for(
    course_id: uuid.UUID, names: Iterable[str], *, length: int
) -> dict[str, str]:
    """Canonical name -> id for a whole map."""
    return {
        canonical_point_name(name): point_id(course_id, name, length=length)
        for name in names
    }


def colliding_names(ids: Mapping[str, str]) -> list[list[str]]:
    """Groups of names that hashed to the same id (empty when none), in the
    order the names were given. Any group refuses the whole map."""
    by_id: dict[str, list[str]] = {}
    for name, pid in ids.items():
        by_id.setdefault(pid, []).append(name)
    return [group for group in by_id.values() if len(group) > 1]
