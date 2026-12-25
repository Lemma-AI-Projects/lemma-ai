"""Agent definitions: one tool-less Agent per use case (终稿第七章).

Models are never bound at construction — routing.resolve() supplies them per
run, so "change model = edit config" stays true. The system prompt arrives via
LemmaDeps + dynamic instructions (rendered by prompts/registry in client.py),
keeping prompt ownership out of the framework.

Two families: text/video agents output str (chat/ask_video); the course agents
bind a pydantic output_type for structured generation (client.generate). The
output types live in ai/coursegen/types.py (types-only import, no cycle).
"""

from dataclasses import dataclass
from typing import Any

from pydantic_ai import Agent, RunContext

from ai.coursegen.types import ComposedCourse, Questionnaire, SearchQueries
from ai.free_course.teaching.types import TeachingSessionPlan, TeachingTurn
from ai.free_course.types import (
    AnswerFeedback,
    LearningGap,
    LearningIntent,
    LearningMap,
    Lesson,
    LessonBlueprint,
)
from ai.errors import UnsupportedCapabilityError
from ai.goal_extract import GoalDraft
from ai.seria.types import (
    SeriaDetourPlan,
    SeriaExpandPlan,
    SeriaInitPlan,
    SeriaReplanPlan,
)
from ai.types import AIUseCase
from ai.user_profile import BackgroundDraft


@dataclass
class LemmaDeps:
    system_prompt: str
    user_id: str | None = None
    course_id: str | None = None
    # Phase 3: profile lookups / db handles land here.


def _inject_system_prompt(ctx: RunContext[LemmaDeps]) -> str:
    return ctx.deps.system_prompt


def _build_agent() -> Agent[LemmaDeps, str]:
    agent: Agent[LemmaDeps, str] = Agent(deps_type=LemmaDeps)
    agent.instructions(_inject_system_prompt)
    return agent


def _build_structured_agent(output_type: type[Any]) -> Agent[LemmaDeps, Any]:
    """Agent that returns our pydantic output_type instead of str. The framework
    type stays inside ai/; client.generate hands back the validated instance."""
    agent: Agent[LemmaDeps, Any] = Agent(deps_type=LemmaDeps, output_type=output_type)
    agent.instructions(_inject_system_prompt)
    return agent


text_chat_agent = _build_agent()
# The course-planning intro is a plain streaming-text turn (own prompt only).
course_plan_intro_agent = _build_agent()
# Video agents serve the framework engine path (AI_VIDEO_ENGINE=pydantic_ai);
# the native engine takes the system prompt directly, without an Agent.
video_qa_agent = _build_agent()
video_summary_agent = _build_agent()
video_locate_agent = _build_agent()
# AI 伴学: grounded video Q&A. The native engine streams it (gemini_video); this
# framework agent only serves the pydantic_ai engine path, like the other video
# agents.
course_companion_agent = _build_agent()

_AGENTS: dict[AIUseCase, Agent[LemmaDeps, str]] = {
    AIUseCase.TEXT_CHAT: text_chat_agent,
    AIUseCase.COURSE_PLAN_INTRO: course_plan_intro_agent,
    AIUseCase.VIDEO_QA: video_qa_agent,
    AIUseCase.VIDEO_SUMMARY: video_summary_agent,
    AIUseCase.VIDEO_LOCATE: video_locate_agent,
    AIUseCase.COURSE_COMPANION: course_companion_agent,
}

course_intake_agent = _build_structured_agent(Questionnaire)
# 搜索前置: broad query expansion + compose (select & organize the pool).
topic_search_agent = _build_structured_agent(SearchQueries)
course_compose_agent = _build_structured_agent(ComposedCourse)

# Free Course: one structured agent per pipeline step, each with its own output
# shape, so a step's schema can never leak into another step's prompt.
free_course_intake_agent = _build_structured_agent(LearningIntent)
free_course_map_agent = _build_structured_agent(LearningMap)
free_course_gap_agent = _build_structured_agent(LearningGap)
free_course_blueprint_agent = _build_structured_agent(LessonBlueprint)
free_course_lesson_agent = _build_structured_agent(Lesson)
free_course_feedback_agent = _build_structured_agent(AnswerFeedback)
# The teaching session is two output shapes on purpose: a turn additionally
# carries a verdict and a short correction, which the opening plan has no
# business producing.
free_course_session_agent = _build_structured_agent(TeachingSessionPlan)
free_course_session_turn_agent = _build_structured_agent(TeachingTurn)

# Personal profile (`/me`): read one page, draft the background. Structured like
# the course steps because the page needs a field it can drop into a text area,
# not prose it would have to parse.
user_profile_extract_agent = _build_structured_agent(BackgroundDraft)

# Space Goal: read one sentence, hear a goal or hear nothing. Structured for the
# same reason as the profile call — the caller needs fields, not prose.
space_goal_extract_agent = _build_structured_agent(GoalDraft)

# Seria P1/P2/P3: Rolling Horizon, real-time Detour & offline replan planners.
# Output is validated through the pure deterministic seria kernel (Zero-Trust).
seria_init_agent = _build_structured_agent(SeriaInitPlan)
seria_expand_agent = _build_structured_agent(SeriaExpandPlan)
seria_detour_agent = _build_structured_agent(SeriaDetourPlan)
seria_replan_agent = _build_structured_agent(SeriaReplanPlan)

_STRUCTURED_AGENTS: dict[AIUseCase, Agent[LemmaDeps, Any]] = {
    AIUseCase.COURSE_INTAKE: course_intake_agent,
    AIUseCase.TOPIC_SEARCH: topic_search_agent,
    AIUseCase.COURSE_COMPOSE: course_compose_agent,
    AIUseCase.FREE_COURSE_INTAKE: free_course_intake_agent,
    AIUseCase.FREE_COURSE_MAP: free_course_map_agent,
    AIUseCase.FREE_COURSE_GAP: free_course_gap_agent,
    AIUseCase.FREE_COURSE_BLUEPRINT: free_course_blueprint_agent,
    AIUseCase.FREE_COURSE_LESSON: free_course_lesson_agent,
    AIUseCase.FREE_COURSE_FEEDBACK: free_course_feedback_agent,
    AIUseCase.FREE_COURSE_SESSION: free_course_session_agent,
    AIUseCase.FREE_COURSE_SESSION_TURN: free_course_session_turn_agent,
    AIUseCase.USER_PROFILE_EXTRACT: user_profile_extract_agent,
    AIUseCase.SPACE_GOAL_EXTRACT: space_goal_extract_agent,
    AIUseCase.SERIA_INIT: seria_init_agent,
    AIUseCase.SERIA_EXPAND: seria_expand_agent,
    AIUseCase.SERIA_DETOUR: seria_detour_agent,
    AIUseCase.SERIA_REPLAN: seria_replan_agent,
}


def agent_for(use_case: AIUseCase) -> Agent[LemmaDeps, str]:
    agent = _AGENTS.get(use_case)
    if agent is None:
        raise UnsupportedCapabilityError(
            f"use case '{use_case}' is not implemented yet"
        )
    return agent


def structured_agent_for(use_case: AIUseCase) -> Agent[LemmaDeps, Any]:
    agent = _STRUCTURED_AGENTS.get(use_case)
    if agent is None:
        raise UnsupportedCapabilityError(
            f"use case '{use_case}' has no structured agent"
        )
    return agent
