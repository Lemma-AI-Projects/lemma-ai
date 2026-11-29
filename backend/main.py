from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ai import init_ai_runtime, shutdown_ai_runtime
from api.v1.router import api_router
from core.aio import drain_protected_writes
from core.config import settings
from services.schedule_sources import register_schedule_sources
from services.user_service import check_default_timezone


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    # Every schedule "today" depends on the default timezone loading.
    check_default_timezone()
    register_schedule_sources()
    # Fail fast on a broken routing table and open the shared HTTP connection
    # pool that every AI provider call reuses for the process lifetime.
    init_ai_runtime()
    try:
        yield
    finally:
        # In-flight protected writes (chat persistence, ledger rows spawned by
        # disconnected requests) land before pools close.
        await drain_protected_writes()
        await shutdown_ai_runtime()


app = FastAPI(title="Lemma AI Backend", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # Response headers the browser lets frontend JS read (CORS hides the rest).
    expose_headers=["X-Conversation-Id"],
)

app.include_router(api_router, prefix=settings.api_v1_prefix)
