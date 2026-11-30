"""HTTP-level guards of the course builder endpoints that need no database."""

import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient

from core.security import CurrentUser, get_current_user
from main import app
from schemas.course_build import CourseScheduleOut
from services.course_builder import ScheduleChoice, ScheduleView
from services.course_scheduling import LessonDate

_USER = CurrentUser(id=uuid.UUID("11111111-1111-1111-1111-111111111111"), email=None)
_ID = uuid.uuid4()
_ENDPOINTS = [
    ("post", "/api/v1/courses"),
    ("get", "/api/v1/courses"),
    ("get", f"/api/v1/courses/{_ID}/build"),
    ("put", f"/api/v1/courses/{_ID}/build/questionnaire/rounds/1/answers"),
    ("post", f"/api/v1/courses/{_ID}/build/retry"),
    ("post", f"/api/v1/courses/{_ID}/build/confirm"),
    ("get", f"/api/v1/courses/{_ID}/schedule"),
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


@pytest.mark.parametrize("tail", ["build", "schedule"])
def test_course_id_must_be_a_uuid(client: TestClient, tail: str) -> None:
    assert client.get(f"/api/v1/courses/not-a-uuid/{tail}").status_code == 422


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("post", f"/api/v1/courses/{_ID}/build/schedule"),
        ("get", f"/api/v1/courses/{_ID}/schedule-preview"),
    ],
)
def test_removed_endpoints_are_gone(method: str, url: str) -> None:
    assert TestClient(app).request(method, url).status_code in (404, 405)


def test_schedule_view_on_the_wire() -> None:
    lesson = uuid.uuid4()
    view = ScheduleView(
        plan=ScheduleChoice(weekdays=[0, 2], period="date", end_date="2026-12-31"),
        period_start=date(2026, 12, 1),
        period_end=date(2026, 12, 31),
        lessons=[LessonDate(lesson_id=lesson, number=1, planned_date=date(2026, 12, 2), status="todo")],
    )
    wire = CourseScheduleOut.model_validate(view.model_dump()).model_dump(mode="json", by_alias=True)
    assert wire == {
        "plan": {"weekdays": [0, 2], "period": "date", "endDate": "2026-12-31"},
        "periodStart": "2026-12-01",
        "periodEnd": "2026-12-31",
        "lessons": [{"lessonId": str(lesson), "number": 1, "plannedDate": "2026-12-02", "status": "todo"}],
    }
    empty = ScheduleView(plan=None, period_start=None, period_end=None, lessons=[])
    assert CourseScheduleOut.model_validate(empty.model_dump()).model_dump(by_alias=True) == {
        "plan": None,
        "periodStart": None,
        "periodEnd": None,
        "lessons": [],
    }
