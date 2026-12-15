"""CampusIQ is shared by many students: no endpoint or tool may return one student's record."""
from __future__ import annotations

import pytest

pytest.importorskip("fastmcp")

from fastapi.testclient import TestClient  # noqa: E402

from app import data  # noqa: E402
from app.core.answers import answer_from_results  # noqa: E402
from app.main import app  # noqa: E402
from app.mcp_servers.academics import academics_server  # noqa: E402

PERSONAL_KEYS = {"cgpa", "courses", "average_attendance", "grade", "attendance", "books_borrowed", "name", "program"}


def _keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


def test_no_student_record_in_static_data():
    assert not hasattr(data, "MOCK_COURSES")
    assert not hasattr(data, "MOCK_STUDENT_PROFILE")
    assert not PERSONAL_KEYS & set(data.PROFILE)


def test_dashboard_and_academics_hold_no_personal_fields():
    client = TestClient(app)
    for path in ("/api/dashboard", "/api/academics"):
        body = client.get(path).json()
        leaked = PERSONAL_KEYS & set(_keys(body)) - {"name"}  # events and holidays have names
        assert not leaked, f"{path} returned {leaked}"
    assert client.get("/api/academics").json()["personal_record"]["status"] == "not_connected"
    assert client.get("/api/academics/courses").status_code == 404
    assert client.get("/api/academics/low-attendance").status_code == 404


def test_record_tools_return_status_not_data():
    for record in (academics_server.student_record(), academics_server.low_attendance(80)):
        assert record["status"] == "not_connected"
        assert not {"cgpa", "courses", "average_attendance"} & set(record)


def test_fallback_answer_does_not_invent_a_record():
    answer = answer_from_results("what is my cgpa", {"academics.summary": academics_server.student_record()})
    assert "not shown in CampusIQ" in answer
    assert not any(char.isdigit() for char in answer)
