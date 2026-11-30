"""Prompt loading and variable filling.

Prompt text lives only in ai/prompts/templates/ (rules 第八章: no hardcoded
prompts in business code). Templates use $placeholders; unknown placeholders
are left untouched so adding a variable never breaks existing templates.

Per use case: `<use_case>.system.txt` (always) and, for callers that build
the user prompt from data, `<use_case>.user.txt`. `check_failed.txt` is the
message handed back to a model whose output failed the caller's check.
Other named templates (notes added to a turn, the sentences tool handlers
hand back to the model) are filled through render_template.

A use case listed in _BASE_PROMPTS is built on top of another one: its
system prompt is the base use case's, then its own.
"""

import re
from functools import lru_cache
from pathlib import Path
from string import Template

from ai.errors import AIConfigError
from ai.types import AIUseCase

_TEMPLATES_DIR = Path(__file__).parent / "templates"
_TEMPLATE_NAME = re.compile(r"^[a-z0-9_]+$")

_BASE_PROMPTS = {AIUseCase.COURSE_CHAT: AIUseCase.TEXT_CHAT}


@lru_cache(maxsize=None)
def _load(filename: str) -> Template:
    path = _TEMPLATES_DIR / filename
    if not path.is_file():
        raise AIConfigError(f"prompt template not found: {path.name}")
    return Template(path.read_text(encoding="utf-8").strip())


def render_system_prompt(
    use_case: AIUseCase, variables: dict[str, str] | None = None
) -> str:
    own = _load(f"{use_case.value}.system.txt").safe_substitute(variables or {})
    base = _BASE_PROMPTS.get(use_case)
    if base is None:
        return own
    return f"{render_system_prompt(base, variables)}\n\n{own}"


def render_template(name: str, variables: dict[str, str] | None = None) -> str:
    """A named template (`<name>.txt`) filled from the caller's data."""
    if not _TEMPLATE_NAME.match(name):
        raise AIConfigError(f"invalid prompt template name: {name!r}")
    return _load(f"{name}.txt").safe_substitute(variables or {})


def render_user_prompt(use_case: AIUseCase, variables: dict[str, str]) -> str:
    """The user prompt for a use case, filled from the caller's data."""
    return _load(f"{use_case.value}.user.txt").safe_substitute(variables)


def render_check_failed(problems: list[str]) -> str:
    """What the model is told when its output failed the caller's check."""
    return _load("check_failed.txt").safe_substitute(
        problems="\n".join(f"- {problem}" for problem in problems)
    )
