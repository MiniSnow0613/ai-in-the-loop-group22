"""Tests for backend/db.py: target resolution, SQL splitting, and Hrana v2 HTTP client."""
import base64
import json
import sqlite3
import threading
import uuid

import pytest

import app as app_mod
import db as db_mod


# ---------- URL normalization and target resolution ----------

def test_normalize_turso_url():
    assert db_mod.normalize_turso_url("  libsql://board-org.turso.io/ ") == "https://board-org.turso.io"
    assert db_mod.normalize_turso_url("turso://board-org.turso.io") == "https://board-org.turso.io"
    assert db_mod.normalize_turso_url("https://board-org.turso.io/") == "https://board-org.turso.io"


def test_resolve_db_target_explicit_path_wins_over_turso(monkeypatch, tmp_path):
    monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://example.turso.io")
    monkeypatch.setenv("TURSO_AUTH_TOKEN", "secret")
    local = tmp_path / "explicit.db"
    target = db_mod.resolve_db_target(db_path=local, default_path=tmp_path / "default.db")
    assert target == str(local)
    assert not db_mod.is_remote(target)


def test_resolve_db_target_turso_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://board-team.turso.io/")
    monkeypatch.setenv("TURSO_AUTH_TOKEN", "tok-123")
    target = db_mod.resolve_db_target(default_path=tmp_path / "default.db")
    assert db_mod.is_remote(target)
    assert target == db_mod.TursoTarget("https://board-team.turso.io", "tok-123")


