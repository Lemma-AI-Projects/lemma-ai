"""Global conversation plugin tools (Desmos 2D/3D 四件套, the questionnaire;
future plugins land here).

Builds the per-turn ToolBindings that chat_service binds to the pydantic-ai
framework loop. The tool TRUTH is single: specs from ai/tools/declarations,
handlers here, validation in schemas/desmos.py.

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
- card_emitted enforces one card per turn ACROSS tools (the message
  tool_json is a single card slot — one drawing, 2D or 3D, or one
  questionnaire per turn).
- last_graph_id lets read_current_graph see a graph rendered EARLIER IN THIS
  SAME TURN; otherwise it resolves through the persisted tool_json chain.

Handlers never raise for business failures — they return structured statuses
({"status": "rejected"/"invalid"/...}) so the model self-corrects inside the
tool loop instead of killing the stream.

The questionnaire (ask_questionnaire) is bound when CHAT_QUESTIONNAIRE_ENABLED
is on, and always in the course chat. It is the same tool everywhere: its
card ends the turn (end_turn) and stands on its own (fallback_text); the
user answers it next.

What later turns are shown of a call (ToolResult.record, kept by
services/tool_records.py) leaves the large content out: a skill's full text,
a graph's expressions. A note in its place says so.
"""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from pydantic import BaseModel, ValidationError

from ai import (
    LOAD_SKILL,
    READ_CURRENT_GRAPH,
    RENDER_DESMOS_3D_GRAPH,
    RENDER_DESMOS_GRAPH,
    ToolBinding,
    ToolCall,
    ToolResult,
    questionnaire_tool_spec,
    render_template,
    tool_spec,
)
from ai.skills import skill_body, skill_names
from ai.tools import ToolHandler
from core.config import settings
from core.database import AsyncSessionLocal
from schemas.desmos import Desmos3DGraphPayload, DesmosGraphPayload
from services import desmos_graph_service, questionnaire_service


@dataclass
class TurnToolContext:
    loaded_skills: set[str] = field(default_factory=set)
    card_emitted: bool = False
    last_graph_id: uuid.UUID | None = None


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


def build_global_tools(
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID | None,
    ctx: TurnToolContext | None = None,
    questionnaire: bool = False,
) -> list[ToolBinding]:
    """The plugin ToolBindings for one turn.

    conversation_id is None only when the conversation row may not exist yet
    (new conversation's first turn) — graphs are then created unlinked and the
    message tool_json carries the link.

    `ctx` lets a caller bind more tools that share this turn's card slot;
    `questionnaire` (the course chat) binds the questionnaire whatever the
    setting says.
    """
    ctx = ctx if ctx is not None else TurnToolContext()

    async def load_skill_handler(
        call: ToolCall,
    ) -> AsyncIterator[ToolResult]:
        name = str(call.args.get("skill", ""))
        if name not in skill_names():
            yield ToolResult(
                response={"status": "unknown_skill", "available": skill_names()}
            )
            return
        ctx.loaded_skills.add(name)
        yield ToolResult(
            response={"status": "loaded", "skill": _wrapped_spec(name)},
            record={"status": "loaded", "note": render_template("tool_record_skill_loaded")},
        )

    def make_render_handler(config: RenderConfig):
        async def render_handler(
            call: ToolCall,
        ) -> AsyncIterator[ToolResult]:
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
                    },
                    record={
                        "status": "spec_required",
                        "note": render_template("tool_record_spec_required"),
                    },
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
    ) -> AsyncIterator[ToolResult]:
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
        yield ToolResult(
            response=response,
            record={"status": "ok", "kind": kind, "note": render_template("tool_record_graph_read")},
        )

    bindings = [
        ToolBinding(spec=tool_spec(LOAD_SKILL), handler=load_skill_handler),
        *(
            ToolBinding(
                spec=tool_spec(config.tool_name),
                handler=make_render_handler(config),
            )
            for config in _RENDER_CONFIGS
        ),
        ToolBinding(spec=tool_spec(READ_CURRENT_GRAPH), handler=read_handler),
    ]
    if questionnaire or settings.chat_questionnaire_enabled:
        bindings.append(
            ToolBinding(spec=questionnaire_tool_spec(), handler=questionnaire_handler(ctx))
        )
    return bindings


def questionnaire_handler(ctx: TurnToolContext) -> ToolHandler:
    """ask_questionnaire: validate, then send the card and end the turn."""

    async def handler(call: ToolCall) -> AsyncIterator[ToolResult]:
        if ctx.card_emitted:
            yield ToolResult(
                response={"status": "rejected", "reason": render_template("tool_one_card")}
            )
            return
        questions, errors = questionnaire_service.parse_questions(call.args)
        if errors:
            yield ToolResult(response={"status": "invalid", "errors": errors})
            return
        card = questionnaire_service.make_card(questions)
        ctx.card_emitted = True
        yield ToolResult(
            response={"status": "sent", "questionnaireId": card["questionnaireId"]},
            card=card,
            end_turn=True,
            fallback_text=questionnaire_service.FALLBACK_TEXT,
        )

    return handler
