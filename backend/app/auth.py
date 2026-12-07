"""Sign-in and request protection.

Every request passes through require_google_auth (registered in main.py). For
/api/v1 routes it signs the caller in with a Google ID token, a browser session
cookie, or, in local development, a loopback request; rejects bodies over 1 MB;
and applies rate limits. Public demo routes skip sign-in and are limited per IP.
"""
from __future__ import annotations

from collections import defaultdict, deque
import hashlib
import ipaddress
import json
import logging
import os
import re
import secrets
import threading
import time
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
from google.auth.exceptions import GoogleAuthError
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from sqlalchemy import delete, update
from sqlalchemy.exc import SQLAlchemyError

from . import config, database
from .models import BrowserSession


LOGGER = logging.getLogger(__name__)
GOOGLE_REQUEST = google_requests.Request()
RATE_LIMIT_LOCK = threading.Lock()
RATE_LIMIT_BUCKETS: dict[tuple[str, str], deque[float]] = defaultdict(deque)
SESSION_COOKIE = "w_tracker_session"
SESSION_LIFETIME_SECONDS = 7 * 24 * 60 * 60


def _session_value(identity: dict[str, str]) -> str:
    token = secrets.token_urlsafe(32)
    with database.SessionLocal() as db:
        db.execute(delete(BrowserSession).where(BrowserSession.expires <= int(time.time())))
        db.add(BrowserSession(token_hash=hashlib.sha256(token.encode()).hexdigest(),
            identity=json.dumps(identity), expires=int(time.time()) + SESSION_LIFETIME_SECONDS))
        db.commit()
    return token


def _session_identity(value: str) -> dict[str, str] | None:
    if not value or len(value) > 128:
        return None
    try:
        with database.SessionLocal() as db:
            item = db.get(BrowserSession, hashlib.sha256(value.encode()).hexdigest())
            if item is None or item.revoked or item.expires <= time.time():
                return None
            payload = json.loads(item.identity)
        allowed = {email.strip().lower() for email in os.getenv("ALLOWED_EMAILS", "").split(",") if email.strip()}
        if payload["email"] not in allowed:
            return None
        return {key: str(payload.get(key, "")) for key in ("email", "name", "given_name", "picture")}
    except (ValueError, KeyError, TypeError, OverflowError):
        return None


def _revoke_session(token: str) -> None:
    with database.SessionLocal() as db:
        db.execute(update(BrowserSession).where(BrowserSession.token_hash == hashlib.sha256(token.encode()).hexdigest()).values(revoked=True))
        db.commit()


def is_trusted_origin(origin: str) -> bool:
    """Whether a browser request's Origin header is this app's own origin."""
    trusted = {value for value in (os.getenv("PUBLIC_ORIGIN", "").rstrip("/"), *config.configured_origins) if value}
    if config.APP_ENV == "development":
        trusted.update({"http://localhost:5173", "http://testserver"})
    is_development_origin = bool(config.development_origin_regex and re.fullmatch(config.development_origin_regex, origin))
    return origin in trusted or is_development_origin


def is_local_development_request(request: Request) -> bool:
    if config.APP_ENV != "development":
        return False
    local_hosts = {"localhost", "127.0.0.1", "::1"}
    if request.url.hostname not in local_hosts or not request.client:
        return False
    try:
        peer = ipaddress.ip_address(request.client.host)
        if isinstance(peer, ipaddress.IPv6Address) and peer.ipv4_mapped:
            peer = peer.ipv4_mapped
        if not peer.is_loopback:
            return False
    except ValueError:
        return False
    # Reject cross-origin writes from public pages targeting a local server.
    origin = request.headers.get("origin")
    if origin:
        try:
            if urlsplit(origin).hostname not in local_hosts:
                return False
        except ValueError:
            return False
    return True


