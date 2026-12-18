"""Shared team passcode authentication for hosted board deployments.

When BOARD_PASSCODE is unset or empty, auth is disabled so local development
and existing tests work with zero friction. When set, every /api/* endpoint
except health/auth routes requires a valid signed HttpOnly session cookie.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import threading
import time

from flask import jsonify, make_response, request

COOKIE_NAME = "board_session"
COOKIE_MAX_AGE = 60 * 60 * 24 * 30  # 30 days
PUBLIC_API_PATHS = {"/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/logout"}

RATE_LIMIT_MAX_ATTEMPTS = 10
RATE_LIMIT_WINDOW_SECONDS = 60


def session_token(passcode: str, secret: str = "") -> str:
    """Derive a deterministic session cookie token for `passcode`."""
    key = (secret or passcode).encode("utf-8")
    msg = f"board-session-v1:{passcode}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def _client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return request.remote_addr or "unknown"


def _is_secure_request() -> bool:
    return request.is_secure or request.headers.get("X-Forwarded-Proto", "").lower() == "https"


def register_auth(app, passcode=None, secret=None):
    """Attach passcode protection and /api/auth/* routes to `app`."""
    resolved_passcode = (
        passcode if passcode is not None else os.environ.get("BOARD_PASSCODE", "")
    ).strip()
    resolved_secret = (
        secret if secret is not None else os.environ.get("SESSION_SECRET", "")
    ).strip()
    expected_token = session_token(resolved_passcode, resolved_secret) if resolved_passcode else ""

    lock = threading.Lock()
    failures: dict[str, list[float]] = {}

    def is_authenticated() -> bool:
        if not resolved_passcode:
            return True
        cookie = request.cookies.get(COOKIE_NAME, "")
        return bool(cookie) and hmac.compare_digest(cookie, expected_token)

    def _prune_and_check_rate_limit(ip: str, now: float) -> int | None:
        cutoff = now - RATE_LIMIT_WINDOW_SECONDS
        with lock:
            recent = [ts for ts in failures.get(ip, []) if ts > cutoff]
            if recent:
                failures[ip] = recent
            else:
                failures.pop(ip, None)
            if len(recent) >= RATE_LIMIT_MAX_ATTEMPTS:
                retry_after = max(1, int(RATE_LIMIT_WINDOW_SECONDS - (now - recent[0])) + 1)
                return retry_after
        return None

    def _record_failure(ip: str, now: float):
        with lock:
            failures.setdefault(ip, []).append(now)

    def _clear_failures(ip: str):
        with lock:
            failures.pop(ip, None)

    @app.before_request
    def require_passcode():
        if not resolved_passcode:
            return None
        path = request.path
        if not path.startswith("/api/") or path in PUBLIC_API_PATHS:
            return None
        if not is_authenticated():
            return (
                jsonify(error="Enter the team passcode to access this board.", code="auth_required"),
                401,
            )
        return None

    @app.get("/api/auth/status")
    def auth_status():
        return jsonify(required=bool(resolved_passcode), authenticated=is_authenticated())

    @app.post("/api/auth/login")
    def auth_login():
        if not resolved_passcode:
            return jsonify(ok=True)
        ip = _client_ip()
        now = time.monotonic()
        retry_after = _prune_and_check_rate_limit(ip, now)
        if retry_after is not None:
            return (
                jsonify(
                    error=f"Too many incorrect passcode attempts. Try again in {retry_after}s.",
                    code="rate_limited",
                    retryAfter=retry_after,
                ),
                429,
            )

        body = request.get_json(silent=True) or {}
        candidate = body.get("passcode")
        if not isinstance(candidate, str) or not hmac.compare_digest(candidate, resolved_passcode):
            _record_failure(ip, now)
            return jsonify(error="Incorrect passcode.", code="invalid_passcode"), 401

        _clear_failures(ip)
        resp = make_response(jsonify(ok=True))
        resp.set_cookie(
            COOKIE_NAME,
            expected_token,
            httponly=True,
            samesite="Lax",
            secure=_is_secure_request(),
            max_age=COOKIE_MAX_AGE,
            path="/",
        )
        return resp

    @app.post("/api/auth/logout")
    def auth_logout():
        resp = make_response(jsonify(ok=True))
        resp.delete_cookie(
            COOKIE_NAME,
            path="/",
            httponly=True,
            samesite="Lax",
            secure=_is_secure_request(),
        )
        return resp

    return bool(resolved_passcode)
