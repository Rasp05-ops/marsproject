"""Sign in with Channel i (IIT Roorkee's Omniport OAuth2).

Flow:
1. The frontend sends the browser to `GET /api/auth/channeli/login`.
2. The backend redirects to Channel i's consent screen with a signed `state`, and keeps a
   matching nonce in a short-lived cookie on its own domain (CSRF protection).
3. Channel i sends the browser back to `GET /api/auth/channeli/callback?code=...&state=...`.
4. The backend swaps the code for an access token (client secret stays on the server),
   reads the student's data once, revokes the Channel i token, and redirects to the
   frontend with a signed CampusIQ session token in the URL fragment.
5. The frontend keeps that token and sends it as `Authorization: Bearer <token>`.

No student data is stored on the server. The session token is signed, not saved, and it
carries only that student's own profile, which only they can read (`GET /api/auth/me`).

Render cannot reach channeli.in (IITR blocks it), so in production the login round trip runs
in Vercel Functions in Mumbai (frontend/api/auth/channeli). They sign the same session token
with the shared SESSION_SECRET, and this backend only checks it. Set AUTH_LOGIN_URL to the
Vercel login URL for that. The routes below still work where the backend can reach Channel i.

Auth is on when CHANNELI_CLIENT_ID and CHANNELI_CLIENT_SECRET are set, or when AUTH_LOGIN_URL
and SESSION_SECRET are. Otherwise every route stays open, so local development and the tests
work without Channel i.
"""

from __future__ import annotations

import logging
import os
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

SESSION_ALGORITHM = "HS256"
SESSION_ISSUER = "campusiq"
STATE_COOKIE = "campusiq_oauth_state"
STATE_TTL_SECONDS = 600

# Paths that never need a session: health checks, the sign-in flow itself, and API docs.
PUBLIC_PATHS = {
    "/health",
    "/api/auth/config",
    "/api/auth/channeli/login",
    "/api/auth/channeli/callback",
    "/api/auth/google",
    "/docs",
    "/redoc",
    "/openapi.json",
}


class AuthSettings:
    """Read from the environment each time, so tests can change it with monkeypatch."""

    @property
    def client_id(self) -> str:
        return os.getenv("CHANNELI_CLIENT_ID", "").strip()

    @property
    def client_secret(self) -> str:
        return os.getenv("CHANNELI_CLIENT_SECRET", "").strip()

    @property
    def has_client(self) -> bool:
        """This server can run the Channel i code exchange itself."""
        return bool(self.client_id and self.client_secret)

    @property
    def login_url(self) -> str:
        """Where the frontend starts a login. Set AUTH_LOGIN_URL when another host runs the
        exchange (the Vercel functions in frontend/api, which can reach Channel i from India)."""
        return os.getenv("AUTH_LOGIN_URL", "").strip()

    @property
    def channeli_enabled(self) -> bool:
        external = bool(self.login_url and os.getenv("SESSION_SECRET", "").strip())
        return self.has_client or external

    @property
    def google_client_id(self) -> str:
        """OAuth client ID from Google Cloud. Setting it turns on Sign in with Google."""
        return os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip()

    @property
    def allowed_domains(self) -> list[str]:
        """Email domains allowed to sign in with Google. A domain also covers its subdomains,
        so iitr.ac.in lets in department addresses such as name@me.iitr.ac.in."""
        raw = os.getenv("AUTH_ALLOWED_DOMAINS", "iitr.ac.in")
        return [d.strip().lower().lstrip("@.") for d in raw.split(",") if d.strip()]

    @property
    def enabled(self) -> bool:
        return self.channeli_enabled or bool(self.google_client_id)

    @property
    def base_url(self) -> str:
        return os.getenv("CHANNELI_BASE_URL", "https://channeli.in").rstrip("/")

    @property
    def redirect_uri(self) -> str:
        # Must match a redirect URI registered on the Channel i developer dashboard exactly.
        return os.getenv("CHANNELI_REDIRECT_URI", "http://localhost:8000/api/auth/channeli/callback").strip()

    @property
    def frontend_url(self) -> str:
        """Where to send the student after login. Defaults to the first FRONTEND_ORIGIN."""
        explicit = os.getenv("FRONTEND_URL", "").strip()
        if explicit:
            return explicit.rstrip("/")
        first = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173").split(",")[0].strip()
        return first.rstrip("/") or "http://localhost:5173"

    @property
    def allowed_roles(self) -> set[str]:
        """Channel i roles that may sign in. Empty (AUTH_ALLOWED_ROLES=*) lets any role in."""
        raw = os.getenv("AUTH_ALLOWED_ROLES", "Student").strip()
        if raw == "*":
            return set()
        return {role.strip().lower() for role in raw.split(",") if role.strip()}

    @property
    def session_hours(self) -> float:
        try:
            return max(0.25, float(os.getenv("SESSION_TTL_HOURS", "12")))
        except ValueError:
            return 12.0

    @property
    def session_secret(self) -> str:
        secret = os.getenv("SESSION_SECRET", "").strip()
        if secret:
            return secret
        global _EPHEMERAL_SECRET
        if _EPHEMERAL_SECRET is None:
            _EPHEMERAL_SECRET = secrets.token_urlsafe(48)
            if self.enabled:
                logger.warning(
                    "SESSION_SECRET is not set: using a random secret, so every restart signs everyone out."
                )
        return _EPHEMERAL_SECRET

    @property
    def cookie_secure(self) -> bool:
        return self.redirect_uri.startswith("https://")


