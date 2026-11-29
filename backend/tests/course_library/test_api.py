"""HTTP-level guards of the course library reads that need no database."""

import uuid

import pytest
from fastapi.testclient import TestClient

from core.security import CurrentUser, get_current_user
from main import app

_USER = CurrentUser(id=uuid.UUID("11111111-1111-1111-1111-111111111111"), email=None)


@pytest.fixture
def client() -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: _USER
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("tail", ["syllabus", "knowledge-map"])
def test_requires_a_token(tail: str) -> None:
    response = TestClient(app).get(f"/api/v1/courses/{uuid.uuid4()}/{tail}")
    assert response.status_code == 401


@pytest.mark.parametrize("tail", ["syllabus", "knowledge-map"])
def test_course_id_must_be_a_uuid(client: TestClient, tail: str) -> None:
    assert client.get(f"/api/v1/courses/not-a-uuid/{tail}").status_code == 422


def test_delete_requires_a_token() -> None:
    assert TestClient(app).delete(f"/api/v1/courses/{uuid.uuid4()}").status_code == 401


def test_delete_course_id_must_be_a_uuid(client: TestClient) -> None:
    assert client.delete("/api/v1/courses/not-a-uuid").status_code == 422
