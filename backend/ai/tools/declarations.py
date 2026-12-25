"""Tool declaration registry (既有注册位风格，仿 ai/config 路由表 / ai/agents).

Declarations (name / description / parameters / result_kind) are DATA registered
here, not hardcoded in business code. HANDLERS are injected by services at call
time (ai/ never imports services). Adding a tool = register a ToolSpec here +
write a service handler + bind them; the tool loop is untouched.

Parameter schemas are deliberately LOOSE top-level shapes: providers don't
strictly enforce FunctionDeclaration schemas (and deep $ref/anyOf nesting is a
compatibility minefield), so the schema is a hint for the model — the thick
field rules live in the skill body, and the VERDICT is the Pydantic validation
in the service handler (FC schema 是提示、skill 是教材、Pydantic 是法律).
"""

from functools import lru_cache

from ai.skills import catalog
from ai.tools.types import ToolSpec

# Tool names (the model calls these by name; keep stable).
LOAD_POINT_VIDEO = "load_point_video"
LOAD_SKILL = "load_skill"
RENDER_DESMOS_GRAPH = "render_desmos_graph"
RENDER_DESMOS_3D_GRAPH = "render_desmos_3d_graph"
READ_CURRENT_GRAPH = "read_current_graph"
# Space Context (资料层): the space's own material — read it, and add to it.
READ_PAGE = "read_page"
SAVE_NOTE = "save_note"
# Space Memory: what this space should still know in a conversation that has not
# happened yet. Not the same thing as a note — a note is material, a memory is
# a conclusion the two of you reached.
REMEMBER = "remember"
# Learner State: the ONE write path into the knowledge state. The agent may
# record what the learner actually did; it may never declare what they know.
RECORD_EVIDENCE = "record_evidence"
# User Home (Global User Layer): the agent's ONLY way to reach the layer that
# follows the learner between spaces — and it can only PROPOSE. Confirming is the
# user's own act on their Home page; no tool exists that confirms, and no tool
# writes a confirmed line. One-off requests are not proposals.
PROPOSE_HOME_PREFERENCE = "propose_home_preference"
# Seria P2: controlled real-time sequence intervention tools.
# - `propose_seria_detour`: L3 focused remedial detour (auto-rebounds on completion).
# - `propose_seria_adjustment`: L2 proposal-only queue for skips/reorders/edits.
PROPOSE_SERIA_DETOUR = "propose_seria_detour"
PROPOSE_SERIA_ADJUSTMENT = "propose_seria_adjustment"

