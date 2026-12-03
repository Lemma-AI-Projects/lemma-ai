"""Tool declaration registry (既有注册位风格，仿 ai/config 路由表 / ai/agents).

Declarations (name / description / parameters) are DATA registered
here, not hardcoded in business code. HANDLERS are injected by services at call
time (ai/ never imports services). Adding a tool = register a ToolSpec here +
write a service handler + bind them; the tool loop is untouched.

Parameter schemas are deliberately LOOSE top-level shapes: providers don't
strictly enforce FunctionDeclaration schemas (and deep $ref/anyOf nesting is a
compatibility minefield), so the schema is a hint for the model — the thick
field rules live in the skill body, and the VERDICT is the Pydantic validation
in the service handler (FC schema 是提示、skill 是教材、Pydantic 是法律).
"""

from collections.abc import Sequence
from functools import lru_cache

from ai.skills import catalog
from ai.tools.types import ToolSpec

# Tool names (the model calls these by name; keep stable).
LOAD_SKILL = "load_skill"
RENDER_DESMOS_GRAPH = "render_desmos_graph"
RENDER_DESMOS_3D_GRAPH = "render_desmos_3d_graph"
READ_CURRENT_GRAPH = "read_current_graph"
ASK_QUESTIONNAIRE = "ask_questionnaire"
START_COURSE_GENERATION = "start_course_generation"
WRITE_COURSE_SLOTS = "write_course_slots"
READ_COURSE_OUTLINE = "read_course_outline"
ASK_COURSE_DECISION = "ask_course_decision"
REVISE_COURSE = "revise_course"

# Limits in the descriptions are hints; schemas/questionnaire.py enforces them.
_QUESTIONNAIRE_DESCRIPTION = (
    "向用户发一份问卷：1 到 6 道选择题，用户点选后一次提交。"
    "用在：继续之前需要用户拿主意或补充背景，要问的事不止一件，而且能用选项概括。"
    "不要用在：只有一件小事要问（直接在文字里问）；用户已经说清的事；需要用户长篇描述的事。"
    "每道题给 2 到 6 个具体、互不重叠的选项；不要写「其他」，界面自带，用户可以自己写。"
    "调用之前先用一两句话回应用户、说明为什么要问；问卷一发出，这一轮回答就结束，"
    "之后不能再说话。每个回答最多发一份。用户不交、直接打字，这份问卷就关闭，不能再交。"
)


def questionnaire_tool_spec() -> ToolSpec:
    """ask_questionnaire: the same declaration in every conversation. A
    question is a title, options and whether several may be picked; what an
    answer is used for is the caller's business."""
    return ToolSpec(
        name=ASK_QUESTIONNAIRE,
        description=_QUESTIONNAIRE_DESCRIPTION,
        parameters={
            "type": "object",
            "properties": {
                "questions": {
                    "type": "array",
                    "description": "问卷的题，1 到 6 道",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string", "description": "题干：直接问用户的一句话，120 字以内"},
                            "options": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "2 到 6 个预设选项，每个 60 字以内；不要写「其他」「自己写」",
                            },
                            "multiple": {"type": "boolean", "description": "可以选多个时为 true，默认单选"},
                        },
                        "required": ["title", "options"],
                    },
                }
            },
            "required": ["questions"],
        },
    )


