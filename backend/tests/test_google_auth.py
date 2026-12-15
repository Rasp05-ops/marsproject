"""Sign in with Google: only verified IIT Roorkee addresses get a session."""

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.main import app

CLAIMS = {
    "iss": "https://accounts.google.com",
    "sub": "1234567890",
    "email": "asha_v@me.iitr.ac.in",
    "email_verified": True,
    "name": "Asha Verma",
    "given_name": "Asha",
    "picture": "https://lh3.googleusercontent.com/a/pic",
    "hd": "iitr.ac.in",
}


@pytest.fixture
def google(monkeypatch):
    for name in ("CHANNELI_CLIENT_ID", "CHANNELI_CLIENT_SECRET", "AUTH_LOGIN_URL", "AUTH_ALLOWED_DOMAINS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "client.apps.googleusercontent.com")
    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    state = {"claims": dict(CLAIMS), "audience": None}

    def fake_verify(token, client_id):
        state["audience"] = client_id
        if token.startswith("bad"):
            raise ValueError("Token used too late")
        return state["claims"]

    monkeypatch.setattr(auth, "verify_google_id_token", fake_verify)
    return state


def _sign_in(client, credential="x" * 40):
    return client.post("/api/auth/google", json={"credential": credential})


def test_config_tells_the_frontend_to_show_google(google):
    config = TestClient(app).get("/api/auth/config").json()
    assert config["enabled"] is True
    assert config["provider"] == "google"
    assert config["google_client_id"] == "client.apps.googleusercontent.com"
    assert config["login_url"] is None
    assert config["allowed_domains"] == ["iitr.ac.in"]


def test_iitr_department_address_signs_in(google):
    client = TestClient(app)
    assert client.get("/api/events").status_code == 401
    response = _sign_in(client)
    assert response.status_code == 200
    body = response.json()
    assert google["audience"] == "client.apps.googleusercontent.com"
    assert body["user"]["name"] == "Asha Verma"
    assert body["user"]["webmail"] == "asha_v@me.iitr.ac.in"
    headers = {"Authorization": f"Bearer {body['session']}"}
    assert client.get("/api/events", headers=headers).status_code == 200
    me = client.get("/api/auth/me", headers=headers).json()
    assert me["provider"] == "google" and me["sub"] == "google:1234567890"


def test_plain_iitr_domain_signs_in(google):
    google["claims"].update(email="someone@iitr.ac.in", hd=None)
    assert _sign_in(TestClient(app)).status_code == 200


@pytest.mark.parametrize("email", ["asha@gmail.com", "x@iitr.ac.in.evil.com", "x@notiitr.ac.in", "x@fakeiitr.ac.in"])
def test_other_addresses_are_refused(google, email):
    google["claims"].update(email=email)  # even with an IITR `hd` claim, the email decides
    response = _sign_in(TestClient(app))
    assert response.status_code == 403
    assert "IIT Roorkee" in response.json()["detail"]


def test_unverified_email_is_refused(google):
    google["claims"]["email_verified"] = False
    assert _sign_in(TestClient(app)).status_code == 403


def test_invalid_google_token_is_refused(google):
    assert _sign_in(TestClient(app), credential="bad" + "x" * 40).status_code == 401


def test_wrong_issuer_is_refused(google):
    google["claims"]["iss"] = "https://evil.example"
    assert _sign_in(TestClient(app)).status_code == 401


def test_google_sign_in_is_off_without_a_client_id(google, monkeypatch):
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID")
    assert _sign_in(TestClient(app)).status_code == 404


def test_real_verifier_rejects_garbage(monkeypatch):
    """The real google-auth verifier is wired in and refuses a token that is not a JWT."""
    with pytest.raises(ValueError):
        auth.verify_google_id_token("not-a-jwt", "client.apps.googleusercontent.com")