_REGISTRY: dict[str, ToolSpec] = {
    LOAD_POINT_VIDEO: ToolSpec(
        name=LOAD_POINT_VIDEO,
        description=(
            "加载用户此刻正在观看的学习点视频，以便结合视频画面、板书与讲解来回答。"
            "当用户的问题需要看到视频内容才能准确解释时调用；纯概念性、与画面无关的"
            "问题无需调用。无需任何参数——始终加载用户当前正在看的那个学习点。"
        ),
        # Argless: the handler always loads the CURRENT point (request-scoped),
        # never a model-chosen one — enforces 「每轮取当前学习点、非粘性」.
        parameters={"type": "object", "properties": {}},
        result_kind="media",
    ),
    RENDER_DESMOS_GRAPH: ToolSpec(
        name=RENDER_DESMOS_GRAPH,
        description=(
            "渲染一张可交互的 Desmos 函数图卡片给用户（函数曲线、不等式阴影、"
            "滑块、可拖拽点、极坐标、参数方程）。首次使用前必须先调用 load_skill "
            "加载 desmos-graphing 技能获取完整参数规范；每个回答最多调用一次。"
        ),
        # Loose top-level shape only — expression-level field rules live in the
        # desmos-graphing skill; schemas/desmos.py is the enforcement.
        parameters={
            "type": "object",
            "properties": {
                "expressions": {
                    "type": "array",
                    "description": "表达式列表（字段规范见 desmos-graphing 技能）",
                    "items": {"type": "object"},
                },
                "mathBounds": {
                    "type": "object",
                    "description": "初始视口 {left,right,bottom,top}（数字）",
                },
                "degreeMode": {"type": "boolean"},
                "polarMode": {"type": "boolean"},
                "xAxisLabel": {"type": "string"},
                "yAxisLabel": {"type": "string"},
            },
            "required": ["expressions"],
        },
    ),
    RENDER_DESMOS_3D_GRAPH: ToolSpec(
        name=RENDER_DESMOS_3D_GRAPH,
        description=(
            "渲染一张可交互的 Desmos 3D 立体图卡片给用户（三维曲面、空间点与"
            "曲线、球坐标方程、参数曲面、旋转体、滑块）。首次使用前必须先调用 "
            "load_skill 加载 desmos-3d-graphing 技能获取完整参数规范；每个回答"
            "最多画一张图。二维平面图请用 render_desmos_graph。"
        ),
        # Loose top-level shape only — field rules live in the 3D skill;
        # schemas/desmos.py (Desmos3DGraphPayload) is the enforcement.
        # No zAxisLabel: the 3D settings surface only exposes x/y labels
        # (verified in-browser 2026-07-09).
        parameters={
            "type": "object",
            "properties": {
                "expressions": {
                    "type": "array",
                    "description": "表达式列表（字段规范见 desmos-3d-graphing 技能）",
                    "items": {"type": "object"},
                },
                "degreeMode": {"type": "boolean"},
                "xAxisLabel": {"type": "string"},
                "yAxisLabel": {"type": "string"},
            },
            "required": ["expressions"],
        },
    ),
    READ_CURRENT_GRAPH: ToolSpec(
        name=READ_CURRENT_GRAPH,
        description=(
            "读取本会话最新一张 Desmos 图的当前表达式内容（包含用户手动编辑后的"
            "最新状态），返回值的 kind 字段标明它是 2D 还是 3D 图。用户要求修改"
            "之前画的图时，必须先调用本工具了解现状。注意：本工具只读不改——图"
            "不会自动更新，读取后必须再调用与 kind 匹配的 render 工具"
            "（render_desmos_graph / render_desmos_3d_graph）输出完整的新图参数"
            "才算完成修改。无需任何参数。"
        ),
        parameters={"type": "object", "properties": {}},
    ),
    READ_PAGE: ToolSpec(
        name=READ_PAGE,
        description=(
            "读取学习者某个空间里一块板块的正文。系统提示里的空间清单只有标题和类型，"
            "没有正文。只要回答需要用到某块板的实际内容（解释、引用、比较、总结），"
            "就必须先调用本工具把正文取回来；取不到时说清取不到，绝不要根据标题猜内容。"
            "参数 page 传板块标题或它的 id。若返回 ambiguous，说明标题对上了多块板，"
            "把候选告诉用户或改用 id 重试，不要自己挑一个。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "page": {
                    "type": "string",
                    "description": "板块的标题或 id",
                }
            },
            "required": ["page"],
        },
    ),
    SAVE_NOTE: ToolSpec(
        name=SAVE_NOTE,
        description=(
            "把一段结论存成当前空间里的一篇新笔记，之后它会出现在空间清单里、也能被"
            "read_page 读到。用户说「把这个存下来」「记到空间里」「帮我记一下」这类话时"
            "调用。本工具只能新建，不会改动用户已有的板。调用成功后必须把返回的标题"
            "念给用户确认；没有成功返回就绝不要说已经存好了。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "笔记标题（简短，一行）",
                },
                "content": {
                    "type": "string",
                    "description": "笔记正文（Markdown，可含小标题与列表）",
                },
            },
            "required": ["title", "content"],
        },
    ),
    REMEMBER: ToolSpec(
        name=REMEMBER,
        description=(
            "把一件「以后还得记得」的事记进当前空间，让未来**另一个对话**里的你能"
            "接得上。适合：用户做出的决定、定下的计划、说过的偏好或取舍（例："
            "「先解决 A，暂时不做 B」）。不适合：闲聊、过程、一次性的问题、"
            "任何关于他会不会的内容判断。\n"
            "写法：一到两句；**脱离这次对话也看得懂** —— 不要写「刚才那个」「上面提到"
            "的」，把对象写全。\n"
            "用户明确让你记住某事，或你们刚达成一个以后仍然成立的结论时调用。"
            "调用成功后，必须在回答里把记下的内容说一遍让用户看见；"
            "没有成功返回就绝不要说已经记住了。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "这条记忆本身，一到两句，脱离上下文也看得懂",
                },
            },
            "required": ["text"],
        },
    ),
    RECORD_EVIDENCE: ToolSpec(
        name=RECORD_EVIDENCE,
        description=(
            "记录一条学习证据 —— 用户在某一个知识点上**实际做出来的对或错**。"
            "这是唯一能改变「学习状态」的写入面；状态由系统按证据算出，"
            "你既不能直接设置它，也不能凭印象断言某人的水平。\n"
            "只在有真实作答时调用：你出了题、用户答了、你判定对错；"
            "**用户自己交上来的一道题和答案同样算**（他做了、你核对了对错，就该记）。"
            "用户只是说「我会」「我学过」**不是证据** —— 那要出题去验。\n"
            "hintUsed 最重要的一条，容易漏：**这一轮你帮过忙吗？**\n"
            "  你给了一句提示 / 指了一个方向 / 举了一个例子 / 直接给了答案 —— "
            "任何一条都算 true，**哪怕他随后自己补完了**。\n"
            "  只有他**在你没给任何帮助的情况下**自己做出来的，才算 false。\n"
            "这不是自我批评，是一条会被核对的记录：带着提示做对会被写成 INERT"
            "（写进库但**不改变**掌握状态）。漏报会让系统把「你扶着他走完」"
            "算成「他自己走完了」，而那正是撤除帮助这件事唯一的数据来源 —— "
            "一个记不住自己帮了多少的系统，永远学不会少帮一点。\n"
            "不确定就写 true：宁可少算一次成功，不可多算。\n"
            "basis 的选择很重要：\n"
            "  verified —— 你能给出一个确定的对照（算得出的数值、可核对的结论），"
            "把那个对照写进 reasoning；这类证据一条就能定案。\n"
            "  judged  —— 只能按标准/要点判断（开放式作答），也把判断理由写进 "
            "reasoning；这类证据需要**两条独立记录**才定案。\n"
            "不要为了让状态好看而选用 verified。写完把结果如实告诉用户。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "item": {
                    "type": "string",
                    "description": "知识点（用空间知识结构里的名称）",
                },
                "verdict": {
                    "type": "string",
                    "enum": ["correct", "incorrect"],
                    "description": "用户这次作答的对错",
                },
                "basis": {
                    "type": "string",
                    "enum": ["verified", "judged"],
                    "description": "verified=有确定对照；judged=按要点判断",
                },
                "reasoning": {
                    "type": "string",
                    "description": (
                        "verified：你据以判定的那个确定事实（答案是什么）；"
                        "judged：判断理由（按什么要点判的）"
                    ),
                },
                "hintUsed": {
                    "type": "boolean",
                    "description": (
                        "这一轮你是否给过任何帮助（提示 / 方向 / 例子 / 答案）。"
                        "**他随后自己补完也算 true**；只有完全没帮才是 false。"
                        "不确定就写 true —— 漏报会把「你扶着他」记成「他自己做到」。"
                    ),
                },
            },
            "required": ["item", "verdict", "reasoning", "hintUsed"],
        },
    ),
    PROPOSE_HOME_PREFERENCE: ToolSpec(
        name=PROPOSE_HOME_PREFERENCE,
        description=(
            "提议把一条**长期**信息记进用户的 Home —— 那一层跨空间跟着他走："
            "换到别的学习空间、别的对话，都还成立。\n"
            "适合：他明确说这是长期的（例：「以后都尽量简洁一点」「我一直对"
            "哲学感兴趣」「我是做前端的」）。\n"
            "**不适合**：一次性的要求（例：「这次讲详细一点」「这道题用中文讲」）"
            "—— 那属于这次对话，不要提议。也不适合：关于他会不会的判断"
            "（那是 record_evidence）、这个空间里发生过的事（那是 remember）。\n"
            "kind：preference = 他希望你怎么教他；interest = 他长期关注的方向。\n"
            "text 写成**他的口吻、脱离上下文也看得懂**的一句话，别写「刚才说的那个」。\n"
            "调用成功后：**这只是提议，没有生效**。必须如实告诉用户「我先记着，"
            "你去 Home 页确认一下才会长期生效」，**绝不能说已经记住了**。"
            "已经提议过（返回 already_proposed）就不要再说了。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["preference", "interest"],
                    "description": "preference=教学偏好；interest=长期兴趣",
                },
                "text": {
                    "type": "string",
                    "description": "这条长期信息本身，一句话，脱离上下文也看得懂",
                },
            },
            "required": ["kind", "text"],
        },
    ),
    PROPOSE_SERIA_DETOUR: ToolSpec(
        name=PROPOSE_SERIA_DETOUR,
        description=(
            "当学习者在当前 Seria 单元中明确暴露反复混淆、先修缺口或卡壳时，向当前单元"
            "临时压入 1–2 步短补救单元（L3 先做后告知，完成后自动回弹主线，用户可一键撤销）。\n"
            "不要因一次孤立笔误或随口提问调用；只在确实需要暂停主线做针对性辨析/微练习时使用。"
            "必须如实写清 confusionSummary（具体混淆了什么）和 reason（为何要绕路）。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "confusionSummary": {
                    "type": "string",
                    "description": "学习者遇到的具体混淆或先修缺口，例如：混淆了 كِتاب 与 كاتِب 的长短元音",
                },
                "reason": {
                    "type": "string",
                    "description": "为何需要临时插入补救单元（供界面透明度核对展示）",
                },
                "kpRef": {
                    "type": "string",
                    "description": "可选：关联的知识点标识或名称",
                },
            },
            "required": ["confusionSummary", "reason"],
        },
    ),
    PROPOSE_SERIA_ADJUSTMENT: ToolSpec(
        name=PROPOSE_SERIA_ADJUSTMENT,
        description=(
            "向学习者提交一条 Seria 序列调整**提案（L2 待确认）**，绝不直接改写序列或动用户已固定的单元。\n"
            "适用场景：建议跳过已掌握单元（skip_chunk）、建议调整未开始队列顺序（reorder_chunks）、"
            "建议微调某单元学习目标（update_objective）、或建议另开一条探索/复习轨道（create_track）。\n"
            "调用成功后必须告诉用户：这只是放进提案收件箱的建议，需要他确认才会生效。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["skip_chunk", "reorder_chunks", "update_objective", "create_track"],
                    "description": "调整类型",
                },
                "summary": {
                    "type": "string",
                    "description": "一句话提案标题，给学习者看",
                },
                "reason": {
                    "type": "string",
                    "description": "提出该调整的依据与理由",
                },
                "chunkId": {
                    "type": "string",
                    "description": "skip_chunk / update_objective 时必填的目标 chunkId",
                },
                "trackId": {
                    "type": "string",
                    "description": "reorder_chunks 时必填的目标 trackId",
                },
                "orderedIds": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "reorder_chunks 时必填的未开始 chunkId 新顺序",
                },
                "newObjective": {
                    "type": "string",
                    "description": "update_objective 时必填的新目标描述",
                },
                "trackKind": {
                    "type": "string",
                    "enum": ["exploration", "review"],
                    "description": "create_track 时必填：exploration（探索轨）或 review（复习轨）",
                },
                "trackTitle": {
                    "type": "string",
                    "description": "create_track 时必填的新轨道标题",
                },
            },
            "required": ["action", "summary", "reason"],
        },
    ),
}


