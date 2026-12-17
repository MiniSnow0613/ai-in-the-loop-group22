"""Tests for the shared-password login (auth.py)."""
import os

import pytest

import auth
from app import create_app

PASSWORD = "fake-test-password"
WAN = {"REMOTE_ADDR": "203.0.113.5"}


@pytest.fixture
def auth_file(tmp_path, monkeypatch):
    path = tmp_path / "secrets" / "board_auth.json"
    monkeypatch.setattr(auth, "AUTH_PATH", path)
    return path


@pytest.fixture
def client(tmp_path, auth_file):
    auth.save_password(PASSWORD)
    return create_app(tmp_path / "test.db").test_client()


def log_in(client, password=PASSWORD, **kwargs):
    return client.post("/login", data={"password": password}, **kwargs)


def test_no_password_keeps_the_board_open(tmp_path, auth_file):
    client = create_app(tmp_path / "test.db").test_client()
    assert client.get("/api/board").status_code == 200
    assert client.get("/api/session").get_json() == {"loginEnabled": False}


def test_public_mode_without_password_lets_nobody_in(tmp_path, auth_file, monkeypatch):
    monkeypatch.setenv("BOARD_REQUIRE_LOGIN", "1")
    client = create_app(tmp_path / "test.db").test_client()
    assert client.get("/api/board").status_code == 401
    assert client.get("/login").status_code == 503
    log_in(client, "")
    assert client.get("/api/board").status_code == 401
    auth.save_password(PASSWORD)  # applies without a restart
    log_in(client)
    assert client.get("/api/board").status_code == 200


def test_everything_needs_login(client):
    for method, url in [("get", "/api/board"), ("post", "/api/tasks"), ("get", "/api/ai/status"),
                        ("put", "/api/ai/settings"), ("post", "/api/suggestions"), ("get", "/api/gpus")]:
        resp = getattr(client, method)(url)
        assert resp.status_code == 401 and resp.get_json()["code"] == "login_required"
    for url in ("/", "/assets/index.js"):
        resp = client.get(url)
        assert resp.status_code == 302 and resp.headers["Location"] == "/login"


def test_log_in_and_out(client):
    assert log_in(client, "wrong-password").status_code == 401
    assert client.get("/api/board").status_code == 401
    resp = log_in(client)
    assert resp.status_code == 303
    cookie = resp.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    assert client.get("/api/board").status_code == 200
    client.post("/logout")
    assert client.get("/api/board").status_code == 401


def test_cookie_is_https_only_over_https(client):
    assert "Secure" in log_in(client, base_url="https://localhost").headers["Set-Cookie"]


def test_forged_cookie_is_rejected(client):
    client.set_cookie(auth.COOKIE_NAME, "ok")
    assert client.get("/api/board").status_code == 401


def test_new_password_logs_everyone_out(client):
    log_in(client)
    auth.save_password("another-fake-password")
    assert client.get("/api/board").status_code == 401
    assert log_in(client).status_code == 401


def test_too_many_wrong_passwords_block_that_address_only(client):
    for _ in range(auth.MAX_FAILURES):
        assert log_in(client, "wrong-password", environ_base=WAN).status_code == 401
    assert log_in(client, environ_base=WAN).status_code == 429
    assert log_in(client).status_code == 303


def test_failures_expire():
    now = [0]
    limit = auth.FailureLimit(clock=lambda: now[0])
    assert all(limit.try_start("a") for _ in range(auth.MAX_FAILURES))
    assert not limit.try_start("a")
    now[0] = auth.FAILURE_WINDOW_SECONDS + 1
    assert limit.try_start("a")


def test_login_does_not_unlock_ai_settings_remotely(client):
    log_in(client, environ_base=WAN)
    resp = client.put("/api/ai/settings", json={"provider": "groq"}, environ_base=WAN)
    assert resp.status_code == 403 and resp.get_json()["code"] == "local_only"


def test_password_file_is_private_and_hashed(client, auth_file):
    assert PASSWORD not in auth_file.read_text(encoding="utf-8")
    if os.name == "posix":
        assert auth_file.stat().st_mode & 0o077 == 0


def test_short_password_is_refused(auth_file):
    with pytest.raises(ValueError):
        auth.save_password("short")
    assert not auth_file.exists()


def test_damaged_file_does_not_open_the_board(client, auth_file):
    auth_file.write_text("{}", encoding="utf-8")
    assert client.get("/api/board").status_code == 500


def test_empty_demo_check_works_with_a_password_set(tmp_path, auth_file):
    import create_empty_demo

    auth.save_password(PASSWORD)
    path = tmp_path / "empty.db"
    create_empty_demo.build_empty(path)
    create_empty_demo.verify(path)