_EPHEMERAL_SECRET: str | None = None
settings = AuthSettings()


# ---------------------------------------------------------------------------
# Channel i profile
# ---------------------------------------------------------------------------

def _pick(data: Any, *paths: str) -> Any:
    """First non-empty value among dotted paths. Accepts camelCase or snake_case keys."""
    for path in paths:
        value = data
        for key in path.split("."):
            if not isinstance(value, dict):
                value = None
                break
            value = value.get(key)
        if value not in (None, "", [], {}):
            return value
    return None


def _role_names(person: dict[str, Any]) -> list[str]:
    roles = person.get("roles") or []
    names = []
    for role in roles:
        if isinstance(role, str):
            names.append(role)
        elif isinstance(role, dict):
            status = str(role.get("activeStatus") or role.get("active_status") or "").lower()
            # Omniport marks past roles (for example alumni) as inactive; ignore those.
            if status and status not in ("isactive", "active", "is_active"):
                continue
            name = role.get("role") or role.get("name")
            if name:
                names.append(str(name))
    return names


def profile_from_channeli(data: dict[str, Any]) -> dict[str, Any]:
    """Keep only the fields CampusIQ shows the student. Everything else is dropped."""
    person = data.get("person")
    if not isinstance(person, dict):
        person = {}
    profile = {
        "sub": str(data.get("userId") or data.get("user_id") or data.get("username") or ""),
        "provider": "channeli",
        "username": _pick(data, "username"),
        "name": _pick(person, "fullName", "full_name", "shortName", "short_name") or _pick(data, "username"),
        "short_name": _pick(person, "shortName", "short_name"),
        "picture": _pick(person, "displayPicture", "display_picture"),
        "roles": _role_names(person),
        "enrolment_number": _pick(data, "student.enrolmentNumber", "student.enrolment_number"),
        "branch": _pick(data, "student.branch.name"),
        "degree": _pick(data, "student.branch.degree.name"),
        "department": _pick(data, "student.branch.department.name"),
        "current_year": _pick(data, "student.currentYear", "student.current_year"),
        "current_semester": _pick(data, "student.currentSemester", "student.current_semester"),
        "webmail": _pick(
            data,
            "contactInformation.instituteWebmailAddress",
            "contact_information.institute_webmail_address",
        ),
        "bhawan": _pick(
            data,
            "residentialInformation.residence.name",
            "residential_information.residence.name",
        ),
    }
    picture = profile["picture"]
    if isinstance(picture, str) and picture.startswith("/"):
        profile["picture"] = f"{settings.base_url}{picture}"
    return {key: value for key, value in profile.items() if value not in (None, "", [])}


