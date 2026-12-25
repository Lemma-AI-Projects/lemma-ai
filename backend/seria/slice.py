"""Compact, budget-capped Seria context slice for Global Agent system prompts.

Pure deterministic formatter (zero LLM, zero DB): takes a `SeriaState` and
returns `(prompt_block, digest)` so the chat turn and the Agent Context
transparency panel share one exact source of truth.

Returns `("", {"initialized": False})` when a Space has no Seria chunks yet,
following the same "no empty placeholder" rule as Learner State and Mala.
"""

from __future__ import annotations

from typing import Any

from seria.detour import detour_stack
from seria.frontier import compute_ready_frontier, rolling_horizon_status
from seria.fsm import is_terminal
from seria.types import SeriaChunk, SeriaState

DEFAULT_SERIA_SLICE_MAX_CHARS = 1200


def _format_chunk_line(chunk: SeriaChunk) -> str:
    parts = [f"- [{chunk.status}] {chunk.title} (id={chunk.id}, kind={chunk.chunk_kind})"]
    if chunk.objective:
        parts.append(f"  目标：{chunk.objective}")
    meta: list[str] = [f"呈现={chunk.presentation_kind}"]
    if chunk.method_hint:
        meta.append(f"教法={chunk.method_hint}")
    if chunk.pinned_by_user:
        meta.append("用户已固定")
    parts.append(f"  属性：{' · '.join(meta)}")
    if chunk.completion_spec is not None:
        parts.append(f"  完成判据：{chunk.completion_spec.evidence_target}")
    if chunk.source_refs:
        parts.append(f"  关联资料：{', '.join(chunk.source_refs[:4])}")
    if chunk.checkpoint is not None:
        cp = chunk.checkpoint
        cp_bits: list[str] = []
        if cp.summary:
            cp_bits.append(cp.summary)
        if cp.surface_state_ref:
            cp_bits.append(f"位置={cp.surface_state_ref}")
        if cp.step_index > 0:
            cp_bits.append(f"step={cp.step_index}")
        if cp_bits:
            parts.append(f"  断点续接：{' | '.join(cp_bits)}")
    return "\n".join(parts)


def render_seria_slice(
    state: SeriaState,
    *,
    max_chars: int = DEFAULT_SERIA_SLICE_MAX_CHARS,
) -> tuple[str, dict[str, Any]]:
    """Build `(prompt_block, digest)` from the Space's current `SeriaState`."""
    if state.revision == 0 and not state.chunks:
        return "", {"initialized": False, "revision": 0}

    ordered = sorted(state.chunks.values(), key=lambda c: (c.order_key, c.id))
    active_chunks = [c for c in ordered if not c.is_composite and c.status == "active"]
    paused_chunks = [c for c in ordered if not c.is_composite and c.status == "paused"]
    stack = detour_stack(state)
    frontier = compute_ready_frontier(state, limit=3)
    horizon = rolling_horizon_status(state)

    sections: list[str] = [
        f"【Seria 当前学习序列（rev {state.revision}）】"
        "\n以下为本空间已确认的学习序列与断点，回答时自然承接当前节点；不要自行改写已完成的历史。"
    ]

    if active_chunks:
        sections.append("当前进行中：")
        for ch in active_chunks[:2]:
            sections.append(_format_chunk_line(ch))

    if stack:
        stack_titles = [
            f"{state.chunks[cid].title}({cid})"
            for cid in stack
            if cid in state.chunks
        ]
        sections.append(f"绕路栈（Detour）：{' -> '.join(stack_titles)}")

    if paused_chunks:
        sections.append("已暂停待续接（含断点）：")
        for ch in paused_chunks[:2]:
            sections.append(_format_chunk_line(ch))

    # Ready Frontier (exclude chunks already printed in active/paused above)
    shown_ids = {c.id for c in active_chunks[:2]} | {c.id for c in paused_chunks[:2]}
    upcoming = [f for f in frontier if f.chunk_id not in shown_ids]
    if upcoming:
        sections.append("接下来可开始（Ready Frontier）：")
        for item in upcoming[:3]:
            pin_tag = " [已固定]" if item.pinned_by_user else ""
            sections.append(
                f"- {item.title}{pin_tag} (id={item.chunk_id}, {item.chunk_kind}/{item.presentation_kind})"
            )

    far_milestones = [
        c
        for c in ordered
        if c.is_composite and not is_terminal(c.status) and c.horizon_tier == "far"
    ]
    if far_milestones:
        titles = "、".join(c.title for c in far_milestones[:4])
        sections.append(f"远期里程碑（待惰性展开）：{titles}")

    text = "\n".join(sections)
    truncated = False
    if len(text) > max_chars:
        suffix = "\n…（Seria 切片已按预算截断）"
        cut = max(0, max_chars - len(suffix))
        text = text[:cut].rstrip() + suffix
        truncated = True

    active_ref = (
        {
            "id": active_chunks[0].id,
            "title": active_chunks[0].title,
            "hasCheckpoint": active_chunks[0].checkpoint is not None,
        }
        if active_chunks
        else None
    )
    digest: dict[str, Any] = {
        "initialized": True,
        "revision": state.revision,
        "activeChunk": active_ref,
        "pausedCount": len(paused_chunks),
        "detourStack": stack,
        "readyFrontier": [
            {"id": item.chunk_id, "title": item.title, "status": item.status}
            for item in frontier
        ],
        "needsExpansion": any(h.needs_expansion for h in horizon),
        "truncated": truncated,
    }
    return text, digest
