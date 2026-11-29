"""HTTP-level guards of the schedule reads that need no database, and the
pure "today" computation."""

import uuid
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient

from core.security import CurrentUser, get_current_user
from main import app
from services import user_service
from services.product_params import UserParams

_USER = CurrentUser(id=uuid.UUID("11111111-1111-1111-1111-111111111111"), email=None)


@pytest.fixture
def client() -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: _USER
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("path", ["/api/v1/schedule/today", "/api/v1/schedule/tasks?start=2026-12-01&end=2026-12-07"])
def test_requires_a_token(path: str) -> None:
    assert TestClient(app).get(path).status_code == 401


@pytest.mark.parametrize("kind", ["tasks", "load"])
@pytest.mark.parametrize(
    "query",
    [
        "",
        "?start=2026-12-01",
        "?start=2026-12-07&end=2026-12-01",
        "?start=2026-01-01&end=2027-01-03",
        "?start=not-a-date&end=2026-12-01",
    ],
)
def test_date_range_is_validated(client: TestClient, kind: str, query: str) -> None:
    assert client.get(f"/api/v1/schedule/{kind}{query}").status_code == 422


def test_today_changes_at_local_midnight() -> None:
    before = datetime(2026, 11, 30, 15, 59, tzinfo=UTC)  # 23:59 in Shanghai
    after = datetime(2026, 11, 30, 16, 0, tzinfo=UTC)  # 00:00 in Shanghai
    assert user_service.today_in("Asia/Shanghai", now=before) == date(2026, 11, 30)
    assert user_service.today_in("Asia/Shanghai", now=after) == date(2026, 12, 1)
    assert user_service.today_in("America/Los_Angeles", now=after) == date(2026, 11, 30)


@pytest.mark.parametrize("name", [None, "", "Nowhere/Zone", "../../etc/passwd"])
def test_missing_or_bad_timezone_falls_back_to_default(name: str | None) -> None:
    after = datetime(2026, 11, 30, 16, 0, tzinfo=UTC)
    assert user_service.today_in(name, now=after) == date(2026, 12, 1)


def test_startup_refuses_an_unloadable_default(monkeypatch: pytest.MonkeyPatch) -> None:
    user_service.check_default_timezone()
    monkeypatch.setattr(user_service, "USER", UserParams(default_timezone="Nowhere/Zone"))
    with pytest.raises(RuntimeError):
        user_service.check_default_timezone()