def tool_spec(name: str) -> ToolSpec:
    if name == LOAD_SKILL:
        return _load_skill_spec()
    spec = _REGISTRY.get(name)
    if spec is None:
        raise KeyError(f"unknown tool declaration '{name}'")
    return spec


@lru_cache(maxsize=1)
def _load_skill_spec() -> ToolSpec:
    """The skill-activation tool, built from the registry at first use.

    Level-1 progressive disclosure: the CATALOG (name + description per skill)
    is embedded in this tool's description — the single injection point, so no
    prompt template ever grows a skills section. The `skill` parameter is an
    enum over discovered names (官方实现指南: constrain to valid names so the
    model can't hallucinate a skill).
    """
    skills = catalog()
    lines = "\n".join(
        f"- {skill.name}: {skill.description}" for skill in skills
    )
    return ToolSpec(
        name=LOAD_SKILL,
        description=(
            "加载一项技能的完整使用说明。以下技能可用；当任务匹配某项技能的"
            "描述时，先调用本工具加载其说明，再按说明行动：\n" + lines
        ),
        parameters={
            "type": "object",
            "properties": {
                "skill": {
                    "type": "string",
                    "enum": [skill.name for skill in skills],
                    "description": "要加载的技能名",
                }
            },
            "required": ["skill"],
        },
    )
