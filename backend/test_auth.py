"""Tests for shared team passcode authentication (backend/auth.py)."""
from app import create_app


def test_auth_disabled_when_passcode_unset(tmp_path):
    client = create_app(tmp_path / "open.db").test_client()
    assert client.get("/api/auth/status").get_json() == {"required": False, "authenticated": True}
    assert client.get("/api/health").get_json() == {"status": "ok", "db": "sqlite"}
    assert client.get("/api/board").status_code == 200


def test_auth_blocks_api_routes_until_unlocked(tmp_path):
    client = create_app(tmp_path / "locked.db", passcode="lab-secret").test_client()

    assert client.get("/api/health").status_code == 200
    assert client.get("/api/auth/status").get_json() == {"required": True, "authenticated": False}

    for method, path, body in (
        ("GET", "/api/board", None),
        ("POST", "/api/tasks", {"title": "Unauthorized"}),
        ("GET", "/api/gpus", None),
        ("POST", "/api/suggestions", {"description": "Train model"}),
    ):
        resp = client.open(path, method=method, json=body)
        assert resp.status_code == 401
        assert resp.get_json()["code"] == "auth_required"

    # Wrong passcode fails
    bad = client.post("/api/auth/login", json={"passcode": "wrong"})
    assert bad.status_code == 401
    assert bad.get_json()["code"] == "invalid_passcode"

    # Correct passcode sets HttpOnly cookie and unlocks endpoints
    ok = client.post("/api/auth/login", json={"passcode": "lab-secret"})
    assert ok.status_code == 200
    assert ok.get_json() == {"ok": True}
    set_cookie = ok.headers.get("Set-Cookie", "")
    assert "board_session=" in set_cookie
    assert "HttpOnly" in set_cookie

    assert client.get("/api/auth/status").get_json() == {"required": True, "authenticated": True}
    assert client.get("/api/board").status_code == 200
    created = client.post("/api/tasks", json={"title": "Authorized task"})
    assert created.status_code == 201


def test_auth_logout_and_passcode_rotation(tmp_path):
    db = tmp_path / "rotate.db"
    c1 = create_app(db, passcode="first-pass").test_client()
    assert c1.post("/api/auth/login", json={"passcode": "first-pass"}).status_code == 200
    assert c1.get("/api/board").status_code == 200

    # Logout clears session cookie
    assert c1.post("/api/auth/logout").status_code == 200
    assert c1.get("/api/board").status_code == 401

    # Rotating BOARD_PASSCODE invalidates previously issued cookies
    assert c1.post("/api/auth/login", json={"passcode": "first-pass"}).status_code == 200
    old_cookie = c1.get_cookie("board_session").value
    c2 = create_app(db, passcode="second-pass").test_client()
    c2.set_cookie("board_session", old_cookie)
    assert c2.get("/api/board").status_code == 401


def test_auth_login_rate_limits_repeated_failures(tmp_path):
    client = create_app(tmp_path / "rate.db", passcode="secret").test_client()
    for _ in range(10):
        assert client.post("/api/auth/login", json={"passcode": "nope"}).status_code == 401
    limited = client.post("/api/auth/login", json={"passcode": "nope"})
    assert limited.status_code == 429
    assert limited.get_json()["code"] == "rate_limited"