def write_course_slots_spec(slots: Sequence[str]) -> ToolSpec:
    """write_course_slots: fill the course conversation's slot table."""
    names = "、".join(slots)
    return ToolSpec(
        name=WRITE_COURSE_SLOTS,
        description=(
            f"把问清的需求填进槽位表。六项是：{names}。一次可以填多项，返回最新的整张表和还空着的项。"
            "用户自己说清的填 answer；用户在问卷里答了的填 from_question（题号，槽位表里列着），"
            "题干和回答由系统照用户提交的原文取。用户自己打字说的、六项装不下但对课程有用的事填进 extras；"
            "问卷里的回答不要抄进 extras。"
            "同一项再填就换成新的；clear 清空某一项。一次调用里先清后填。"
            "有一条不合格，整次都不写，返回里写明原因。只写表，不发卡片，用户看不到这次调用。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "slots": {
                    "type": "array",
                    "description": "要填的项，每项一条；answer 和 from_question 只填一个",
                    "items": {
                        "type": "object",
                        "properties": {
                            "slot": {"type": "string", "enum": list(slots), "description": "填的是哪一项"},
                            "answer": {
                                "type": "string",
                                "description": (
                                    "用户自己打字说的：写他的意思，尽量用他自己的说法，不添加他没说的内容；"
                                    "问卷里的回答不要抄进来，用 from_question"
                                ),
                            },
                            "from_question": {
                                "type": "string",
                                "description": "用户在问卷里答的：那道题的题号，比如 \"1.2\"",
                            },
                        },
                        "required": ["slot"],
                    },
                },
                "extras": {
                    "type": "array",
                    "description": "用户自己打字说的、六项装不下但对课程有用的事，每件事一条；同一个名目再写就换成新的",
                    "items": {
                        "type": "object",
                        "properties": {
                            "question": {"type": "string", "description": "简短的名目，比如「学习期限」"},
                            "answer": {"type": "string", "description": "一句内容，用户的意思"},
                        },
                        "required": ["question", "answer"],
                    },
                },
                "clear": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "要清空的项：六项之一，或者某条补充的名目",
                },
            },
        },
    )


def ask_course_decision_spec() -> ToolSpec:
    """ask_course_decision: the course's own questionnaire, fixed by the
    program; no arguments."""
    return ToolSpec(
        name=ASK_COURSE_DECISION,
        description=(
            "发一份问卷请用户拿主意：课程生成好或改好以后，问他确认还是要改；生成或修改没有成功时，问他要不要再试。"
            "问卷的题目和选项由系统按课程现在的情况定，不带参数。问卷一发出，这一轮就结束，之后不能再说话。"
            "用户在问卷里点了确认、再试一次或不改了，系统照他的选择执行。"
        ),
        parameters={"type": "object", "properties": {}},
    )


def revise_course_spec() -> ToolSpec:
    """revise_course: start revising after the user's words; no arguments
    (the program takes his words verbatim)."""
    return ToolSpec(
        name=REVISE_COURSE,
        description=(
            "按用户的修改意见修改课程的知识地图和课表。只在用户这句话（他打的字，或他在过目问卷的「其他」里写的那句）"
            "本身说清了要改什么时调用；是问题、闲话或说不清的，不要调用。"
            "不带参数：系统取他这句话的原文交给修改的那一步，你不用转述。返回 started 才算开始修改。"
        ),
        parameters={"type": "object", "properties": {}},
    )


def start_course_generation_spec() -> ToolSpec:
    """start_course_generation: no arguments — the hand-over reads the slot
    table and nothing else."""
    return ToolSpec(
        name=START_COURSE_GENERATION,
        description=(
            "槽位表六项都填上以后，把课程交给系统生成。不带参数，只看槽位表。"
            "还有空着的项会被拒绝，返回里列出空着的是哪几项。"
            "成功后课程开始生成，对话里出现课程卡片。"
        ),
        parameters={"type": "object", "properties": {}},
    )


_REGISTRY: dict[str, ToolSpec] = {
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
    READ_COURSE_OUTLINE: ToolSpec(
        name=READ_COURSE_OUTLINE,
        description=(
            "读出这段对话生成的那门课的课表：课程名，每一章、每个单元、每节课的标题、目标和"
            "知识点。用户问课程里有什么、怎么安排、第几课讲什么时，先调用本工具，再照着读出"
            "的内容回答，不要凭印象说。只读不改，课表不能在对话里修改。无需任何参数。"
        ),
        parameters={"type": "object", "properties": {}},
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
}


def tool_spec(name: str) -> ToolSpec:
    if name == LOAD_SKILL:
        return _load_skill_spec()
    if name == ASK_QUESTIONNAIRE:
        return questionnaire_tool_spec()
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
