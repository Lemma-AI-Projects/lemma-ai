"""Global conversation plugin tools (Desmos 2D/3D 四件套; future plugins land here).

Builds the per-turn ToolBindings shared by BOTH channels — chat_service
(pydantic-ai framework loop) and companion_service (native gemini loop). The
tool TRUTH is single: specs from ai/tools/declarations, handlers here,
validation in schemas/desmos.py; each channel only adapts dispatch.

The two Desmos render tools (2D / 3D) share ONE handler pipeline via
`_make_render_handler(config)` — gate, auto-teach, one-card rule, zero-trust
validation and persistence are maintained in a single place; a `RenderConfig`
per variant supplies the skill name, payload model and card type. Adding the
next Desmos variant (geometry, ...) is one more config + skill + declaration.

Handlers are closures over this turn's user/conversation context (ai/ never
imports services). All handlers share one mutable TurnToolContext:

- loaded_skills gates each render tool on ITS OWN skill: Pydantic can reject
  malformed payloads, but it cannot catch "valid yet quietly wrong" graphs
  (unescaped \\sin parses as s*i*n — plots fine, plots WRONG). Forcing the
  model to see the spec first shuts down that error class.
- card_emitted enforces 一轮一图 ACROSS variants (the message tool_json is a
  single card slot — one drawing per turn, be it 2D or 3D).
- last_graph_id lets read_current_graph see a graph rendered EARLIER IN THIS
  SAME TURN; otherwise it resolves through the persisted tool_json chain.
- memories_written collects what `remember` wrote during THIS turn, so the
  answer's digest can report it separately from the memories the turn started
  with (see the field's own comment) — nothing in the tool loop reads it.

Handlers never raise for business failures — they return structured statuses
({"status": "rejected"/"invalid"/...}) so the model self-corrects inside the
tool loop instead of killing the stream.
"""

import logging
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, ValidationError
from sqlalchemy import select

from ai import (
    LOAD_SKILL,
    PROPOSE_HOME_PREFERENCE,
    PROPOSE_SERIA_ADJUSTMENT,
    PROPOSE_SERIA_DETOUR,
    READ_CURRENT_GRAPH,
    READ_PAGE,
    RECORD_EVIDENCE,
    REMEMBER,
    RENDER_DESMOS_3D_GRAPH,
    RENDER_DESMOS_GRAPH,
    SAVE_NOTE,
    ToolBinding,
    ToolCall,
    ToolProgress,
    ToolResult,
    tool_spec,
)
from ai.coordinator import (
    EVENT_LEARNER_STATE_UPDATED,
    SOURCE_CHAT,
    CoordinatorEvent,
)
from ai.skills import skill_body, skill_names
from core.database import AsyncSessionLocal
from models.doc import Page
from models.knowledge import KnowledgeEvidence
from schemas.desmos import Desmos3DGraphPayload, DesmosGraphPayload
from seria import (
    ChunkMetaUpdate,
    ReorderChunksPatch,
    SeriaError,
    TransitionStatusPatch,
    UpdateChunkMetaPatch,
)
from services import (
    coordinator_service,
    desmos_graph_service,
    doc_service,
    evidence_entry,
    knowledge_service,
    seria_service,
    space_memory_service,
    user_home_service,
)

logger = logging.getLogger(__name__)


@dataclass
class TurnToolContext:
    loaded_skills: set[str] = field(default_factory=set)
    card_emitted: bool = False
    last_graph_id: uuid.UUID | None = None
    # Space Memory written during THIS turn. Reported alongside the memories the
    # turn already had: the context digest is frozen when the turn starts (so it
    # describes the same moment as the prompt), which means a memory written now
    # is by definition NOT in this turn's context. Listing the two separately is
    # what keeps the panel honest about that.
    memories_written: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class RenderConfig:
    """Everything variant-specific about one Desmos render tool."""

    tool_name: str
    skill_name: str
    payload_model: type[BaseModel]
    card_type: str
    kind: str  # desmos_graphs.kind value


_RENDER_CONFIGS = (
    RenderConfig(
        tool_name=RENDER_DESMOS_GRAPH,
        skill_name="desmos-graphing",
        payload_model=DesmosGraphPayload,
        card_type="desmos_graph",
        kind="2d",
    ),
    RenderConfig(
        tool_name=RENDER_DESMOS_3D_GRAPH,
        skill_name="desmos-3d-graphing",
        payload_model=Desmos3DGraphPayload,
        card_type="desmos_3d_graph",
        kind="3d",
    ),
)

# kind -> the render tool that redraws graphs of that kind (read tool's note).
_RENDER_TOOL_BY_KIND = {
    config.kind: config.tool_name for config in _RENDER_CONFIGS
}
_SKILL_BY_KIND = {config.kind: config.skill_name for config in _RENDER_CONFIGS}


