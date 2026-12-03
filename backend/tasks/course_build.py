"""Celery tasks: run a course build's AI steps (course_builder.run), and the
closing turn alone for a run that ended without it (course_builder.close_run).

Enqueued through `launch` / `launch_close` after the caller's transaction
commits: a run by the hand-over and by what the user picked or wrote in the
conversation, a closing by the poll of the build. One run goes from the
current step until the build waits for the user, is done, or fails, and
ends with its closing turn (course_conversation_service.close_turn).

Celery 纪律 (as tasks/question_set_build.py): asyncio.run wraps the async
body; the AI runtime (shared HTTP client) is opened and closed per task, and
the module engine is disposed so the next task starts clean. Infra blips
(database / Redis / network) retry a bounded number of times, then the run
is recorded as failed (internal_error) — a build never hangs in running
beyond its lease, and the next poll claims its closing turn.
"""

import asyncio
import logging
import uuid

from ai import init_ai_runtime, shutdown_ai_runtime
from core.database import engine
from services import course_builder, course_conversation_service
from tasks.celery_app import celery_app

logger = logging.getLogger("lemma.tasks.course_build")

_INFRA_MAX_RETRIES = 3
_INFRA_RETRY_DELAY_S = 15


async def _run(course_id: uuid.UUID, run_id: uuid.UUID) -> str:
    init_ai_runtime()
    try:
        return await course_builder.run(course_id, run_id, close=course_conversation_service.close_turn)
    finally:
        await shutdown_ai_runtime()
        await engine.dispose()


async def _close(course_id: uuid.UUID, run_id: uuid.UUID, code: str | None) -> str:
    init_ai_runtime()
    try:
        return await course_builder.close_run(
            course_id, run_id, code=code, close=course_conversation_service.close_turn
        )
    finally:
        await shutdown_ai_runtime()
        await engine.dispose()


async def _give_up(course_id: uuid.UUID, run_id: uuid.UUID) -> None:
    try:
        await course_builder.give_up(course_id, run_id, code=course_builder.INTERNAL_ERROR)
    except Exception:  # noqa: BLE001 — last line of defence, log only
        logger.exception("failed to mark course build %s failed", course_id)
    finally:
        await engine.dispose()


@celery_app.task(name="course_builder.run", bind=True, max_retries=_INFRA_MAX_RETRIES)
def run_course_build(self, course_id: str, run_id: str) -> str:  # noqa: ANN001 — celery bind
    """Sync entrypoint. Safe to deliver twice: writes are fenced by run_id
    and by the step still being the current one."""
    try:
        return asyncio.run(_run(uuid.UUID(course_id), uuid.UUID(run_id)))
    except Exception as exc:  # noqa: BLE001 — infra error (DB/Redis/network)
        if self.request.retries >= _INFRA_MAX_RETRIES:
            logger.exception("course build %s retries exhausted", course_id)
            asyncio.run(_give_up(uuid.UUID(course_id), uuid.UUID(run_id)))
            raise
        raise self.retry(exc=exc, countdown=_INFRA_RETRY_DELAY_S)


@celery_app.task(name="course_builder.close", bind=True, max_retries=_INFRA_MAX_RETRIES)
def close_course_build(self, course_id: str, run_id: str, code: str | None) -> str:  # noqa: ANN001 — celery bind
    """Sync entrypoint. Safe to deliver twice: the closing is written once,
    fenced by run_id and the run's closed mark. When retries run out the run
    fails again and the next poll claims it again."""
    try:
        return asyncio.run(_close(uuid.UUID(course_id), uuid.UUID(run_id), code))
    except Exception as exc:  # noqa: BLE001 — infra error (DB/Redis/network)
        if self.request.retries >= _INFRA_MAX_RETRIES:
            logger.exception("closing of course build %s: retries exhausted", course_id)
            asyncio.run(_give_up(uuid.UUID(course_id), uuid.UUID(run_id)))
            raise
        raise self.retry(exc=exc, countdown=_INFRA_RETRY_DELAY_S)


def launch(course_id: uuid.UUID, run_id: uuid.UUID) -> None:
    """course_builder.Launch: enqueue one run."""
    run_course_build.delay(str(course_id), str(run_id))


def launch_close(course_id: uuid.UUID, run_id: uuid.UUID, code: str | None) -> None:
    """course_builder.LaunchClose: enqueue the closing of one run."""
    close_course_build.delay(str(course_id), str(run_id), code)
