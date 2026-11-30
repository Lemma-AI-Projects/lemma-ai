"""A scripted model for the builder's AI calls: the real ai_client runs
(checks, redos, ledger accounting), only the model is the framework's
FunctionModel answering from a per-use-case queue. The ledger's database
write is swapped for a list."""

import json
from collections import defaultdict
from typing import Any

import pytest
from pydantic import BaseModel
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    TextPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

import ai.client as client_module
import ai.usage as usage_module
from ai import AIUseCase


class Script:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.answers: dict[AIUseCase, list[Any]] = defaultdict(list)
        self.seen: dict[AIUseCase, list[list[ModelMessage]]] = defaultdict(list)
        self.ledger: list[dict[str, Any]] = []

        async def persist(record: dict[str, Any], **ids: Any) -> None:
            self.ledger.append({**record, **ids})

        monkeypatch.setattr(usage_module, "_persist", persist)
        monkeypatch.setattr(client_module, "resolve", self._model_for)

    def answer(self, use_case: AIUseCase, *answers: Any) -> None:
        self.answers[use_case].extend(answers)

    def _model_for(self, use_case: AIUseCase) -> FunctionModel:
        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            self.seen[use_case].append(list(messages))
            answer = self.answers[use_case].pop(0)
            if isinstance(answer, BaseException):
                raise answer
            args = answer.model_dump() if isinstance(answer, BaseModel) else answer
            if info.output_tools:
                return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])
            return ModelResponse(parts=[TextPart(content=json.dumps(args, ensure_ascii=False))])

        return FunctionModel(respond)

    # ---------- what the model was sent ----------

    def requests(self, use_case: AIUseCase) -> int:
        return len(self.seen[use_case])

    def prompt(self, use_case: AIUseCase, attempt: int = 0) -> str:
        """The last user prompt of an attempt."""
        parts = [
            part.content
            for message in self.seen[use_case][attempt]
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, UserPromptPart)
        ]
        return str(parts[-1])

    def instructions(self, use_case: AIUseCase, attempt: int = 0) -> str:
        requests = [m for m in self.seen[use_case][attempt] if isinstance(m, ModelRequest)]
        return requests[-1].instructions or ""

    def retry_texts(self, use_case: AIUseCase, attempt: int) -> list[str]:
        return [
            part.model_response()
            for message in self.seen[use_case][attempt]
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, RetryPromptPart)
        ]

    def history(self, use_case: AIUseCase, attempt: int = 0) -> list[tuple[str, str]]:
        """(role, text) of the messages before the prompt."""
        out: list[tuple[str, str]] = []
        for message in self.seen[use_case][attempt][:-1]:
            if isinstance(message, ModelRequest):
                out.extend(("user", str(p.content)) for p in message.parts if isinstance(p, UserPromptPart))
            else:
                out.extend(("assistant", p.content) for p in message.parts if isinstance(p, TextPart))
        return out
