"""Tests for cloud AI settings persistence in Turso (backend/ai_store.py + app.py)."""
import base64
import json
import sqlite3
import threading
import uuid

import pytest

import ai_suggest
import app as app_mod
import db as db_mod


def _encode_cell(value):
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "integer", "value": "1" if value else "0"}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    if isinstance(value, (bytes, bytearray)):
        return {"type": "blob", "base64": base64.b64encode(bytes(value)).decode("ascii")}
    return {"type": "text", "value": str(value)}


def _decode_arg(arg):
    t = arg.get("type")
    if t == "null":
        return None
    if t == "integer":
        return int(arg["value"])
    if t == "float":
        return float(arg["value"])
    if t == "text":
        return arg["value"]
    if t == "blob":
        return base64.b64decode(arg["base64"])
    return arg.get("value")


@pytest.fixture
def cloud_turso(monkeypatch):
    db_conn = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
    lock = threading.Lock()
    token = "test-turso-token"
    url = "https://cloud-ai-test.turso.io"

    class FakeResponse:
        def __init__(self, status: int, data: bytes):
            self.status = status
            self._data = data

        def read(self) -> bytes:
            return self._data

    class FakeHttpConn:
        def __init__(self):
            self._resp = None

        def request(self, method, path, body=None, headers=None):
            headers = headers or {}
            if method != "POST" or path != "/v2/pipeline" or headers.get("Authorization") != f"Bearer {token}":
                self._resp = FakeResponse(401, b"unauthorized")
                return
            req_data = json.loads(body.decode("utf-8"))
            baton = req_data.get("baton") or uuid.uuid4().hex
            results = []
            closed = False
            with lock:
                for req in req_data.get("requests", []):
                    rtype = req.get("type")
                    if rtype == "close":
                        closed = True
                        results.append({"type": "ok", "response": {"type": "close"}})
                        continue
                    stmt = req["stmt"]
                    params = (
                        {a["name"]: _decode_arg(a["value"]) for a in stmt["named_args"]}
                        if "named_args" in stmt
                        else [_decode_arg(a) for a in stmt.get("args", [])]
                    )
                    try:
                        cur = db_conn.execute(stmt["sql"], params)
                        cols = [{"name": d[0], "decltype": None} for d in cur.description] if cur.description else []
                        rows = [[_encode_cell(v) for v in r] for r in cur.fetchall()] if cur.description else []
                        results.append({
                            "type": "ok",
                            "response": {
                                "type": "execute",
                                "result": {
                                    "cols": cols,
                                    "rows": rows,
                                    "affected_row_count": cur.rowcount if cur.rowcount >= 0 else 0,
                                    "last_insert_rowid": str(cur.lastrowid) if cur.lastrowid else None,
                                },
                            },
                        })
                    except sqlite3.Error as exc:
                        results.append({"type": "error", "error": {"message": str(exc)}})
            payload = json.dumps({"baton": None if closed else baton, "results": results}).encode("utf-8")
            self._resp = FakeResponse(200, payload)

        def getresponse(self):
            return self._resp

        def close(self):
            return

    monkeypatch.setattr(db_mod.TursoConnection, "_ensure_http", lambda self, _base: (FakeHttpConn(), "/v2/pipeline"))
    monkeypatch.setenv("TURSO_DATABASE_URL", url)
    monkeypatch.setenv("TURSO_AUTH_TOKEN", token)
    try:
        yield db_conn
    finally:
        db_conn.close()


def test_cloud_ai_settings_require_passcode_for_remote_edits(cloud_turso):
    # Without BOARD_PASSCODE, remote browsers cannot overwrite cloud AI settings.
    client = app_mod.create_app().test_client()
    status = client.get("/api/ai/status", environ_base={"REMOTE_ADDR": "203.0.113.10"}).get_json()
    assert status["storage"] == "cloud"
    assert status["canEdit"] is False
    resp = client.put(
        "/api/ai/settings",
        json={"provider": "groq", "apiKey": "gsk-secret-123"},
        environ_base={"REMOTE_ADDR": "203.0.113.10"},
    )
    assert resp.status_code == 403


