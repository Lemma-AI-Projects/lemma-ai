"""AI orchestration layer (终稿: 政策自研, 执行用框架).

Public surface: the AIClient facade, the boundary types, and the runtime
init/shutdown pair for the FastAPI lifespan. Everything else is internal.

Import discipline (终稿 2.2): `pydantic_ai` / `openai` / `google.genai` are
imported only inside this package; services/, schemas/ and models/ see the
boundary types below and nothing framework-shaped.
"""

from ai.client import AIClient, ai_client
from ai.config import validate_routes
from ai.errors import (
    AIConfigError,
    AIError,
    AIFallbackExhausted,
    AIProviderError,
    AIRateLimitError,
    AITimeoutError,
    UnsupportedCapabilityError,
)
from ai.media.inputs import from_provider_file, from_url
from ai.media.provider_files import delete_video, upload_video
from ai.methods import validate_methods
from ai.model_factory import init_http_client, shutdown_http_client
from ai.native.gemini_video import close_shared_client
from ai.skills import validate_skills
from ai.streaming import encode_chunk
from ai.tools import (
    LOAD_POINT_VIDEO,
    LOAD_SKILL,
    PROPOSE_HOME_PREFERENCE,
    PROPOSE_SERIA_ADJUSTMENT,
    PROPOSE_SERIA_DETOUR,
    READ_CURRENT_GRAPH,
    RECORD_EVIDENCE,
    READ_PAGE,
    REMEMBER,
    RENDER_DESMOS_3D_GRAPH,
    RENDER_DESMOS_GRAPH,
    SAVE_NOTE,
    ToolBinding,
    ToolCall,
    ToolProgress,
    ToolResult,
    ToolSpec,
    tool_spec,
)
from ai.types import (
    AIChunk,
    AIResponse,
    AIStructuredResponse,
    AIUseCase,
    ChatMessage,
    ModelRoute,
    TokenUsage,
    VideoInput,
    VideoInputKind,
)


def init_ai_runtime() -> None:
    """Validate the routing table, the skills and the method plugins, open the
    shared HTTP client (lifespan startup).

    `validate_methods()` is here for the same reason `validate_skills()` is: a
    plugin missing a declared element is a method that cannot be checked, and it
    must fail the boot rather than the first learner who triggers it.
    """
    validate_routes()
    validate_skills()
    validate_methods()
    init_http_client()


async def shutdown_ai_runtime() -> None:
    """Close the shared HTTP clients (lifespan shutdown)."""
    await shutdown_http_client()
    await close_shared_client()


__all__ = [
    "LOAD_POINT_VIDEO",
    "LOAD_SKILL",
    "PROPOSE_HOME_PREFERENCE",
    "PROPOSE_SERIA_ADJUSTMENT",
    "PROPOSE_SERIA_DETOUR",
    "READ_CURRENT_GRAPH",
    "RECORD_EVIDENCE",
    "READ_PAGE",
    "REMEMBER",
    "RENDER_DESMOS_3D_GRAPH",
    "RENDER_DESMOS_GRAPH",
    "SAVE_NOTE",
    "AIChunk",
    "AIClient",
    "AIConfigError",
    "AIError",
    "AIFallbackExhausted",
    "AIProviderError",
    "AIRateLimitError",
    "AIResponse",
    "AIStructuredResponse",
    "AITimeoutError",
    "AIUseCase",
    "ChatMessage",
    "ModelRoute",
    "ToolBinding",
    "ToolCall",
    "ToolProgress",
    "ToolResult",
    "ToolSpec",
    "TokenUsage",
    "UnsupportedCapabilityError",
    "VideoInput",
    "VideoInputKind",
    "ai_client",
    "delete_video",
    "encode_chunk",
    "from_provider_file",
    "from_url",
    "init_ai_runtime",
    "shutdown_ai_runtime",
    "tool_spec",
    "upload_video",
]