def check_allowed(profile: dict[str, Any]) -> None:
    if not profile.get("sub"):
        raise HTTPException(status_code=502, detail="Channel i did not return a user id.")
    allowed = settings.allowed_roles
    if allowed and not {role.lower() for role in profile.get("roles", [])} & allowed:
        raise HTTPException(status_code=403, detail="CampusIQ is open to current IIT Roorkee students only.")


# ---------------------------------------------------------------------------
# Session tokens
# ---------------------------------------------------------------------------

def issue_session(profile: dict[str, Any]) -> tuple[str, int]:
    now = int(time.time())
    expires = now + int(settings.session_hours * 3600)
    payload = {"profile": profile, "sub": profile["sub"], "iss": SESSION_ISSUER, "iat": now, "exp": expires}
    return jwt.encode(payload, settings.session_secret, algorithm=SESSION_ALGORITHM), expires


def relay_token(ttl_seconds: int = 60) -> str:
    """Short-lived token the backend sends to the Vercel OPAC relay (frontend/api/opac/search.js)."""
    now = int(time.time())
    payload = {"purpose": "opac-relay", "iat": now, "exp": now + ttl_seconds}
    return jwt.encode(payload, settings.session_secret, algorithm=SESSION_ALGORITHM)


def read_session(token: str) -> dict[str, Any]:
    try:
        payload = jwt.decode(
            token,
            settings.session_secret,
            algorithms=[SESSION_ALGORITHM],
            issuer=SESSION_ISSUER,
            options={"require": ["exp", "iat", "iss", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=401, detail="Your session has expired. Sign in again.") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Sign in with Channel i to use CampusIQ.") from exc
    if payload.get("purpose"):
        # A login `state` token is signed with the same key; never accept it as a session.
        raise HTTPException(status_code=401, detail="Sign in with Channel i to use CampusIQ.")
    return payload.get("profile") or {"sub": payload["sub"]}


_bearer = HTTPBearer(auto_error=False)


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict[str, Any]:
    if credentials is None:
        raise HTTPException(
            status_code=401,
            detail="Sign in with Channel i to use CampusIQ.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return read_session(credentials.credentials)


def require_session(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> None:
    """App-wide guard: when auth is on, every route needs a session except PUBLIC_PATHS."""
    if not settings.enabled or request.method == "OPTIONS" or request.url.path in PUBLIC_PATHS:
        return
    current_user(credentials)


# ---------------------------------------------------------------------------
# OAuth state (CSRF protection for the login round trip)
# ---------------------------------------------------------------------------

def _make_state(nonce: str) -> str:
    now = int(time.time())
    payload = {"nonce": nonce, "purpose": "channeli-state", "iat": now, "exp": now + STATE_TTL_SECONDS}
    return jwt.encode(payload, settings.session_secret, algorithm=SESSION_ALGORITHM)


def _check_state(state: str | None, cookie_nonce: str | None) -> None:
    if not state or not cookie_nonce:
        raise HTTPException(status_code=400, detail="Login expired or was started elsewhere. Try again.")
    try:
        payload = jwt.decode(state, settings.session_secret, algorithms=[SESSION_ALGORITHM])
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=400, detail="Login expired. Try again.") from exc
    if payload.get("purpose") != "channeli-state" or not secrets.compare_digest(str(payload.get("nonce")), cookie_nonce):
        raise HTTPException(status_code=400, detail="Login could not be verified. Try again.")


# ---------------------------------------------------------------------------
# Channel i API calls
# ---------------------------------------------------------------------------

CHANNELI_HEADERS = {"Accept": "application/json", "User-Agent": "CampusIQ/1.0 (+https://github.com/Rasp05-ops/marsproject)"}


def _channeli_request(method: str, path: str, step: str, **kwargs: Any) -> httpx.Response:
    """Call Channel i, turning network failures into a clear error instead of a crash."""
    headers = {**CHANNELI_HEADERS, **kwargs.pop("headers", {})}
    try:
        return httpx.request(method, f"{settings.base_url}{path}", headers=headers, timeout=20.0, **kwargs)
    except httpx.HTTPError as exc:
        logger.error("Channel i %s failed: could not reach %s (%s: %s)", step, settings.base_url, type(exc).__name__, exc)
        raise HTTPException(status_code=502, detail="The server could not reach Channel i. Try again in a minute.") from exc


def _json_or_none(resp: httpx.Response, step: str) -> Any:
    try:
        return resp.json()
    except ValueError:
        logger.error(
            "Channel i %s returned HTTP %s with non-JSON body (content-type %s): %.300s",
            step, resp.status_code, resp.headers.get("content-type"), resp.text,
        )
        return None

def exchange_code(code: str) -> str:
    resp = _channeli_request(
        "POST",
        "/open_auth/token/",
        "token exchange",
        data={
            "client_id": settings.client_id,
            "client_secret": settings.client_secret,
            "grant_type": "authorization_code",
            "redirect_uri": settings.redirect_uri,
            "code": code,
        },
    )
    body = _json_or_none(resp, "token exchange")
    token = body.get("access_token") if resp.status_code == 200 and isinstance(body, dict) else None
    if not token:
        # Channel i's OAuth errors (invalid_grant, invalid_client, ...) carry no secrets; log them.
        error = body.get("error") if isinstance(body, dict) else None
        logger.error("Channel i token exchange failed: HTTP %s, error=%s", resp.status_code, error)
        if error == "invalid_client":
            raise HTTPException(status_code=502, detail="Channel i rejected the app's client ID or secret. Check the Render settings.")
        raise HTTPException(status_code=502, detail="Channel i did not accept the login. Try again.")
    return token


def fetch_user_data(access_token: str) -> dict[str, Any]:
    resp = _channeli_request(
        "GET",
        "/open_auth/get_user_data/",
        "user data",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    body = _json_or_none(resp, "user data")
    if resp.status_code != 200 or not isinstance(body, dict):
        logger.error("Channel i user data request failed: HTTP %s", resp.status_code)
        raise HTTPException(status_code=502, detail="Could not read your Channel i profile. Try again.")
    return body


def revoke_token(access_token: str) -> None:
    """CampusIQ reads the profile once, so it gives the Channel i token back straight away."""
    try:
        _channeli_request(
            "POST",
            "/open_auth/revoke_token/",
            "token revocation",
            data={
                "client_id": settings.client_id,
                "client_secret": settings.client_secret,
                "token": access_token,
                "token_type_hint": "access_token",
            },
        )
    except HTTPException:
        logger.info("Channel i token revocation failed; the token expires on its own.")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _frontend_redirect(fragment: dict[str, str]) -> RedirectResponse:
    # The fragment (#...) is never sent to any server, so the token stays out of access logs.
    response = RedirectResponse(f"{settings.frontend_url}/#{urlencode(fragment)}", status_code=303)
    response.delete_cookie(STATE_COOKIE, path="/api/auth/channeli")
    return response


@router.get("/config")
def auth_config() -> dict[str, Any]:
    if not settings.enabled:
        return {"enabled": False, "provider": None, "login_url": None, "google_client_id": None}
    channeli = settings.channeli_enabled
    return {
        "enabled": True,
        "provider": "google" if settings.google_client_id else "channeli",
        "login_url": (settings.login_url or "/api/auth/channeli/login") if channeli else None,
        "google_client_id": settings.google_client_id or None,
        "allowed_domains": settings.allowed_domains if settings.google_client_id else [],
    }


# ---------------------------------------------------------------------------
# Sign in with Google (IITR addresses only)
# ---------------------------------------------------------------------------

GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}


class GoogleCredential(BaseModel):
    credential: str = Field(min_length=20, max_length=4096)


def verify_google_id_token(token: str, client_id: str) -> dict[str, Any]:
    """Check the ID token's signature, expiry and audience with Google's public keys.
    Raises ValueError if it is not valid."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    return id_token.verify_oauth2_token(token, google_requests.Request(), client_id)


def email_domain_allowed(email: str) -> bool:
    """The verified email itself must be at an allowed domain or one of its subdomains."""
    domain = email.rsplit("@", 1)[-1].lower() if "@" in email else ""
    return any(domain == allowed or domain.endswith("." + allowed) for allowed in settings.allowed_domains)


def profile_from_google(claims: dict[str, Any]) -> dict[str, Any]:
    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise HTTPException(status_code=401, detail="This sign-in did not come from Google.")
    email = str(claims.get("email") or "").lower()
    if not email or claims.get("email_verified") not in (True, "true"):
        raise HTTPException(status_code=403, detail="Your Google account needs a verified email address.")
    if not email_domain_allowed(email):
        domains = " or ".join(f"@{d}" for d in settings.allowed_domains)
        raise HTTPException(status_code=403, detail=f"Sign in with your IIT Roorkee email ({domains}).")
    profile = {
        "sub": f"google:{claims['sub']}",
        "provider": "google",
        "name": str(claims.get("name") or claims.get("given_name") or email.split("@")[0]),
        "short_name": claims.get("given_name"),
        "picture": claims.get("picture"),
        "webmail": email,
    }
    return {key: value for key, value in profile.items() if value not in (None, "")}


@router.post("/google")
def google_sign_in(payload: GoogleCredential) -> dict[str, Any]:
    """Swap a Google ID token from the browser for a CampusIQ session (IITR addresses only)."""
    client_id = settings.google_client_id
    if not client_id:
        raise HTTPException(status_code=404, detail="Google sign-in is not configured.")
    try:
        claims = verify_google_id_token(payload.credential, client_id)
    except ValueError as exc:
        logger.info("Rejected a Google ID token: %s", exc)
        raise HTTPException(status_code=401, detail="Google sign-in could not be verified. Try again.") from exc
    profile = profile_from_google(claims)
    token, expires = issue_session(profile)
    return {"session": token, "expires": expires, "user": profile}


@router.get("/channeli/login")
def channeli_login() -> RedirectResponse:
    if not settings.has_client:
        raise HTTPException(status_code=404, detail="Channel i login is not configured on this server.")
    nonce = secrets.token_urlsafe(24)
    query = urlencode({
        "client_id": settings.client_id,
        "response_type": "code",
        "redirect_uri": settings.redirect_uri,
        "state": _make_state(nonce),
    })
    response = RedirectResponse(f"{settings.base_url}/oauth/authorise/?{query}", status_code=302)
    response.set_cookie(
        STATE_COOKIE,
        nonce,
        max_age=STATE_TTL_SECONDS,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/api/auth/channeli",
    )
    return response


@router.get("/channeli/callback")
def channeli_callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None) -> RedirectResponse:
    if not settings.has_client:
        raise HTTPException(status_code=404, detail="Channel i login is not configured on this server.")
    if error or not code:
        return _frontend_redirect({"auth_error": "Channel i login was cancelled."})
    try:
        _check_state(state, request.cookies.get(STATE_COOKIE))
        access_token = exchange_code(code)
        try:
            profile = profile_from_channeli(fetch_user_data(access_token))
        finally:
            revoke_token(access_token)
        check_allowed(profile)
        token, expires = issue_session(profile)
    except HTTPException as exc:
        return _frontend_redirect({"auth_error": str(exc.detail)})
    except Exception:  # noqa: BLE001 - never leave the student on a bare 500 page
        logger.exception("Channel i login failed unexpectedly")
        return _frontend_redirect({"auth_error": "Sign-in failed on the server. Try again, and tell the CampusIQ team if it keeps happening."})
    return _frontend_redirect({"session": token, "expires": str(expires)})


@router.get("/me")
def me(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    """The signed-in student's own profile. Nobody can read another student's."""
    return user


@router.post("/logout")
def logout() -> dict[str, str]:
    # Sessions are stateless: the browser drops its token. Nothing is kept here to delete.
    return {"status": "signed_out"}

