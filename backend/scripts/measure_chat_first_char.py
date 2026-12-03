"""量一下普通聊天的首字时间: from sending a message to the first character.

The same sentences through the real facade with the ordinary chat's tools
bound, as the first turn of a new conversation (which reads nothing from the
database before the stream starts). Nothing is written except the usage
ledger rows, attributed to --user-id.

Run (from backend/):
    uv run python scripts/measure_chat_first_char.py --user-id <profile uuid> [--runs 2] [--label gemini]
"""

import argparse
import asyncio
import json
import statistics
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai import AIUseCase, ChatMessage, ai_client, init_ai_runtime, shutdown_ai_runtime
from ai.config import get_routes
from core.aio import drain_protected_writes
from core.database import engine
from services.conversation_tool_service import build_global_tools

SENTENCES = (
    "你好",
    "用一句话介绍勾股定理。",
    "为什么天空是蓝色的？",
    "帮我解方程 x^2-5x+6=0，写出步骤。",
    "什么是导数？用高中生能听懂的话讲。",
)


async def one(user_id: uuid.UUID, sentence: str) -> dict[str, object]:
    started = time.monotonic()

    def ms() -> int:
        return int((time.monotonic() - started) * 1000)

    first_visible = first_text = None
    chars = 0
    error = None
    async for chunk in ai_client.stream_chat(
        AIUseCase.TEXT_CHAT,
        [ChatMessage(role="user", content=sentence)],
        user_id=str(user_id),
        tools=build_global_tools(user_id=user_id, conversation_id=None),
    ):
        if chunk.kind in ("delta", "reasoning", "tool") and first_visible is None:
            first_visible = ms()
        if chunk.kind == "delta" and chunk.text:
            if first_text is None:
                first_text = ms()
            chars += len(chunk.text)
        elif chunk.kind == "error":
            error = f"{chunk.error_code}: {chunk.error_message}"
    return {
        "sentence": sentence,
        "first_text_ms": first_text,
        "first_visible_ms": first_visible,
        "total_ms": ms(),
        "chars": chars,
        "error": error,
    }


def spread(values: list[int]) -> dict[str, int | None]:
    return {
        "n": len(values),
        "median": int(statistics.median(values)) if values else None,
        "min": min(values) if values else None,
        "max": max(values) if values else None,
    }


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user-id", required=True, type=uuid.UUID)
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument("--label", default="")
    args = parser.parse_args()
    init_ai_runtime()
    routes = get_routes()[AIUseCase.TEXT_CHAT]
    print("text_chat routes: " + ", ".join(f"{r.platform}:{r.model} ({r.timeout_s}s)" for r in routes), flush=True)
    rows = []
    try:
        for run in range(1, args.runs + 1):
            for sentence in SENTENCES:
                row = await one(args.user_id, sentence)
                rows.append(row)
                print(f"  #{run} {json.dumps(row, ensure_ascii=False)}", flush=True)
    finally:
        await drain_protected_writes()
        await shutdown_ai_runtime()
        await engine.dispose()
    result = {
        "label": args.label,
        "routes": [f"{r.platform}:{r.model}" for r in routes],
        "first_text_ms": spread([r["first_text_ms"] for r in rows if r["first_text_ms"] is not None]),
        "first_visible_ms": spread([r["first_visible_ms"] for r in rows if r["first_visible_ms"] is not None]),
        "total_ms": spread([r["total_ms"] for r in rows]),
        "errors": [r["error"] for r in rows if r["error"]],
    }
    print("\n== summary\n" + json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
