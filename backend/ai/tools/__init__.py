"""Function-calling tool foundation (boundary types + declaration registry).

Framework tool types never appear here — only Lemma boundary types. The tool
loop lives in the AIClient facade; framework translation in ai/conversion.py.
"""

from ai.tools.declarations import (
    ASK_COURSE_DECISION,
    ASK_QUESTIONNAIRE,
    LOAD_SKILL,
    READ_COURSE_OUTLINE,
    READ_CURRENT_GRAPH,
    RENDER_DESMOS_3D_GRAPH,
    RENDER_DESMOS_GRAPH,
    REVISE_COURSE,
    START_COURSE_GENERATION,
    WRITE_COURSE_SLOTS,
    ask_course_decision_spec,
    questionnaire_tool_spec,
    revise_course_spec,
    start_course_generation_spec,
    tool_spec,
    write_course_slots_spec,
)
from ai.tools.types import (
    ToolBinding,
    ToolCall,
    ToolHandler,
    ToolResult,
    ToolSpec,
)

__all__ = [
    "ASK_COURSE_DECISION",
    "ASK_QUESTIONNAIRE",
    "LOAD_SKILL",
    "READ_COURSE_OUTLINE",
    "READ_CURRENT_GRAPH",
    "RENDER_DESMOS_3D_GRAPH",
    "RENDER_DESMOS_GRAPH",
    "REVISE_COURSE",
    "START_COURSE_GENERATION",
    "WRITE_COURSE_SLOTS",
    "ToolBinding",
    "ToolCall",
    "ToolHandler",
    "ToolResult",
    "ToolSpec",
    "ask_course_decision_spec",
    "questionnaire_tool_spec",
    "revise_course_spec",
    "start_course_generation_spec",
    "tool_spec",
    "write_course_slots_spec",
]
