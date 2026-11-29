"""Transaction scope and transaction-level locks for writes that span modules.

transaction(db) joins the enclosing scope or opens a new one:

- The outermost scope is the one entered while the depth counter kept in
  `db.info` is 0. Only it commits (or rolls back and re-raises). Inner scopes
  just pass exceptions outward.
- `db.in_transaction()` cannot tell the outermost scope: SQLAlchemy autobegins
  on the first statement, so after any read (e.g. the api layer loading a row
  before calling an action) it is already True and nobody would commit.
- Every scope flushes once when it exits normally (the outermost one before
  committing), so the enclosing code can read what the inner one wrote and a
  constraint violation surfaces in the scope that caused it. Code that writes
  and then reads within the same scope still flushes itself.
- A caller that catches a failed sub-step and carries on must run that
  sub-step inside `db.begin_nested()` (a savepoint); otherwise the outermost
  commit also commits the half-written sub-step.
- Never call a function that commits by itself inside a scope: it would commit
  the enclosing work early. No AI calls, external requests or sleeps inside a
  scope either — it holds a pooled connection and possibly locks.
- The database's lock-wait timeout (SQLSTATE 55P03) is turned into BusyError
  here, in every scope it passes through, so callers see one business error
  whichever lock (advisory or row) they were waiting for.

Session settings this relies on (core/database.py):

- autoflush=False: added or modified objects reach the database only on flush
  or commit, so later queries in the same transaction don't see them until
  then (hence the flush on scope exit).
- expire_on_commit=False: objects already loaded in the session are not
  refreshed. Data that must be re-read after taking a lock is read by column
  or with `populate_existing`, never from objects the session already holds.

Both pieces work under the Supabase session pooler: a transaction-level
advisory lock lives on the one connection the transaction already holds and
is released by COMMIT/ROLLBACK.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import BusyError

# Key in AsyncSession.info holding the current scope depth.
_DEPTH_KEY = "lemma_transaction_depth"

# How long a lock waiter may hold its pooled connection before giving up.
LOCK_TIMEOUT_S = 5.0

_LOCK_NOT_AVAILABLE = "55P03"

# lock_timeout is set for the rest of the transaction in the same round trip
# as the lock itself: the FROM subquery runs before the select list.
_LOCK_SQL = text(
    "SELECT pg_advisory_xact_lock(hashtextextended(:key, 0)) "
    "FROM (SELECT set_config('lock_timeout', :timeout, true)) AS settings"
)
_LOCK_WAIT_SQL = text("SELECT set_config('lock_timeout', :timeout, true)")
_TRY_LOCK_SQL = text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))")


def _timeout_ms(timeout_s: float) -> str:
    return f"{int(timeout_s * 1000)}ms"


def transaction_depth(db: AsyncSession) -> int:
    return int(db.info.get(_DEPTH_KEY, 0))


def is_lock_timeout(exc: BaseException) -> bool:
    if not isinstance(exc, DBAPIError):
        return False
    orig = exc.orig
    return _LOCK_NOT_AVAILABLE in (
        getattr(orig, "sqlstate", None),
        getattr(orig, "pgcode", None),
    )


@asynccontextmanager
async def transaction(db: AsyncSession) -> AsyncIterator[None]:
    """Join the enclosing transaction scope, or open (and later commit) one."""
    depth = transaction_depth(db)
    db.info[_DEPTH_KEY] = depth + 1
    try:
        try:
            yield
            await db.flush()
            if depth == 0:
                await db.commit()
        except BaseException:
            if depth == 0:
                await db.rollback()
            raise
    except DBAPIError as exc:
        if is_lock_timeout(exc):
            raise BusyError(str(exc.orig)) from exc
        raise
    finally:
        db.info[_DEPTH_KEY] = depth


async def lock_in_transaction(
    db: AsyncSession, key: str, *, timeout_s: float = LOCK_TIMEOUT_S
) -> None:
    """Take a transaction-level advisory lock on `key` (pg_advisory_xact_lock
    on a 64-bit hash of the key), waiting at most `timeout_s`.

    The wait limit is SET LOCAL lock_timeout: it stays in force for the rest
    of the transaction, so later row-lock waits are bounded the same way.
    Released automatically at COMMIT/ROLLBACK; re-taking it in the same
    transaction does not block. Raises RuntimeError when called outside a
    transaction scope (depth 0) — the lock would otherwise be held until some
    unknown later commit. A timeout surfaces as BusyError when it leaves the
    enclosing scope.
    """
    if transaction_depth(db) == 0:
        raise RuntimeError("lock_in_transaction must run inside transaction(db)")
    await db.execute(_LOCK_SQL, {"key": key, "timeout": _timeout_ms(timeout_s)})


async def try_lock_in_transaction(db: AsyncSession, key: str) -> bool:
    """Take the same lock as lock_in_transaction without waiting: True when
    taken (or already held by this transaction), False when someone else
    holds it. Same scope rule."""
    if transaction_depth(db) == 0:
        raise RuntimeError("try_lock_in_transaction must run inside transaction(db)")
    return bool((await db.execute(_TRY_LOCK_SQL, {"key": key})).scalar_one())


async def limit_lock_wait(db: AsyncSession, *, timeout_s: float = LOCK_TIMEOUT_S) -> None:
    """SET LOCAL lock_timeout for the rest of the current transaction, before
    a row lock (SELECT ... FOR UPDATE) that must not wait until the statement
    timeout. Same scope rule and BusyError as lock_in_transaction."""
    if transaction_depth(db) == 0:
        raise RuntimeError("limit_lock_wait must run inside transaction(db)")
    await db.execute(_LOCK_WAIT_SQL, {"timeout": _timeout_ms(timeout_s)})