def test_resolve_db_target_requires_token_for_remote(monkeypatch, tmp_path):
    monkeypatch.setenv("TURSO_DATABASE_URL", "libsql://board-team.turso.io")
    monkeypatch.delenv("TURSO_AUTH_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="TURSO_AUTH_TOKEN"):
        db_mod.resolve_db_target(default_path=tmp_path / "default.db")


def test_resolve_db_target_local_fallback(monkeypatch, tmp_path):
    monkeypatch.delenv("TURSO_DATABASE_URL", raising=False)
    monkeypatch.delenv("BOARD_DB_PATH", raising=False)
    default_db = tmp_path / "board.db"
    assert db_mod.resolve_db_target(default_path=default_db) == str(default_db)

    custom_db = tmp_path / "custom.db"
    monkeypatch.setenv("BOARD_DB_PATH", str(custom_db))
    assert db_mod.resolve_db_target(default_path=default_db) == str(custom_db)


# ---------- SQL statement splitting ----------

def test_split_sql_statements_handles_comments_and_strings():
    script = """
    -- comment with semicolon ; inside it
    CREATE TABLE a (id TEXT PRIMARY KEY, note TEXT DEFAULT 'a;b''c');
    /* block comment;
       with ; semicolons */
    CREATE TABLE "b;c" (id INT);
    -- trailing comment only;
    """
    stmts = db_mod.split_sql_statements(script)
    assert len(stmts) == 2
    assert "CREATE TABLE a" in stmts[0]
    assert 'CREATE TABLE "b;c"' in stmts[1]


def test_split_sql_statements_parses_app_schema_cleanly():
    stmts = db_mod.split_sql_statements(app_mod.SCHEMA)
    # 7 CREATE TABLE + 3 CREATE INDEX statements in app.SCHEMA
    assert len(stmts) == 10
    conn = sqlite3.connect(":memory:")
    for stmt in stmts:
        conn.execute(stmt)
    tables = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert {"meta", "members", "tasks", "task_dependencies", "gpus", "gpu_bookings", "ai_settings"} <= tables
    conn.close()


# ---------- Fake Hrana v2 server + end-to-end Flask CRUD ----------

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
def fake_turso(monkeypatch):
    db_conn = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
    lock = threading.Lock()
    expected_token = "test-turso-token"
    active_batons: set[str] = set()
    base_url = "https://fake-board-org.turso.io"
    redirect_url = "https://node1.fake-board-org.turso.io"

    class FakeResponse:
        def __init__(self, status: int, data: bytes):
            self.status = status
            self._data = data

        def read(self) -> bytes:
            return self._data

    class FakeHttpConn:
        def __init__(self, current_base: str):
            self._base = current_base
            self._resp: FakeResponse | None = None

        def request(self, method, path, body=None, headers=None):
            headers = headers or {}
            if method != "POST" or path != "/v2/pipeline":
                self._resp = FakeResponse(404, b"not found")
                return
            if headers.get("Authorization", "") != f"Bearer {expected_token}":
                self._resp = FakeResponse(401, b"unauthorized")
                return

            req_data = json.loads(body.decode("utf-8"))
            baton = req_data.get("baton")
            is_new = baton is None
            if is_new:
                baton = uuid.uuid4().hex
                active_batons.add(baton)

            results = []
            closed = False
            with lock:
                for req in req_data.get("requests", []):
                    rtype = req.get("type")
                    if rtype == "close":
                        closed = True
                        active_batons.discard(baton)
                        results.append({"type": "ok", "response": {"type": "close"}})
                        continue
                    if rtype != "execute":
                        results.append({"type": "error", "error": {"message": f"Unsupported: {rtype}"}})
                        continue
                    stmt = req["stmt"]
                    sql = stmt["sql"]
                    if "named_args" in stmt:
                        params = {a["name"]: _decode_arg(a["value"]) for a in stmt["named_args"]}
                    else:
                        params = [_decode_arg(a) for a in stmt.get("args", [])]
                    try:
                        cur = db_conn.execute(sql, params)
                        cols = (
                            [{"name": d[0], "decltype": None} for d in cur.description]
                            if cur.description
                            else []
                        )
                        rows = (
                            [[_encode_cell(v) for v in row] for row in cur.fetchall()]
                            if cur.description
                            else []
                        )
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

            resp = {
                "baton": None if closed else baton,
                "base_url": redirect_url if is_new and not closed else None,
                "results": results,
            }
            self._resp = FakeResponse(200, json.dumps(resp).encode("utf-8"))

        def getresponse(self):
            return self._resp

        def close(self):
            return

    def fake_ensure_http(self, current_base):
        return FakeHttpConn(current_base), "/v2/pipeline"

    monkeypatch.setattr(db_mod.TursoConnection, "_ensure_http", fake_ensure_http)
    try:
        yield base_url, expected_token, db_conn
    finally:
        db_conn.close()


def test_turso_connection_types_row_and_rollback(fake_turso):
    url, token, _ = fake_turso
    target = db_mod.TursoTarget(url, token)
    conn = db_mod.connect(target)
    try:
        conn.executescript(
            "CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT, weight REAL, active INTEGER, raw BLOB);"
        )
        conn.execute(
            "INSERT INTO items VALUES (?, ?, ?, ?, ?)",
            (1, "alpha", 1.5, True, b"\x01\x02"),
        )
        conn.commit()
        row = conn.execute("SELECT id, name, weight, active, raw FROM items WHERE id = ?", (1,)).fetchone()
        assert row["name"] == "alpha"
        assert row[0] == 1
        assert dict(row) == {
            "id": 1,
            "name": "alpha",
            "weight": 1.5,
            "active": 1,
            "raw": b"\x01\x02",
        }

        # Rollback discards uncommitted DML
        conn.execute("INSERT INTO items VALUES (?, ?, ?, ?, ?)", (2, "rolled-back", 2.0, False, None))
        conn.rollback()
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 1
    finally:
        conn.close()


def test_flask_app_runs_full_crud_against_turso(monkeypatch, fake_turso):
    url, token, _ = fake_turso
    monkeypatch.setenv("TURSO_DATABASE_URL", url)
    monkeypatch.setenv("TURSO_AUTH_TOKEN", token)

    app = app_mod.create_app()
    assert db_mod.is_remote(app.config["DB_TARGET"])
    client = app.test_client()

    health = client.get("/api/health").get_json()
    assert health == {"status": "ok", "db": "turso"}

    # Fresh Turso seed: 2 members, 2 example tasks, 1 GPU
    board = client.get("/api/board").get_json()
    assert [m["id"] for m in board["members"]] == ["member-a", "member-b"]
    assert len(board["tasks"]) == 2

    # Create task -> update task -> book GPU -> delete task (cascade)
    created = client.post(
        "/api/tasks",
        json={"title": "Evaluate Turso", "description": "Cloud persistence", "prerequisites": ["example-train-model"]},
    )
    assert created.status_code == 201
    tid = created.get_json()["createdId"]

    patched = client.patch(f"/api/tasks/{tid}", json={"assigneeId": "member-a", "needsGpu": True})
    assert patched.status_code == 200

    gpus = client.get("/api/gpus").get_json()["gpus"]
    assert len(gpus) == 1
    booking = client.post(
        "/api/gpu-bookings",
        json={"gpuId": gpus[0]["id"], "taskId": tid, "startAt": "2026-12-08T10:00", "endAt": "2026-12-08T12:00"},
    )
    assert booking.status_code == 200

    deleted = client.delete(f"/api/tasks/{tid}")
    assert deleted.status_code == 200
    assert all(t["id"] != tid for t in deleted.get_json()["tasks"])
    # Cascade removed the task's GPU booking
    assert client.get("/api/gpus").get_json()["bookings"] == []

    # Re-initializing on the same Turso DB is idempotent
    board_after = app_mod.create_app().test_client().get("/api/board").get_json()
    assert len(board_after["tasks"]) == 2