def authenticate_request(request: Request) -> dict[str, str]:
    """Authenticate local requests, established sessions, and Google sign-ins."""
    if is_local_development_request(request):
        return {"email": "local@workout.local", "name": "Local User", "given_name": "Local"}
    google_client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    allowed_emails = {email.strip().lower() for email in os.getenv("ALLOWED_EMAILS", "").split(",") if email.strip()}
    if not google_client_id or not allowed_emails:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Google sign-in is not configured on the server.")
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        identity = _session_identity(request.cookies.get(SESSION_COOKIE, ""))
        if identity:
            if request.method in {"POST", "PUT", "PATCH", "DELETE"} and not is_trusted_origin(request.headers.get("origin", "")):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid request origin.")
            return identity
    # Established sessions use the per-account limits in the middleware.
    client_ip = request.client.host if request.client else "unknown"
    retry_after = _rate_limit(client_ip, "authentication", 60)
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Authentication rate limit exceeded.",
            headers={"Retry-After": str(retry_after)},
        )
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in with Google to use Jern.")
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Google sign-in is missing.")
    try:
        token_info = id_token.verify_oauth2_token(token, GOOGLE_REQUEST, google_client_id)
    except (ValueError, GoogleAuthError) as error:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Google sign-in is invalid or has expired. Sign in again.") from error
    email = str(token_info.get("email", "")).strip().lower()
    if token_info.get("email_verified") is not True or email not in allowed_emails:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This Google account does not have access to Jern.")
    full_name = str(token_info.get("name", "")).strip()[:160]
    given_name = str(token_info.get("given_name", "")).strip()[:80]
    if not given_name and full_name:
        given_name = full_name.split()[0]
    return {"email": email, "name": full_name, "given_name": given_name, "picture": str(token_info.get("picture", ""))}


def _rate_limit(email: str, bucket: str, limit: int, window_seconds: int = 60) -> int | None:
    now = time.monotonic()
    key = (email, bucket)
    with RATE_LIMIT_LOCK:
        entries = RATE_LIMIT_BUCKETS[key]
        while entries and entries[0] <= now - window_seconds:
            entries.popleft()
        if len(entries) >= limit:
            return max(1, int(window_seconds - (now - entries[0])))
        entries.append(now)
    return None


async def require_google_auth(request: Request, call_next):
    if request.url.path == "/api/v1/demo" or request.url.path.startswith("/api/v1/demo/"):
        from .demo import demo_enabled
        if not demo_enabled():
            return JSONResponse(status_code=404, content={"detail": "Demo unavailable."}, headers={"Cache-Control": "no-store"})
        retry_after = _rate_limit(request.client.host if request.client else "unknown", "demo-read", 120)
        if retry_after is not None:
            return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded."}, headers={"Retry-After": str(retry_after), "Cache-Control": "no-store"})
        try:
            response = await call_next(request)
        except (SQLAlchemyError, ValueError, KeyError, TypeError, PermissionError):
            LOGGER.exception("Demo read failed")
            response = JSONResponse(status_code=503, content={"detail": "Demo unavailable."})
        response.headers["Cache-Control"] = "no-store"
        return response
    is_api = request.url.path.startswith("/api/v1/")
    is_public = request.url.path in {"/api/v1/health", "/api/v1/session/logout", "/api/v1/health/google/callback"} or request.method == "OPTIONS"
    content_length = request.headers.get("content-length")
    if is_api and content_length and content_length.isdigit() and int(content_length) > 1_048_576:
        return JSONResponse(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, content={"detail": "Request body is too large."})
    if is_api and not is_public and not getattr(request.app.state, "disable_auth", False):
        try:
            identity = authenticate_request(request)
            request.state.user_email = identity["email"]
            request.state.user_name = identity["name"]
            request.state.user_given_name = identity["given_name"]
            request.state.user_picture = identity.get("picture", "")
        except HTTPException as error:
            return JSONResponse(status_code=error.status_code, content={"detail": error.detail}, headers=error.headers)
    elif is_api and not is_public:
        request.state.user_email = getattr(request.app.state, "test_user_email", "test@example.com")
        request.state.user_name = getattr(request.app.state, "test_user_name", "Test User")
        request.state.user_given_name = getattr(request.app.state, "test_user_given_name", "Test")
    if is_api and not is_public:
        email = request.state.user_email
        if request.url.path.startswith("/api/v1/ai/") and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            bucket, limit = "ai-write", 10
        elif request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            bucket, limit = "write", 120
        else:
            bucket, limit = "read", 300
        retry_after = _rate_limit(email, bucket, limit)
        if retry_after is not None:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": "Rate limit exceeded."},
                headers={"Retry-After": str(retry_after)},
            )
    response = await call_next(request)
    if is_api and request.url.path == "/api/v1/session" and request.headers.get("Authorization", "").startswith("Bearer ") and not getattr(request.app.state, "disable_auth", False):
        response.set_cookie(
            SESSION_COOKIE,
            _session_value(identity),
            max_age=SESSION_LIFETIME_SECONDS,
            httponly=True,
            secure=config.APP_ENV == "production",
            samesite="lax",
            path="/api/v1",
        )
    return response