def _wrapped_spec(skill_name: str) -> str:
    """Skill body in the structured tag (官方实现指南: content identification)."""
    return (
        f'<skill_content name="{skill_name}">\n'
        f"{skill_body(skill_name)}\n"
        f"</skill_content>"
    )


def _match_space_page(
    rows: list[tuple[Page, str]], wanted: str
) -> Page | list[Page] | None:
    """Resolve the model's `page` argument against one space's pages.

    Returns the Page, a list of pages (ambiguous) or None (no match) — the two
    failure shapes the model must be able to tell apart. Exact id first, then
    exact title (case-folded). Substring matching is deliberately absent: a
    request for 「微积分」 hitting both 「微积分入门」 and 「微积分习题」 is exactly
    the silent mis-read this rule exists to prevent, and the same "不猜" rule
    governs the Learner State evidence writer.
    """
    try:
        as_id = uuid.UUID(wanted)
    except (ValueError, AttributeError, TypeError):
        as_id = None
    if as_id is not None:
        for page, _ in rows:
            if page.id == as_id:
                return page
    key = wanted.strip().casefold()
    matches = [page for page, _ in rows if page.title.strip().casefold() == key]
    if len(matches) == 1:
        return matches[0]
    return matches or None


def build_global_tools(
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID | None,
    project_id: uuid.UUID | None = None,
    on_memory_written: Callable[[dict], None] | None = None,
    on_seria_event: Callable[[dict], None] | None = None,
) -> list[ToolBinding]:
    """The plugin ToolBindings for one turn.

    conversation_id is None only when the conversation row may not exist yet
    (new conversation's first turn) — graphs are then created unlinked and the
    message tool_json carries the link (course_planning precedent).

    project_id is the learn space this turn runs in (None outside a space).
    Every space-scoped tool is gated on it: without a space there is no
    material to read and nowhere to write, and the handlers say so instead of
    failing — the Learner State evidence tool needs the same argument, so this
    signature carries both features.

    on_memory_written is how this turn's memory writes reach the answer's
    digest. A callback rather than a return value because the bindings are
    handed to the model loop, not inspected by it; and rather than a field the
    caller reads off afterwards because the caller (chat_service) already owns
    the local list it wants filled.
    """
    ctx = TurnToolContext()

    async def load_skill_handler(
        call: ToolCall,
    ) -> AsyncIterator[ToolProgress | ToolResult]:
        name = str(call.args.get("skill", ""))
        if name not in skill_names():
            yield ToolResult(
                response={"status": "unknown_skill", "available": skill_names()}
            )
            return
        ctx.loaded_skills.add(name)
        yield ToolResult(response={"status": "loaded", "skill": _wrapped_spec(name)})

    def make_render_handler(config: RenderConfig):
        async def render_handler(
            call: ToolCall,
        ) -> AsyncIterator[ToolProgress | ToolResult]:
            if config.skill_name not in ctx.loaded_skills:
                # 门禁 + 自动补课：不是干拒（真跑观察到模型被拒后会放弃并让
                # 用户"稍等"），而是把本工具的规范全文直接递回去，让下一轮就
                # 能按规范重试——自愈从两步缩为一步，token 成本相同。
                ctx.loaded_skills.add(config.skill_name)
                yield ToolResult(
                    response={
                        "status": "spec_required",
                        "spec": _wrapped_spec(config.skill_name),
                        "instruction": (
                            "本次调用未执行。上面是绘图参数规范：请立即按规范"
                            f"检查/修正你的参数，并重新调用 {config.tool_name} "
                            "完成绘图。不要询问用户、不要说稍等。"
                        ),
                    }
                )
                return
            if ctx.card_emitted:
                yield ToolResult(
                    response={
                        "status": "rejected",
                        "reason": "每个回答最多画一张图；请在讲解中使用已生成的图",
                    }
                )
                return
            try:
                payload = config.payload_model.model_validate(call.args)
            except ValidationError as exc:
                yield ToolResult(
                    response={
                        "status": "invalid",
                        "errors": [
                            {
                                "loc": ".".join(str(part) for part in error["loc"]),
                                "msg": error["msg"],
                            }
                            for error in exc.errors()
                        ],
                    }
                )
                return
            async with AsyncSessionLocal() as db:
                graph = await desmos_graph_service.create_graph(
                    db,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    ai_params=payload.model_dump(by_alias=True, exclude_none=True),
                    kind=config.kind,
                )
            ctx.card_emitted = True
            ctx.last_graph_id = graph.id
            yield ToolResult(
                response={"status": "created", "graphId": str(graph.id)},
                card={"type": config.card_type, "graphId": str(graph.id)},
            )

        return render_handler

    async def read_handler(
        call: ToolCall,
    ) -> AsyncIterator[ToolProgress | ToolResult]:
        graph_id = ctx.last_graph_id
        if graph_id is None and conversation_id is not None:
            async with AsyncSessionLocal() as db:
                graph_id = await desmos_graph_service.find_latest_graph_id(
                    db, conversation_id=conversation_id
                )
        if graph_id is None:
            yield ToolResult(response={"status": "no_graph"})
            return
        async with AsyncSessionLocal() as db:
            snapshot = await desmos_graph_service.read_graph_snapshot(
                db, user_id=user_id, graph_id=graph_id
            )
        if snapshot is None:
            yield ToolResult(response={"status": "no_graph"})
            return
        kind = str(snapshot.get("kind", "2d"))
        render_tool = _RENDER_TOOL_BY_KIND.get(kind, RENDER_DESMOS_GRAPH)
        response: dict = {
            "status": "ok",
            **snapshot,
            # 防"只读当成已改"幻觉（真跑观察到：模型 read 完直接宣布改好了）：
            # 把下一步指令放在离模型决策最近的位置——函数返回值里。
            "note": (
                f"这只是当前图（kind={kind}）的快照，图并未被修改。要完成修改，"
                f"必须立即调用 {render_tool} 输出完整的新图参数。在该调用成功"
                "返回之前，绝对不要声称图已修改。"
            ),
        }
        skill_name = _SKILL_BY_KIND.get(kind)
        if skill_name is not None and skill_name not in ctx.loaded_skills:
            # 读图九成是为了改图：把对应 kind 的规范直接搭在快照上，改图链路
            # 从三步（read -> 补课 -> render）缩成两步，消除中途放弃的窗口。
            ctx.loaded_skills.add(skill_name)
            response["spec"] = _wrapped_spec(skill_name)
        yield ToolResult(response=response)

    async def read_page_handler(
        call: ToolCall,
    ) -> AsyncIterator[ToolProgress | ToolResult]:
        """Read one board's text, by title or id, inside THIS space only.

        The scope is project_id, never "any page of this user": the tool exists
        to answer "what does my space hold", and a cross-space read would let
        the model mix two spaces' material into one answer.
        """
        if project_id is None:
            yield ToolResult(
                response={
                    "status": "no_space",
                    "note": "当前对话不属于任何空间，读不到板块。",
                }
            )
            return
        wanted = str(call.args.get("page", "")).strip()
        if not wanted:
            yield ToolResult(
                response={"status": "invalid", "note": "page 不能为空（传标题或 id）。"}
            )
            return
        async with AsyncSessionLocal() as db:
            rows = await doc_service.list_project_pages(
                db, user_id=user_id, project_id=project_id
            )
            if rows is None:
                yield ToolResult(response={"status": "no_space"})
                return
            match = _match_space_page(rows, wanted)
            if match is None:
                yield ToolResult(
                    response={
                        "status": "not_found",
                        "available": [page.title for page, _ in rows],
                        "note": (
                            "没有标题匹配的板块。上面是这个空间的全部标题，"
                            "请从中选一个重试，不要编造内容。"
                        ),
                    }
                )
                return
            if isinstance(match, list):
                yield ToolResult(
                    response={
                        "status": "ambiguous",
                        "candidates": [
                            {"id": str(page.id), "title": page.title}
                            for page in match
                        ],
                        "note": "标题对上了多块板，请让用户挑，或改用 id 重试。",
                    }
                )
                return
            loaded = await doc_service.get_page_blocks(
                db, user_id=user_id, page_id=match.id
            )
        if loaded is None:
            yield ToolResult(response={"status": "not_found"})
            return
        page, blocks = loaded
        titles = [p.title for p, _ in rows]
        yield ToolResult(
            response={
                "status": "ok",
                "id": str(page.id),
                "title": page.title,
                "kind": page.kind,
                "position": titles.index(page.title) + 1,
                "total": len(titles),
                "text": doc_service.blocks_to_text(blocks),
                "note": "以上是该板正文全文。若还要别的板，用标题再调一次本工具。",
            }
        )

    async def save_note_handler(
        call: ToolCall,
    ) -> AsyncIterator[ToolProgress | ToolResult]:
        """Store a conclusion as a NEW board in this space. Never edits one.

        Only-create is the V1 shape of the "永不自动改用户画布" red line: an
        Agent that can append into a board the user wrote cannot be trusted to
        leave the user's own words alone. Creating is additive and reversible
        (the user can delete it); editing is neither.
        """
        if project_id is None:
            yield ToolResult(
                response={
                    "status": "no_space",
                    "note": "当前对话不属于任何空间，没有地方可存。",
                }
            )
            return
        title = str(call.args.get("title", "")).strip()
        content = str(call.args.get("content", ""))
        if not title or not content.strip():
            yield ToolResult(
                response={
                    "status": "invalid",
                    "note": "title 与 content 都不能为空。",
                }
            )
            return
        blocks = doc_service.markdown_to_blocks(content)
        if not blocks:
            yield ToolResult(
                response={"status": "invalid", "note": "content 解析后是空的。"}
            )
            return
        async with AsyncSessionLocal() as db:
            created = await doc_service.create_page_with_blocks(
                db,
                user_id=user_id,
                project_id=project_id,
                title=title,
                blocks=blocks,
            )
        if created is None:
            yield ToolResult(response={"status": "no_space"})
            return
        page, _ = created
        yield ToolResult(
            response={
                "status": "created",
                "pageId": str(page.id),
                "title": page.title,
                "note": (
                    "已新建这篇笔记（只新建，没有改动任何已有板块）。"
                    "请把标题念给用户确认。"
                ),
            }
        )

    async def remember_handler(
        call: ToolCall,
    ) -> AsyncIterator[ToolProgress | ToolResult]:
        """Record one memory for this space — the only Space Memory write path.

        Scoped by project_id, so a memory always belongs to the space the turn
        ran in; a turn outside a space has nowhere to put one and says so.

        Honest about being a no-op: when the same text is already remembered,
        the response says `already_remembered` and the model is told to say so
        rather than claim a fresh save. The user should be able to trust that
        "记下了" means something changed (or that nothing needed to).
        """
        if project_id is None:
            yield ToolResult(
                response={
                    "status": "no_space",
                    "note": "当前对话不属于任何空间，没有地方可以记住这件事。",
                }
            )
            return
        text = str(call.args.get("text", "")).strip()
        if not text:
            yield ToolResult(
                response={"status": "invalid", "note": "text 不能为空。"}
            )
            return
        async with AsyncSessionLocal() as db:
            result = await space_memory_service.record(
                db,
                user_id=user_id,
                project_id=project_id,
                text=text,
                conversation_id=conversation_id,
            )
        if result is None:
            # Ownership failed for a project we were handed — the same
            # not-yours/no-such collapse as everywhere else.
            yield ToolResult(response={"status": "no_space"})
            return
        memory, created = result
        written = {
            "id": str(memory.id),
            "text": memory.text,
            "created": created,
        }
        ctx.memories_written.append(written)
        if on_memory_written is not None:
            on_memory_written(written)
        yield ToolResult(
            response={
                "status": "remembered" if created else "already_remembered",
                "id": str(memory.id),
                "text": memory.text,
                "note": (
                    "已记进这个空间，之后**别的对话**里也能用到。"
                    "请在回答里把记下的内容说一遍，让用户看见。"
                    if created
                    else "这件事这个空间已经记过了，没有重复记。"
                    "请在回答里说明它已在记忆中，不要声称是刚刚新记的。"
                ),
            }
        )

    async def record_evidence_handler(
        call: ToolCall,
    ) -> AsyncIterator[ToolProgress | ToolResult]:
        """Record what the learner ACTUALLY did on one knowledge item.

        This is the only write path into Learner State, and it is deliberately
        narrow: the agent may not declare a learner's level, only report an
        answer it observed. Everything else — mastered, ready, not-yet — is
        derived from these rows by `ai/knowledge/state.py`.

        Two properties worth not "simplifying" away:

        * An unknown item is refused, not created. The service would happily
          create one (that is the agent-drafted path of the structure), but a
          chat tool doing it silently would let the model build a parallel
          knowledge structure of its own invention — and the state would then
          rest on a structure nobody reviewed. `resolve_item` first, then write.
        * `basis` maps to the evidence tier, and the mapping is the model's own
          claim about how checkable its verdict was. `verified` (tier A) needs a
          definite fact recorded in `reasoning` and settles an item on its own;
          `judged` (tier B) is the honest default for "I read the answer and
          judged it" and needs two independent records. The prompt tells the
          model not to reach for `verified` to make the state look better.
        """
        if project_id is None:
            yield ToolResult(
                response={
                    "status": "no_space",
                    "note": "当前对话不属于任何空间，没有学习状态可记。",
                }
            )
            return
        item_label = str(call.args.get("item", "")).strip()
        verdict = str(call.args.get("verdict", "")).strip().lower()
        basis = str(call.args.get("basis", "judged")).strip().lower() or "judged"
        reasoning = str(call.args.get("reasoning", "")).strip()
        # ⚠️ A **missing** `hintUsed` is read as `True`, not `False`.
        #
        # The tool schema marks it required, so a well-behaved model always sends
        # it — but a model that omits it has not said "he did it alone", it has
        # said nothing, and the two must not read the same. Defaulting to False
        # would turn every omission into an unassisted success, which is the one
        # reading the core counts (`ai/knowledge/state.py:291`), so the failure
        # would be invisible: the learner's state would inflate and nothing
        # anywhere would say why.
        #
        # Defaulting to True makes the omission *harmless* — the evidence is
        # written and does not move the state (`INERT`), and the next unassisted
        # success is the one that counts. Under-reporting help costs one
        # non-counting row; over-reporting it costs the learner's real progress.
        hint_used = call.args.get("hintUsed")
        hint_used = True if hint_used is None else bool(hint_used)
        if not item_label or verdict not in ("correct", "incorrect"):
            yield ToolResult(
                response={
                    "status": "invalid",
                    "note": "item 与 verdict 都要有（verdict 只能是 correct / incorrect）。",
                }
            )
            return
        if basis not in ("verified", "judged"):
            yield ToolResult(
                response={"status": "invalid", "note": "basis 只能是 verified / judged。"}
            )
            return
        if not reasoning:
            # An unreviewable verdict is not evidence — same rule the service
            # enforces for tier B, applied here to both tiers.
            yield ToolResult(
                response={
                    "status": "invalid",
                    "note": (
                        "reasoning 不能为空：verified 要写出你据以判定的那个确定事实，"
                        "judged 要写出判断理由。"
                    ),
                }
            )
            return

        async with AsyncSessionLocal() as db:
            item, candidates = await knowledge_service.resolve_item(
                db, project_id=project_id, item_label=item_label
            )
            if item is None:
                available = [
                    row.label for row in await knowledge_service.list_items(
                        db, project_id=project_id
                    )
                ]
                yield ToolResult(
                    response={
                        "status": "ambiguous_item" if candidates else "unknown_item",
                        "candidates": candidates,
                        "available": available,
                        "note": (
                            "这个空间的知识结构里没有这个（或对上了不止一个）。"
                            "请从 available 里选一个；如果确实不在结构里，"
                            "说明当前结构还没覆盖这件事，不要自己造一个知识点。"
                        ),
                    }
                )
                return

            try:
                evidence = await evidence_entry.admit_outcome(
                    db,
                    user_id=user_id,
                    scope_ref=evidence_entry.space_scope(project_id),
                    outcome=evidence_entry.Outcome(
                        verdict=verdict,
                        tier="A" if basis == "verified" else "B",
                        reasoning=reasoning,
                        # Already resolved above: the tool refuses an unknown
                        # item rather than letting the service invent one.
                        item_id=item.id,
                        # ⚠️ The one field that makes a success honest. The core
                        # only counts a correct answer that was both
                        # `independent` and not `hint_used`
                        # (`ai/knowledge/state.py:291`), so this is what
                        # separates "he got there" from "we walked him there" —
                        # and it is the only data a future method has for
                        # deciding to help less.
                        hint_used=hint_used,
                    ),
                    provenance=evidence_entry.Provenance(
                        surface=SOURCE_CHAT, conversation_id=conversation_id
                    ),
                )
            except knowledge_service.EvidenceRejected as rejected:
                yield ToolResult(
                    response={
                        "status": "rejected",
                        "reason": str(rejected),
                        "note": "证据没有被接受，状态未变。",
                    }
                )
                return

            state, fringes, items, _ = await knowledge_service.compute_state(
                db, project_id=project_id, user_id=user_id
            )
            # The write IS the event: the Coordinator is announced to in-process,
            # on this session, right after the evidence lands. `source="chat"`
            # because a conversation is live — that is what turns "the next item
            # is ready" into a step handed back to this turn (INTRODUCE) instead
            # of a notification (see ai/coordinator/rules.py). A failure inside
            # the Coordinator cannot fail the record: `handle_event_safely`.
            decision_record = await coordinator_service.handle_event_safely(
                db,
                user_id=user_id,
                event=CoordinatorEvent(
                    type=EVENT_LEARNER_STATE_UPDATED,
                    source=SOURCE_CHAT,
                    payload={
                        "projectId": str(project_id),
                        "evidenceId": str(evidence.id),
                        "itemId": str(item.id),
                        "itemLabel": item.label,
                        "verdict": verdict,
                        "tier": "A" if basis == "verified" else "B",
                    },
                ),
            )

            # Seria P2 reaction: evaluate whether the Coordinator finding +
            # evidence streak should push an L3 remedial detour or queue an L2
            # skip/review proposal. Never breaks `record_evidence` on error.
            seria_outcome = None
            try:
                recent_verdicts = (
                    await db.execute(
                        select(KnowledgeEvidence.verdict)
                        .where(
                            KnowledgeEvidence.project_id == project_id,
                            KnowledgeEvidence.item_id == item.id,
                        )
                        .order_by(KnowledgeEvidence.created_at.desc())
                        .limit(10)
                    )
                ).scalars().all()
                incorrect_streak = 0
                for v in recent_verdicts:
                    if v == "incorrect":
                        incorrect_streak += 1
                    else:
                        break

                finding_raw = (
                    str(decision_record.decision_payload.get("finding", "NONE")).upper()
                    if decision_record is not None and decision_record.decision_payload
                    else "NONE"
                )
                if finding_raw not in (
                    "NONE",
                    "UNSETTLED",
                    "NO_NEXT_STEP",
                    "LAPSE",
                    "STRUGGLE",
                    "NEXT_STEP",
                ):
                    finding_raw = "NONE"

                held_refs: list[str] = []
                for row in items:
                    if state.value(str(row.id)).value == "mastered":
                        held_refs.append(str(row.id))
                        if row.label:
                            held_refs.append(row.label)

                seria_outcome = await seria_service.react_to_learner_evidence(
                    db,
                    space_id=project_id,
                    user_id=user_id,
                    finding=finding_raw,  # type: ignore[arg-type]
                    item_label=item.label,
                    kp_ref=str(item.id),
                    incorrect_streak=incorrect_streak,
                    held_kp_refs=held_refs,
                    evidence_refs=[f"knowledge_evidence:{evidence.id}"],
                    conversation_id=conversation_id,
                )
                # Mark Space dirty for offline replan sweep (only if Seria exists
                # on this Space; zero-LLM, does not bump revision).
                from seria import mark_space_dirty

                dirty_flag = "state_decayed" if finding_raw == "LAPSE" else "state_changed"
                await mark_space_dirty(
                    db,
                    space_id=project_id,
                    user_id=user_id,
                    flags=[dirty_flag],
                    create_if_missing=False,
                )
            except Exception:  # noqa: BLE001 — side-channel reaction must not fail evidence
                logger.warning(
                    "seria reaction failed after record_evidence (project=%s)",
                    project_id,
                    exc_info=True,
                )

        labels = {str(row.id): row.label for row in items}
        value = state.value(str(item.id))
        response: dict = {
            "status": "recorded",
            "item": item.label,
            "verdict": verdict,
            "tier": "A" if basis == "verified" else "B",
            # The item's state AFTER the write — the model should say this
            # rather than infer it. Note this is read live, unlike the
            # learner-state block in the prompt, which was frozen when the
            # turn started.
            "itemState": value.value,
            "readyNext": [labels.get(i, i) for i in fringes.outer],
            "note": (
                "已记录。上一条 itemState 是**写入之后**的状态，请如实告诉用户，"
                "而且用词要对上：mastered = 已具备；not_mastered = 这次没做对；"
                "unassessed = 还没有定论（judged 类的证据要两条独立记录才定案）。"
                "不要把它说成别的状态，也不要替系统宣布掌握程度。"
            ),
        }
        # The Coordinator's decision for this event, handed back to the turn that
        # produced it (the "executor" for CONTINUE/REVIEW/INTRODUCE is this
        # conversation). It says WHAT to do next, never how — the Method layer
        # decides that later, and this tool result must not pre-empt it.
        if decision_record is not None and decision_record.action != "NO_ACTION":
            response["coordinator"] = {
                "action": decision_record.action,
                "target": decision_record.target,
                "reason": decision_record.reason,
                "urgency": decision_record.urgency,
                "note": (
                    "系统的下一步判断（由状态推导，不是用户的请求）："
                    f"{decision_record.action}"
                    + (f"「{decision_record.target}」" if decision_record.target else "")
                    + "。请按这个方向推进，**怎么讲由你决定**；"
                    "如果你认为它明显不适用，说明理由，不要假装执行。"
                ),
            }
        if seria_outcome is not None and seria_outcome.reaction != "no_op":
            event = seria_outcome.to_digest_event()
            response["seria"] = event
            if on_seria_event is not None:
                on_seria_event(event)
        yield ToolResult(response=response)

    async def propose_home_preference_handler(
        call: ToolCall,
    ) -> AsyncIterator[ToolProgress | ToolResult]:
        """Propose a line for the learner's Home — and never write one.

        The only tool that reaches the GLOBAL layer, and it deliberately cannot
        make anything true: the row lands as `status="candidate"`,
        `origin="agent"`, and every prompt reads confirmed rows only. Confirming
        is the user's own act on their Home page; there is no tool for it, and
        that is the design rather than a gap.

        So the wording here matters as much as the write: the model is told to
        say it is a *proposal* and point at Home. A learner who believes a
        preference is already in effect gets a surprise on the next turn, when
        the context still does not contain it.

        No `project_id` gate — Home is the one thing that is true outside a
        space, so this is the only write tool that works in a space-less
        conversation.
        """
        kind = str(call.args.get("kind", "")).strip()
        text = str(call.args.get("text", "")).strip()
        if kind not in ("preference", "interest") or not text:
            yield ToolResult(
                response={
                    "status": "invalid",
                    "note": "kind 必须是 preference 或 interest，text 不能为空。",
                }
            )
            return
        async with AsyncSessionLocal() as db:
            try:
                item, created = await user_home_service.add_item(
                    db,
                    user_id=user_id,
                    kind=kind,
                    text=text,
                    status="candidate",
                    origin="agent",
                    conversation_id=conversation_id,
                    project_id=project_id,
                )
            except ValueError as exc:
                yield ToolResult(response={"status": "invalid", "note": str(exc)})
                return
        yield ToolResult(
            response={
                "status": "proposed" if created else "already_proposed",
                "id": str(item.id),
                "text": item.text,
                "note": (
                    "已作为**待确认**项放进他的 Home 页，现在**还没有生效**。"
                    "请告诉他：去 Home 页（左侧 Home）确认一下才会长期生效。"
                    "不要说「已经记住了」。"
                    if created
                    else "这条之前已经提议过，还在等他确认，没有重复添加。"
                    "不要再提这件事。"
                ),
            }
        )

    async def propose_seria_detour_handler(
        call: ToolCall,
    ) -> AsyncIterator[ToolProgress | ToolResult]:
        if project_id is None:
            yield ToolResult(
                response={
                    "status": "no_space",
                    "note": "当前对话不属于任何学习空间，没有 Seria 序列可调整。",
                }
            )
            return
        confusion = str(call.args.get("confusionSummary", "")).strip()
        reason = str(call.args.get("reason", "")).strip()
        kp_ref = str(call.args.get("kpRef", "")).strip() or None
        if not confusion or not reason:
            yield ToolResult(
                response={
                    "status": "invalid",
                    "note": "confusionSummary 和 reason 均不能为空。",
                }
            )
            return

        ev_refs = [f"conversation:{conversation_id}"] if conversation_id else []
        async with AsyncSessionLocal() as db:
            try:
                result, prop = await seria_service.trigger_detour(
                    db,
                    space_id=project_id,
                    user_id=user_id,
                    confusion_summary=f"{confusion}（原因：{reason}）",
                    kp_ref=kp_ref,
                    evidence_refs=ev_refs,
                    thread_id=str(conversation_id) if conversation_id else None,
                )
            except SeriaError as exc:
                yield ToolResult(
                    response={
                        "status": "rejected",
                        "code": exc.code,
                        "note": f"未能插入补救单元：{exc.message}",
                    }
                )
                return

        if result.applied:
            detour_ids = [
                c.id
                for c in result.new_state.chunks.values()
                if c.detour_of is not None
                and c.created_revision == result.new_state.revision
            ]
            event = {
                "kind": "detour_pushed",
                "autonomyLevel": "L3",
                "reason": reason,
                "revision": result.new_state.revision,
                "detourChunkIds": detour_ids,
                "evidenceRefs": ev_refs,
            }
            if on_seria_event is not None:
                on_seria_event(event)
            yield ToolResult(
                response={
                    "status": "detour_pushed",
                    "revision": result.new_state.revision,
                    "detourChunkIds": detour_ids,
                    "note": (
                        "已临时压入补救单元（L3 先做后告知，完成后自动回弹主线，"
                        "用户可随时一键撤销）。请自然告知用户先一起解决这个混淆点。"
                    ),
                }
            )
            return

        if prop is not None:
            event = {
                "kind": "proposal_created",
                "autonomyLevel": "L2",
                "reason": reason,
                "proposalId": str(prop.id),
                "evidenceRefs": ev_refs,
            }
            if on_seria_event is not None:
                on_seria_event(event)
            yield ToolResult(
                response={
                    "status": "proposal_created",
                    "proposalId": str(prop.id),
                    "note": "该操作需要用户确认，已放入 L2 提案收件箱（尚未生效）。",
                }
            )
            return

        yield ToolResult(response={"status": "no_op", "note": "未产生变更。"})

    async def propose_seria_adjustment_handler(
        call: ToolCall,
    ) -> AsyncIterator[ToolProgress | ToolResult]:
        if project_id is None:
            yield ToolResult(
                response={
                    "status": "no_space",
                    "note": "当前对话不属于任何学习空间，无法提交 Seria 提案。",
                }
            )
            return
        action = str(call.args.get("action", "")).strip()
        summary = str(call.args.get("summary", "")).strip()
        reason = str(call.args.get("reason", "")).strip()
        if not summary or not reason:
            yield ToolResult(
                response={
                    "status": "invalid",
                    "note": "summary 与 reason 均不能为空。",
                }
            )
            return

        patches = []
        if action == "skip_chunk":
            chunk_id = str(call.args.get("chunkId", "")).strip()
            if not chunk_id:
                yield ToolResult(
                    response={"status": "invalid", "note": "skip_chunk 需要 chunkId。"}
                )
                return
            patches.append(TransitionStatusPatch(chunk_id=chunk_id, to_status="skipped"))
        elif action == "reorder_chunks":
            track_id = str(call.args.get("trackId", "")).strip()
            ordered_ids = call.args.get("orderedIds")
            if not track_id or not isinstance(ordered_ids, list) or not ordered_ids:
                yield ToolResult(
                    response={
                        "status": "invalid",
                        "note": "reorder_chunks 需要 trackId 与非空 orderedIds。",
                    }
                )
                return
            patches.append(
                ReorderChunksPatch(
                    track_id=track_id, ordered_ids=[str(x) for x in ordered_ids]
                )
            )
        elif action == "update_objective":
            chunk_id = str(call.args.get("chunkId", "")).strip()
            new_obj = str(call.args.get("newObjective", "")).strip()
            if not chunk_id or not new_obj:
                yield ToolResult(
                    response={
                        "status": "invalid",
                        "note": "update_objective 需要 chunkId 与 newObjective。",
                    }
                )
                return
            patches.append(
                UpdateChunkMetaPatch(
                    chunk_id=chunk_id,
                    patch_fields=ChunkMetaUpdate(objective=new_obj),
                )
            )
        elif action == "create_track":
            track_kind = str(call.args.get("trackKind", "")).strip()
            track_title = str(call.args.get("trackTitle", "")).strip()
            if track_kind not in ("exploration", "review") or not track_title:
                yield ToolResult(
                    response={
                        "status": "invalid",
                        "note": "create_track 需要 trackKind (exploration/review) 与 trackTitle。",
                    }
                )
                return
            from seria import CreateTrackPatch
            from seria.types import new_track_id

            patches.append(
                CreateTrackPatch(
                    track_id=new_track_id(),
                    kind=track_kind,  # type: ignore[arg-type]
                    title=track_title,
                    priority="normal",
                )
            )
        else:
            yield ToolResult(
                response={
                    "status": "invalid",
                    "note": "action 只能是 skip_chunk / reorder_chunks / update_objective / create_track。",
                }
            )
            return

        ev_refs = [f"conversation:{conversation_id}"] if conversation_id else []
        async with AsyncSessionLocal() as db:
            try:
                prop, created = await seria_service.create_adjustment_proposal(
                    db,
                    space_id=project_id,
                    user_id=user_id,
                    summary=summary,
                    reason=reason,
                    patches=patches,
                    evidence_refs=ev_refs,
                    actor="global_agent",
                )
            except SeriaError as exc:
                yield ToolResult(
                    response={
                        "status": "rejected",
                        "code": exc.code,
                        "note": f"提案未通过确定性校验：{exc.message}",
                    }
                )
                return

        event = {
            "kind": "proposal_created",
            "autonomyLevel": "L2",
            "reason": reason,
            "proposalId": str(prop.id),
            "evidenceRefs": ev_refs,
        }
        if on_seria_event is not None:
            on_seria_event(event)
        yield ToolResult(
            response={
                "status": "proposal_created" if created else "already_proposed",
                "proposalId": str(prop.id),
                "note": (
                    "已提交为 L2 待确认提案（尚未生效）。请如实告知用户到 Seria 提案区确认或拒绝。"
                    if created
                    else "相同的提案已在等待用户确认，未重复提交。"
                ),
            }
        )

    return [
        ToolBinding(spec=tool_spec(LOAD_SKILL), handler=load_skill_handler),
        *(
            ToolBinding(
                spec=tool_spec(config.tool_name),
                handler=make_render_handler(config),
            )
            for config in _RENDER_CONFIGS
        ),
        ToolBinding(spec=tool_spec(READ_CURRENT_GRAPH), handler=read_handler),
        ToolBinding(spec=tool_spec(READ_PAGE), handler=read_page_handler),
        ToolBinding(spec=tool_spec(SAVE_NOTE), handler=save_note_handler),
        ToolBinding(spec=tool_spec(REMEMBER), handler=remember_handler),
        ToolBinding(spec=tool_spec(RECORD_EVIDENCE), handler=record_evidence_handler),
        # The global layer's only door, and it only opens a proposal.
        ToolBinding(
            spec=tool_spec(PROPOSE_HOME_PREFERENCE),
            handler=propose_home_preference_handler,
        ),
        # Seria P2: controlled real-time Detour (L3) & adjustment proposal (L2).
        ToolBinding(
            spec=tool_spec(PROPOSE_SERIA_DETOUR),
            handler=propose_seria_detour_handler,
        ),
        ToolBinding(
            spec=tool_spec(PROPOSE_SERIA_ADJUSTMENT),
            handler=propose_seria_adjustment_handler,
        ),
    ]
