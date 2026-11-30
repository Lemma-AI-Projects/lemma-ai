"""HTTP-level guards of the course builder endpoints that need no database."""

import uuid

import pytest
from fastapi.testclient import TestClient

from core.security import CurrentUser, get_current_user
from main import app

_USER = CurrentUser(id=uuid.UUID("11111111-1111-1111-1111-111111111111"), email=None)
_ID = uuid.uuid4()
_ENDPOINTS = [
    ("post", "/api/v1/courses"),
    ("get", "/api/v1/courses"),
    ("get", f"/api/v1/courses/{_ID}/build"),
    ("put", f"/api/v1/courses/{_ID}/build/questionnaire/rounds/1/answers"),
    ("post", f"/api/v1/courses/{_ID}/build/retry"),
    ("post", f"/api/v1/courses/{_ID}/build/confirm"),
    ("post", f"/api/v1/courses/{_ID}/build/schedule"),
    ("get", f"/api/v1/courses/{_ID}/schedule-preview"),
]


@pytest.fixture
def client() -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: _USER
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(("method", "url"), _ENDPOINTS)
def test_requires_a_token(method: str, url: str) -> None:
    assert TestClient(app).request(method, url).status_code == 401


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"text": ""},
        {"text": "x" * 2001},
        {"text": "想学", "volume": "huge"},
        {"text": "想学", "schedule": {"weekdays": [0, 0], "period": "2w", "endDate": ""}},
        {"text": "想学", "schedule": {"weekdays": [7], "period": "2w", "endDate": ""}},
        {"text": "想学", "schedule": {"weekdays": [0], "period": "3w", "endDate": ""}},
        {"text": "想学", "schedule": {"weekdays": [0], "period": "date", "endDate": "12/31"}},
        {"text": "想学", "requestId": "r" * 101},
    ],
)
def test_start_course_shape(client: TestClient, body: dict[str, object]) -> None:
    assert client.post("/api/v1/courses", json=body).status_code == 422


@pytest.mark.parametrize(
    ("round_number", "body"),
    [
        (3, {"answers": [], "submit": False}),
        (0, {"answers": [], "submit": False}),
        (1, {"answers": [{"questionId": "r1-1", "answer": "x" * 501}]}),
        (1, {"answers": [{"questionId": "r1-1"}]}),
        (1, {"answers": [{"questionId": "r1-1", "answer": "a"}] * 21}),
    ],
)
def test_answers_shape(client: TestClient, round_number: int, body: dict[str, object]) -> None:
    url = f"/api/v1/courses/{_ID}/build/questionnaire/rounds/{round_number}/answers"
    assert client.put(url, json=body).status_code == 422


@pytest.mark.parametrize("tail", ["build", "schedule-preview"])
def test_course_id_must_be_a_uuid(client: TestClient, tail: str) -> None:
    assert client.get(f"/api/v1/courses/not-a-uuid/{tail}").status_code == 422
