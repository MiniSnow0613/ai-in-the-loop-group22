"""Shared-password login for the board.

The password is set with `python backend/set_password.py`, which saves only a
hash (plus a random key that signs the login cookie) in AUTH_PATH. The file is
git-ignored and read on every request, so a new password applies without a
restart and logs everyone out.

Login is enforced when a password is set, or always when the server is started
for the public network (BOARD_REQUIRE_LOGIN=1). In that mode nobody gets in
until a password exists.
"""
import json
import os
import secrets
import threading
import time
from pathlib import Path

from flask import jsonify, redirect, render_template_string, request
from itsdangerous import BadSignature, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

AUTH_PATH = Path(__file__).resolve().parent / "secrets" / "board_auth.json"
COOKIE_NAME = "board_login"
LOGIN_SECONDS = 14 * 24 * 3600
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 200
MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 300

LOGIN_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Log in - Experiment Coordination Board</title>
<style>
body { margin: 0; min-height: 100vh; display: grid; place-items: center; background: #f6f1e7;
       color: #2b2620; font-family: Inter, "Noto Sans TC", system-ui, "Segoe UI", sans-serif; }
form { box-sizing: border-box; width: min(360px, 92vw); padding: 28px; background: #fffdf8;
       border: 1px solid #e6ddd0; border-radius: 10px; }
h1 { margin: 0 0 20px; font: 600 22px/1.3 Newsreader, Georgia, serif; }
label { display: block; margin-bottom: 6px; font-size: 14px; }
input, button { box-sizing: border-box; width: 100%; padding: 10px; font: inherit; border-radius: 6px; }
input { border: 1px solid #d6cbb8; background: #fffdf9; }
button { margin-top: 14px; border: 0; background: #355b96; color: #fff; cursor: pointer; }
button:hover { background: #29497a; }
.error { margin: 0 0 14px; padding: 10px; font-size: 14px; color: #8f2426; background: #fceeeb;
         border: 1px solid #edc2be; border-radius: 6px; }
</style>
</head>
<body>
<form method="post" action="/login">
<h1>Experiment Coordination Board</h1>
{% if error %}<p class="error" role="alert">{{ error }}</p>{% endif %}
<label for="password">Team password</label>
<input id="password" name="password" type="password" autocomplete="current-password" required autofocus>
<button type="submit">Log in</button>
</form>
</body>
</html>"""


def save_password(password, path=None):
    """Save the password's hash and a new cookie-signing key, readable only by this user."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"The password must have at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(f"The password can have at most {MAX_PASSWORD_LENGTH} characters.")
    path = Path(path or AUTH_PATH)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    data = {"passwordHash": generate_password_hash(password), "cookieKey": secrets.token_hex(32)}
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def load_auth(path):
    """The saved login data, or None when no password is set. A damaged file raises,
    so it can never turn the login off."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    data = json.loads(text)
    if not data.get("passwordHash") or not data.get("cookieKey"):
        raise ValueError("The login file is damaged. Run set_password.py again.")
    return data


class FailureLimit:
    """Blocks an address after too many wrong passwords in a short time."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._failures = {}
        self._lock = threading.Lock()

    def try_start(self, address):
        """Count an attempt up front, so parallel guesses cannot slip past the limit."""
        with self._lock:
            cutoff = self._clock() - FAILURE_WINDOW_SECONDS
            recent = {a: [t for t in times if t > cutoff] for a, times in self._failures.items()}
            self._failures = {a: times for a, times in recent.items() if times}
            times = self._failures.setdefault(address, [])
            if len(times) >= MAX_FAILURES:
                return False
            times.append(self._clock())
            return True

    def clear(self, address):
        with self._lock:
            self._failures.pop(address, None)


def register_auth(app, auth_path=None, require_login=None):
    path = Path(auth_path or AUTH_PATH)
    if require_login is None:
        require_login = os.environ.get("BOARD_REQUIRE_LOGIN", "").strip() == "1"
    limit = FailureLimit()

    def signer(auth):
        return URLSafeTimedSerializer(auth["cookieKey"], salt="board-login")

    def logged_in(auth):
        try:
            return signer(auth).loads(request.cookies.get(COOKIE_NAME, ""), max_age=LOGIN_SECONDS) == "ok"
        except BadSignature:  # also covers an expired cookie
            return False

    def login_page(error=None, status=200):
        return render_template_string(LOGIN_PAGE, error=error), status, {"Cache-Control": "no-store"}

    @app.before_request
    def check_login():
        auth = load_auth(path)
        if request.path in ("/login", "/logout"):
            return None
        if auth is None and not require_login:
            return None
        if auth is not None and logged_in(auth):
            return None
        if request.path.startswith("/api/"):
            return jsonify(error="Please log in.", code="login_required"), 401
        return redirect("/login")

    @app.get("/login")
    def show_login():
        auth = load_auth(path)
        if auth is None:
            if not require_login:
                return redirect("/")
            return login_page("No password is set yet. Run set_password.py on the server first.", 503)
        return redirect("/") if logged_in(auth) else login_page()

    @app.post("/login")
    def log_in():
        auth = load_auth(path)
        if auth is None:
            return redirect("/login")
        address = request.remote_addr
        if not limit.try_start(address):
            return login_page("Too many wrong passwords. Try again in a few minutes.", 429)
        password = request.form.get("password", "")
        if len(password) > MAX_PASSWORD_LENGTH or not check_password_hash(auth["passwordHash"], password):
            return login_page("Wrong password.", 401)
        limit.clear(address)
        resp = redirect("/", code=303)
        resp.set_cookie(COOKIE_NAME, signer(auth).dumps("ok"), max_age=LOGIN_SECONDS,
                        httponly=True, samesite="Lax", secure=request.is_secure)
        return resp

    @app.post("/logout")
    def log_out():
        resp = redirect("/login", code=303)
        resp.delete_cookie(COOKIE_NAME, httponly=True, samesite="Lax", secure=request.is_secure)
        return resp

    @app.get("/api/session")
    def session_info():
        """Whether the board uses a login, so the page knows to show Log out."""
        return jsonify(loginEnabled=load_auth(path) is not None)
