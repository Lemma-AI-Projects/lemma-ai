"""Pure deterministic revision-ledger replayer for Seria P4 audits & benchmarks.

Replays `seria_revisions` from revision 0 through the pure `seria.apply_patches`
kernel to verify:
1. Revision numbers are gapless (`1, 2, ..., N`).
2. Every historical revision still satisfies all 12 Zero-Trust invariants under
   the current kernel rules (catching regressions after kernel upgrades).
3. Frozen terminal learning history (`completed`, `skipped`, `archived`) is
   never mutated or overwritten by any subsequent revision (aside from the
   legal `completed -> archived` milestone archival).
"""

from __future__ import annotations

import uuid
from collections.abc import Collection

from pydantic import TypeAdapter

from evals.seria.types import ReplayVerification
from seria import (
    PatchBatchRequest,
    RevisionRecord,
    SeriaError,
    SeriaPatch,
    SeriaState,
    apply_patches,
)
from seria.fsm import is_terminal

_PATCH_LIST_ADAPTER = TypeAdapter(list[SeriaPatch])


def replay_revisions(
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    revisions: list[RevisionRecord],
    *,
    known_methods: Collection[str] | None = None,
) -> tuple[SeriaState, ReplayVerification]:
    """Replay revisions from rev 0 and return `(reconstructed_state, verification)`."""
    ordered = sorted(revisions, key=lambda r: r.revision)
    state = SeriaState(space_id=space_id, user_id=user_id, revision=0)
    errors: list[str] = []
    contiguous = True
    terminal_mutations = 0
    replayed = 0

    for rev in ordered:
        expected_next = state.revision + 1
        if rev.revision != expected_next:
            contiguous = False
            errors.append(
                f"revision gap: expected {expected_next}, found {rev.revision}"
            )
            break

        try:
            patches = _PATCH_LIST_ADAPTER.validate_python(rev.patches)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"rev {rev.revision}: invalid patch payload ({exc})")
            break

        req = PatchBatchRequest(
            expected_revision=state.revision,
            actor=rev.actor,
            autonomy_level=rev.autonomy_level,
            trigger_kind=rev.trigger_kind,
            reason=rev.reason,
            evidence_refs=list(rev.evidence_refs),
            patches=patches,
            approved_proposal=rev.trigger_kind == "proposal_accept",
            allow_l2_escalation=False,
        )
        prev_terminal = {
            cid: (c.status, c.title, c.objective, c.order_key)
            for cid, c in state.chunks.items()
            if is_terminal(c.status)
        }

        try:
            res = apply_patches(
                state,
                req,
                known_methods=known_methods,
                now=rev.created_at,
            )
        except SeriaError as exc:
            errors.append(f"rev {rev.revision}: [{exc.code}] {exc.message}")
            break

        if not res.applied:
            errors.append(f"rev {rev.revision}: patch batch did not apply")
            break

        new_state = res.new_state
        # Check frozen terminal immutability across the transition.
        for cid, (old_status, old_title, old_obj, old_order) in prev_terminal.items():
            after = new_state.chunks.get(cid)
            if after is None:
                terminal_mutations += 1
                errors.append(f"rev {rev.revision}: terminal chunk {cid!r} vanished")
                continue
            status_changed = after.status != old_status and not (
                old_status in ("completed", "skipped") and after.status == "archived"
            )
            if (
                status_changed
                or after.title != old_title
                or after.objective != old_obj
                or after.order_key != old_order
            ):
                terminal_mutations += 1
                errors.append(
                    f"rev {rev.revision}: terminal chunk {cid!r} mutated "
                    f"({old_status} -> {after.status})"
                )

        state = new_state
        replayed += 1

    return (
        state,
        ReplayVerification(
            replayed_count=replayed,
            final_revision=state.revision,
            contiguous=contiguous,
            terminal_mutations=terminal_mutations,
            errors=errors,
        ),
    )
