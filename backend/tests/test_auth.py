"""Channel i sign-in: the guard, the callback, and that a student sees only their own profile."""

from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.main import app

CHANNELI_USER = {
    "userId": 4242,
    "username": "21115001",
    "person": {
        "shortName": "Asha",
        "fullName": "Asha Verma",
        "displayPicture": "/media/pic.jpg",
        "roles": [{"role": "Student", "activeStatus": "IsActive"}, {"role": "Alumni", "activeStatus": "WillBeActive"}],
    },
    "student": {
        "enrolmentNumber": "21115001",
        "currentYear": 3,
        "currentSemester": 5,
        "branch": {"name": "Mechanical Engineering", "degree": {"name": "B.Tech."}, "department": {"name": "MIED"}},
    },
    "contactInformation": {"instituteWebmailAddress": "asha_v@me.iitr.ac.in", "primaryPhoneNumber": "999"},
    "residentialInformation": {"residence": {"name": "Rajendra Bhawan"}, "roomNumber": "B-101"},
    "biologicalInformation": {"dateOfBirth": "2004-01-01"},
}


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("CHANNELI_CLIENT_ID", "client-id")
    monkeypatch.setenv("CHANNELI_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    monkeypatch.setenv("CHANNELI_REDIRECT_URI", "http://testserver/api/auth/channeli/callback")
    monkeypatch.setenv("FRONTEND_URL", "https://campusiq.example")
    monkeypatch.delenv("AUTH_ALLOWED_ROLES", raising=False)
    monkeypatch.delenv("AUTH_LOGIN_URL", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)


@pytest.fixture
def channeli(monkeypatch):
    calls = {"revoked": False, "user": CHANNELI_USER}
    monkeypatch.setattr(auth, "exchange_code", lambda code: "access-token" if code == "good" else (_ for _ in ()).throw(
        auth.HTTPException(status_code=502, detail="Channel i did not accept the login. Try again.")))
    monkeypatch.setattr(auth, "fetch_user_data", lambda token: calls["user"])
    monkeypatch.setattr(auth, "revoke_token", lambda token: calls.__setitem__("revoked", True))
    return calls


def _login(client: TestClient, code: str = "good") -> dict[str, list[str]]:
    start = client.get("/api/auth/channeli/login", follow_redirects=False)
    assert start.status_code == 302
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    done = client.get(f"/api/auth/channeli/callback?code={code}&state={state}", follow_redirects=False)
    assert done.status_code == 303
    location = done.headers["location"]
    assert location.startswith("https://campusiq.example/#")
    return parse_qs(urlparse(location).fragment)


def test_routes_are_open_when_sign_in_is_not_configured(monkeypatch):
    monkeypatch.delenv("CHANNELI_CLIENT_ID", raising=False)
    monkeypatch.delenv("CHANNELI_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("AUTH_LOGIN_URL", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    client = TestClient(app)
    assert client.get("/api/auth/config").json()["enabled"] is False
    assert client.get("/api/events").status_code == 200


def test_data_routes_need_a_session_when_enabled(enabled):
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert client.get("/api/auth/config").json()["enabled"] is True
    assert client.get("/api/events").status_code == 401
    assert client.get("/api/events", headers={"Authorization": "Bearer forged"}).status_code == 401


def test_login_redirects_to_channeli_with_state(enabled):
    client = TestClient(app)
    response = client.get("/api/auth/channeli/login", follow_redirects=False)
    target = urlparse(response.headers["location"])
    params = parse_qs(target.query)
    assert f"{target.scheme}://{target.netloc}{target.path}" == "https://channeli.in/oauth/authorise/"
    assert params["client_id"] == ["client-id"]
    assert params["response_type"] == ["code"]
    assert params["redirect_uri"] == ["http://testserver/api/auth/channeli/callback"]
    assert auth.STATE_COOKIE in response.cookies
    assert "client-secret" not in response.headers["location"]


def test_callback_signs_in_and_keeps_only_the_shown_fields(enabled, channeli):
    client = TestClient(app)
    fragment = _login(client)
    token = fragment["session"][0]
    assert channeli["revoked"] is True

    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/events", headers=headers).status_code == 200
    me = client.get("/api/auth/me", headers=headers).json()
    assert me["name"] == "Asha Verma"
    assert me["branch"] == "Mechanical Engineering"
    assert me["bhawan"] == "Rajendra Bhawan"
    assert me["current_year"] == 3
    assert me["picture"] == "https://channeli.in/media/pic.jpg"
    assert me["roles"] == ["Student"]
    # Fields CampusIQ never shows are dropped, even if Channel i sends them.
    flat = repr(me)
    for secret in ("999", "B-101", "2004-01-01"):
        assert secret not in flat


def test_callback_rejects_a_forged_state(enabled, channeli):
    client = TestClient(app)
    client.get("/api/auth/channeli/login", follow_redirects=False)
    response = client.get("/api/auth/channeli/callback?code=good&state=forged", follow_redirects=False)
    assert "auth_error" in parse_qs(urlparse(response.headers["location"]).fragment)


def test_callback_without_the_state_cookie_is_rejected(enabled, channeli):
    start = TestClient(app).get("/api/auth/channeli/login", follow_redirects=False)
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    response = TestClient(app).get(f"/api/auth/channeli/callback?code=good&state={state}", follow_redirects=False)
    fragment = parse_qs(urlparse(response.headers["location"]).fragment)
    assert "session" not in fragment and "auth_error" in fragment


def test_non_students_are_turned_away(enabled, channeli):
    channeli["user"] = {"userId": 7, "person": {"fullName": "Prof X", "roles": [{"role": "FacultyMember", "activeStatus": "IsActive"}]}}
    fragment = _login(TestClient(app))
    assert "session" not in fragment
    assert "students only" in fragment["auth_error"][0]


def test_any_role_allowed_with_star(enabled, channeli, monkeypatch):
    monkeypatch.setenv("AUTH_ALLOWED_ROLES", "*")
    channeli["user"] = {"userId": 7, "person": {"fullName": "Prof X", "roles": [{"role": "FacultyMember", "activeStatus": "IsActive"}]}}
    assert "session" in _login(TestClient(app))


def test_failed_token_exchange_reports_an_error(enabled, channeli):
    fragment = _login(TestClient(app), code="bad")
    assert "session" not in fragment
    assert "auth_error" in fragment


def test_state_token_is_not_accepted_as_a_session(enabled):
    state = auth._make_state("nonce")
    response = TestClient(app).get("/api/events", headers={"Authorization": f"Bearer {state}"})
    assert response.status_code == 401


def test_expired_session_is_rejected(enabled):
    past = 1_000_000
    payload = {"profile": {"sub": "1"}, "sub": "1", "iss": auth.SESSION_ISSUER, "iat": past, "exp": past + 60}
    token = auth.jwt.encode(payload, "test-secret", algorithm=auth.SESSION_ALGORITHM)
    response = TestClient(app).get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_unreachable_channeli_sends_the_student_back_with_a_message(enabled, monkeypatch):
    def boom(*args, **kwargs):
        raise auth.httpx.ConnectError("connection refused")
    monkeypatch.setattr(auth.httpx, "request", boom)
    fragment = _login(TestClient(app))
    assert "session" not in fragment
    assert "could not reach Channel i" in fragment["auth_error"][0]


def test_non_json_token_response_is_an_error_not_a_crash(enabled, monkeypatch):
    monkeypatch.setattr(auth.httpx, "request", lambda *a, **k: auth.httpx.Response(200, text="<html>blocked</html>"))
    fragment = _login(TestClient(app))
    assert "session" not in fragment and "auth_error" in fragment


def test_bad_client_secret_is_reported(enabled, monkeypatch):
    monkeypatch.setattr(auth.httpx, "request", lambda *a, **k: auth.httpx.Response(401, json={"error": "invalid_client"}))
    fragment = _login(TestClient(app))
    assert "client ID or secret" in fragment["auth_error"][0]


def test_unexpected_profile_shape_does_not_crash(enabled, channeli):
    channeli["user"] = {"userId": 5, "person": "unexpected"}
    fragment = _login(TestClient(app))
    assert "session" not in fragment and "auth_error" in fragment


def test_login_on_another_host_needs_only_the_shared_secret(monkeypatch):
    """Production: Vercel runs the Channel i exchange; Render only checks the session token."""
    monkeypatch.delenv("CHANNELI_CLIENT_ID", raising=False)
    monkeypatch.delenv("CHANNELI_CLIENT_SECRET", raising=False)
    monkeypatch.setenv("AUTH_LOGIN_URL", "https://campusiq.example/api/auth/channeli/login")
    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    client = TestClient(app)
    config = client.get("/api/auth/config").json()
    assert (config["enabled"], config["provider"], config["login_url"]) == (
        True, "channeli", "https://campusiq.example/api/auth/channeli/login"
    )
    assert config["google_client_id"] is None
    assert client.get("/api/events").status_code == 401
    assert client.get("/api/auth/channeli/login", follow_redirects=False).status_code == 404
    token, _ = auth.issue_session({"sub": "1", "name": "A"})
    assert client.get("/api/events", headers={"Authorization": f"Bearer {token}"}).status_code == 200