def test_cloud_ai_settings_persist_default_and_per_user_overrides(cloud_turso, monkeypatch):
    monkeypatch.setenv("BOARD_PASSCODE", "team-pass")
    app = app_mod.create_app()

    # Unauthenticated clients are blocked from AI endpoints
    anon = app.test_client()
    assert anon.get("/api/ai/status").status_code == 401
    assert anon.put("/api/ai/settings", json={"provider": "groq", "apiKey": "gsk-1"}).status_code == 401
    assert anon.get("/api/ai/models?provider=groq").status_code == 401

    # Host unlocks and saves the first key -> automatically becomes shared board default
    host = app.test_client()
    assert host.post("/api/auth/login", json={"passcode": "team-pass"}).status_code == 200
    saved = host.put(
        "/api/ai/settings",
        json={"provider": "groq", "model": "openai/gpt-oss-20b", "apiKey": "gsk-host-default-123"},
    )
    assert saved.status_code == 200
    host_status = saved.get_json()
    assert host_status["storage"] == "cloud"
    assert host_status["configured"] is True
    assert host_status["hasDefault"] is True
    assert host_status["hasPersonal"] is False
    assert host_status["provider"] == "groq"
    assert "gsk-host-default-123" not in saved.get_data(as_text=True)

    # Simulate Render cold-start restart: default settings survive in Turso
    restarted_app = app_mod.create_app()
    host2 = restarted_app.test_client()
    assert host2.post("/api/auth/login", json={"passcode": "team-pass"}).status_code == 200
    assert host2.get("/api/ai/status").get_json()["configured"] is True

    # Teammate B unlocks in a separate browser -> inherits board default
    teammate = restarted_app.test_client()
    assert teammate.post("/api/auth/login", json={"passcode": "team-pass"}).status_code == 200
    tm_status = teammate.get("/api/ai/status").get_json()
    assert tm_status["configured"] is True
    assert tm_status["provider"] == "groq"
    assert tm_status["hasDefault"] is True
    assert tm_status["hasPersonal"] is False

    # Teammate B saves personal Gemini key (saveAsDefault=False) -> gets HttpOnly profile cookie
    tm_saved = teammate.put(
        "/api/ai/settings",
        json={
            "provider": "gemini",
            "model": "gemini-flash-latest",
            "apiKey": "AIza-teammate-key-456",
            "saveAsDefault": False,
        },
    )
    assert tm_saved.status_code == 200
    assert "board_ai_profile=" in tm_saved.headers.get("Set-Cookie", "")
    assert "HttpOnly" in tm_saved.headers.get("Set-Cookie", "")
    tm_json = tm_saved.get_json()
    assert tm_json["provider"] == "gemini"
    assert tm_json["hasPersonal"] is True
    assert tm_json["hasDefault"] is True
    assert "AIza-teammate-key-456" not in tm_saved.get_data(as_text=True)

    # Host still uses Groq board default, while Teammate B uses their personal Gemini key
    seen_auth_headers = []

    class FakeSuggestResp:
        def __init__(self, payload: bytes):
            self._payload = payload

        def read(self):
            return self._payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=60):
        seen_auth_headers.append((req.full_url, req.get_header("Authorization")))
        content = json.dumps({"tasks": [], "reason": "no_work"})
        body = json.dumps({"choices": [{"message": {"content": content}}]}).encode("utf-8")
        return FakeSuggestResp(body)

    orig_init = ai_suggest.AiSuggester.__init__
    monkeypatch.setattr(
        ai_suggest.AiSuggester,
        "__init__",
        lambda self, urlopen=fake_urlopen, environ=None: orig_init(self, urlopen=fake_urlopen, environ=environ),
    )
    assert host2.post("/api/suggestions", json={"description": "hello"}).status_code == 200
    assert teammate.post("/api/suggestions", json={"description": "hello"}).status_code == 200
    assert seen_auth_headers[0][1] == "Bearer gsk-host-default-123"
    assert seen_auth_headers[1][1] == "Bearer AIza-teammate-key-456"

    # Teammate B resets personal overrides -> falls back to Host's Groq default
    reset = teammate.delete("/api/ai/settings")
    assert reset.status_code == 200
    reset_json = reset.get_json()
    assert reset_json["provider"] == "groq"
    assert reset_json["hasPersonal"] is False
    assert reset_json["hasDefault"] is True


def test_local_sqlite_mode_keeps_env_file_behavior(tmp_path):
    env_file = tmp_path / ".env"
    client = app_mod.create_app(tmp_path / "local.db", env_path=env_file).test_client()
    status = client.get("/api/ai/status").get_json()
    assert "storage" not in status
    assert status["canEdit"] is True
    assert client.delete("/api/ai/settings").status_code == 400
