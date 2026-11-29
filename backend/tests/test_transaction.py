"""core/transaction.py on a fake session (no database)."""

from typing import Any

import pytest
from sqlalchemy.exc import IntegrityError, OperationalError

from core.errors import BusyError
from core.transaction import (
    limit_lock_wait,
    lock_in_transaction,
    transaction,
    try_lock_in_transaction,
)


class FakeSession:
    def __init__(self, flush_error: Exception | None = None) -> None:
        self.info: dict[str, Any] = {}
        self.calls: list[str] = []
        self.flush_error = flush_error

    async def flush(self) -> None:
        self.calls.append("flush")
        if self.flush_error is not None:
            raise self.flush_error

    async def commit(self) -> None:
        self.calls.append("commit")

    async def rollback(self) -> None:
        self.calls.append("rollback")

    async def execute(self, statement: Any, params: Any = None) -> None:
        self.calls.append("execute")


class _Orig(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


def _db_error(cls: type, sqlstate: str) -> Exception:
    return cls("SELECT 1", {}, _Orig(sqlstate))


async def test_outermost_commits_once_inner_only_flushes() -> None:
    db = FakeSession()
    async with transaction(db):  # type: ignore[arg-type]
        async with transaction(db):  # type: ignore[arg-type]
            db.calls.append("work")
        db.calls.append("more")
    assert db.calls == ["work", "flush", "more", "flush", "commit"]
    assert db.info["lemma_transaction_depth"] == 0


async def test_error_rolls_back_once_at_outermost() -> None:
    db = FakeSession()
    with pytest.raises(ValueError):
        async with transaction(db):  # type: ignore[arg-type]
            async with transaction(db):  # type: ignore[arg-type]
                raise ValueError("boom")
    assert db.calls == ["rollback"]
    assert db.info["lemma_transaction_depth"] == 0


async def test_flush_failure_at_exit_rolls_back() -> None:
    error = _db_error(IntegrityError, "23505")
    db = FakeSession(flush_error=error)
    with pytest.raises(IntegrityError):
        async with transaction(db):  # type: ignore[arg-type]
            pass
    assert db.calls == ["flush", "rollback"]


async def test_lock_timeout_becomes_busy_error_other_db_errors_pass() -> None:
    db = FakeSession()
    with pytest.raises(BusyError) as caught:
        async with transaction(db):  # type: ignore[arg-type]
            async with transaction(db):  # type: ignore[arg-type]
                raise _db_error(OperationalError, "55P03")
    assert caught.value.code == "resource_busy" and caught.value.status_code == 409
    assert db.calls == ["rollback"]

    db = FakeSession()
    with pytest.raises(OperationalError):
        async with transaction(db):  # type: ignore[arg-type]
            raise _db_error(OperationalError, "57014")


async def test_locks_require_a_scope() -> None:
    db = FakeSession()
    with pytest.raises(RuntimeError):
        await lock_in_transaction(db, "schedule:x")  # type: ignore[arg-type]
    with pytest.raises(RuntimeError):
        await limit_lock_wait(db)  # type: ignore[arg-type]
    with pytest.raises(RuntimeError):
        await try_lock_in_transaction(db, "schedule:x")  # type: ignore[arg-type]
    async with transaction(db):  # type: ignore[arg-type]
        await lock_in_transaction(db, "schedule:x")  # type: ignore[arg-type]
        await limit_lock_wait(db)  # type: ignore[arg-type]
    assert db.calls == ["execute", "execute", "flush", "commit"]
