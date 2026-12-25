"""Detour Stack mechanics: mid-flight remedial/curiosity push & auto-rebound.

When a learner hits a gap mid-Chunk (e.g., confusing short vs long vowels in
Arabic word recognition), Global Agent pushes one or more detour Chunks onto
the active Chunk (`detour_of = target_id`). The target pauses in `detoured`
with its checkpoint preserved. As soon as all detour Chunks targeting it reach
a terminal state (`completed` or `skipped`), the stack automatically pops and
returns the target Chunk to `active` — supporting both multi-step and nested
detours (capped at `MAX_DETOUR_DEPTH = 2`).
"""

from __future__ import annotations

from seria.fsm import is_terminal
from seria.types import SeriaChunk, SeriaState


def detour_depth(chunks: dict[str, SeriaChunk], chunk_id: str) -> int:
    """Number of `detour_of` hops from `chunk_id` to a non-detour root.

    Returns 0 for a normal Chunk, 1 for a direct detour, 2 for a nested detour.
    Cycle-guarded: returns `len(chunks) + 1` if a cycle is ever encountered so
    the validator immediately rejects it.
    """
    depth = 0
    seen: set[str] = {chunk_id}
    current = chunks.get(chunk_id)
    while current is not None and current.detour_of is not None:
        parent_id = current.detour_of
        if parent_id in seen:
            return len(chunks) + 1
        seen.add(parent_id)
        depth += 1
        current = chunks.get(parent_id)
    return depth


def non_terminal_detours_of(
    chunks: dict[str, SeriaChunk], target_chunk_id: str
) -> list[SeriaChunk]:
    """Ordered list of unfinished detour chunks currently stacked on `target_chunk_id`."""
    siblings = [
        c
        for c in chunks.values()
        if c.detour_of == target_chunk_id and not is_terminal(c.status)
    ]
    siblings.sort(key=lambda c: (c.order_key, c.id))
    return siblings


def detour_stack(state: SeriaState) -> list[str]:
    """Ordered chain from the deepest suspended root down to the current detour leaf.

    Example: `["C2", "D1"]` when `C2` is `detoured` and `D1` is `active` with
    `D1.detour_of == "C2"`. Returns `[]` when no detour is in progress.
    """
    active_detours = [
        c
        for c in state.chunks.values()
        if c.detour_of is not None and c.status in ("active", "paused", "detoured")
    ]
    if not active_detours:
        return []
    # Prefer the deepest currently active detour leaf.
    active_detours.sort(
        key=lambda c: (
            0 if c.status == "active" else 1,
            -detour_depth(state.chunks, c.id),
            c.order_key,
            c.id,
        )
    )
    leaf = active_detours[0]
    chain: list[str] = [leaf.id]
    seen: set[str] = {leaf.id}
    cursor = leaf
    while cursor.detour_of is not None and cursor.detour_of not in seen:
        seen.add(cursor.detour_of)
        chain.append(cursor.detour_of)
        nxt = state.chunks.get(cursor.detour_of)
        if nxt is None:
            break
        cursor = nxt
    chain.reverse()
    return chain


def resolve_detour_completion(
    chunks: dict[str, SeriaChunk], finished_chunk_id: str
) -> tuple[str | None, str | None]:
    """After `finished_chunk_id` reaches a terminal status, advance or rebound.

    Returns `(promoted_next_detour_id, auto_returned_target_id)`:
    - If `finished_chunk_id` is not a detour, returns `(None, None)`.
    - If another sibling detour on the same target is still unfinished:
      promotes the first `queued`/`ready` sibling to `ready` (if needed) and
      returns `(sibling.id, None)`.
    - If ALL detours on `target_id` are now terminal and `target.status == "detoured"`:
      restores `target.status = "active"` and returns `(None, target.id)`.
    """
    finished = chunks.get(finished_chunk_id)
    if finished is None or finished.detour_of is None:
        return None, None

    target_id = finished.detour_of
    remaining = non_terminal_detours_of(chunks, target_id)
    if remaining:
        nxt = remaining[0]
        if nxt.status == "queued":
            nxt.status = "ready"
        return nxt.id, None

    target = chunks.get(target_id)
    if target is not None and target.status == "detoured":
        target.status = "active"
        return None, target.id
    return None, None
