"""Database connection layer: local SQLite by default, Turso Hrana HTTP v2 in the cloud.

When TURSO_DATABASE_URL is configured (and no explicit local db_path is passed),
connections talk to Turso's /v2/pipeline endpoint using only the Python
standard library, while exposing a sqlite3-compatible Connection/Row/Cursor
surface so the rest of the backend works unchanged.
"""
from __future__ import annotations

import base64
import http.client
import json
import os
import re
import sqlite3
import ssl
from dataclasses import dataclass
from urllib.parse import urlparse


@dataclass(frozen=True)
class TursoTarget:
    url: str
    auth_token: str


def normalize_turso_url(url: str) -> str:
    cleaned = url.strip().rstrip("/")
    if cleaned.startswith("libsql://"):
        return "https://" + cleaned[len("libsql://"):]
    if cleaned.startswith("turso://"):
        return "https://" + cleaned[len("turso://"):]
    return cleaned


def is_remote(target) -> bool:
    return isinstance(target, TursoTarget)


def resolve_db_target(db_path=None, turso_url=None, turso_token=None, default_path=None):
    """Choose local SQLite path or remote TursoTarget.

    An explicit `db_path` (used by tests and CLI scripts) always stays local.
    Otherwise TURSO_DATABASE_URL selects Turso, falling back to BOARD_DB_PATH
    or `default_path`.
    """
    if db_path is not None:
        return db_path if is_remote(db_path) else str(db_path)

    raw_url = (turso_url if turso_url is not None else os.environ.get("TURSO_DATABASE_URL", "")).strip()
    if raw_url:
        normalized = normalize_turso_url(raw_url)
        token = (turso_token if turso_token is not None else os.environ.get("TURSO_AUTH_TOKEN", "")).strip()
        is_local_http = normalized.startswith("http://127.0.0.1") or normalized.startswith("http://localhost")
        if not token and not is_local_http:
            raise RuntimeError("TURSO_AUTH_TOKEN is required when TURSO_DATABASE_URL is set.")
        return TursoTarget(normalized, token)

    return str(os.environ.get("BOARD_DB_PATH") or default_path)


def split_sql_statements(script: str) -> list[str]:
    """Split a SQL script on top-level semicolons, ignoring comments and string literals."""
    statements: list[str] = []
    buf: list[str] = []
    has_code = False
    i = 0
    n = len(script)

    while i < n:
        ch = script[i]
        nxt = script[i + 1] if i + 1 < n else ""

        # Line comment: -- ... \n
        if ch == "-" and nxt == "-":
            buf.append("--")
            i += 2
            while i < n and script[i] != "\n":
                buf.append(script[i])
                i += 1
            continue

        # Block comment: /* ... */
        if ch == "/" and nxt == "*":
            buf.append("/*")
            i += 2
            while i < n:
                if script[i] == "*" and i + 1 < n and script[i + 1] == "/":
                    buf.append("*/")
                    i += 2
                    break
                buf.append(script[i])
                i += 1
            continue

        # Single-quoted string literal ('...' with '' escapes)
        if ch == "'":
            has_code = True
            buf.append(ch)
            i += 1
            while i < n:
                c = script[i]
                buf.append(c)
                i += 1
                if c == "'":
                    if i < n and script[i] == "'":
                        buf.append("'")
                        i += 1
                    else:
                        break
            continue

        # Double-quoted or backtick-quoted identifier
        if ch in ('"', "`"):
            quote = ch
            has_code = True
            buf.append(ch)
            i += 1
            while i < n:
                c = script[i]
                buf.append(c)
                i += 1
                if c == quote:
                    if i < n and script[i] == quote:
                        buf.append(quote)
                        i += 1
                    else:
                        break
            continue

        if ch == ";":
            stmt = "".join(buf).strip()
            if has_code and stmt:
                statements.append(stmt)
            buf = []
            has_code = False
            i += 1
            continue

        if not ch.isspace():
            has_code = True
        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if has_code and tail:
        statements.append(tail)
    return statements


def _strip_leading_sql_comments(sql: str) -> str:
    i = 0
    n = len(sql)
    while i < n:
        while i < n and sql[i].isspace():
            i += 1
        if i + 1 < n and sql[i] == "-" and sql[i + 1] == "-":
            i += 2
            while i < n and sql[i] != "\n":
                i += 1
            continue
        if i + 1 < n and sql[i] == "/" and sql[i + 1] == "*":
            i += 2
            while i + 1 < n and not (sql[i] == "*" and sql[i + 1] == "/"):
                i += 1
            i = min(n, i + 2)
            continue
        break
    return sql[i:]


def _first_keyword(sql: str) -> str:
    stripped = _strip_leading_sql_comments(sql)
    m = re.match(r"([A-Za-z]+)", stripped)
    return m.group(1).upper() if m else ""


def _is_dml(sql: str) -> bool:
    return _first_keyword(sql) in {"INSERT", "UPDATE", "DELETE", "REPLACE"}


def _encode_arg(value) -> dict:
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "integer", "value": "1" if value else "0"}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": float(value)}
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"type": "blob", "base64": base64.b64encode(bytes(value)).decode("ascii")}
    return {"type": "text", "value": str(value)}


def _decode_cell(cell: dict):
    ctype = cell.get("type")
    if ctype == "null":
        return None
    if ctype == "integer":
        return int(cell["value"])
    if ctype == "float":
        return float(cell["value"])
    if ctype == "text":
        return cell["value"]
    if ctype == "blob":
        return base64.b64decode(cell["base64"])
    return cell.get("value")


def _sqlite_error_from_message(message: str) -> sqlite3.Error:
    upper = message.upper()
    if any(tok in upper for tok in ("UNIQUE", "FOREIGN KEY", "CHECK", "NOT NULL", "CONSTRAINT")):
        return sqlite3.IntegrityError(message)
    return sqlite3.OperationalError(message)


class TursoRow:
    """Minimal sqlite3.Row-compatible row supporting index, key, and dict() access."""

    def __init__(self, columns: list[str], values: list):
        self._columns = list(columns)
        self._values = list(values)
        self._by_name = {col: idx for idx, col in enumerate(self._columns)}
        self._by_lower = {col.lower(): idx for idx, col in enumerate(self._columns)}

    def keys(self) -> list[str]:
        return list(self._columns)

    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return self._values[key]
        if isinstance(key, str):
            idx = self._by_name.get(key)
            if idx is None:
                idx = self._by_lower.get(key.lower())
            if idx is None:
                raise IndexError(f"No item with that key: {key}")
            return self._values[idx]
        raise TypeError("indices must be integers, slices, or strings")

    def __iter__(self):
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def __eq__(self, other) -> bool:
        if isinstance(other, TursoRow):
            return self._columns == other._columns and self._values == other._values
        return NotImplemented

    def __repr__(self) -> str:
        return f"TursoRow({dict(zip(self._columns, self._values))!r})"


class TursoCursor:
    def __init__(self, rows: list[TursoRow], rowcount: int = -1, lastrowid=None):
        self._rows = rows
        self._index = 0
        self.rowcount = rowcount
        self.lastrowid = lastrowid

    def fetchone(self):
        if self._index >= len(self._rows):
            return None
        row = self._rows[self._index]
        self._index += 1
        return row

    def fetchall(self) -> list[TursoRow]:
        if self._index == 0:
            self._index = len(self._rows)
            return list(self._rows)
        rest = self._rows[self._index:]
        self._index = len(self._rows)
        return rest

    def __iter__(self):
        return iter(self.fetchall())


class TursoConnection:
    """sqlite3-like Connection talking to Turso's Hrana v2 HTTP pipeline API."""

    def __init__(self, target: TursoTarget, timeout: float = 20.0):
        self._target = target
        self._timeout = timeout
        self._base_url = target.url.rstrip("/")
        self._baton: str | None = None
        self._fk_sent = False
        self._in_tx = False
        self._http: http.client.HTTPConnection | None = None
        self._http_origin: tuple[str, str, int] | None = None

    def _ensure_http(self, base_url: str) -> tuple[http.client.HTTPConnection, str]:
        parsed = urlparse(base_url)
        scheme = parsed.scheme.lower()
        host = parsed.hostname
        if not host:
            raise sqlite3.OperationalError(f"Invalid Turso URL: {base_url}")
        port = parsed.port or (443 if scheme == "https" else 80)
        origin = (scheme, host, port)
        if self._http is None or self._http_origin != origin:
            self._close_http()
            if scheme == "https":
                self._http = http.client.HTTPSConnection(
                    host, port, timeout=self._timeout, context=ssl.create_default_context()
                )
            elif scheme == "http":
                self._http = http.client.HTTPConnection(host, port, timeout=self._timeout)
            else:
                raise sqlite3.OperationalError(f"Unsupported Turso URL scheme: {scheme}")
            self._http_origin = origin
        base_path = parsed.path.rstrip("/")
        return self._http, f"{base_path}/v2/pipeline"

    def _close_http(self):
        if self._http is not None:
            try:
                self._http.close()
            except OSError:
                pass
            self._http = None
            self._http_origin = None

    def _pipeline(self, requests: list[dict]) -> list[dict]:
        payload = json.dumps({"baton": self._baton, "requests": requests}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self._target.auth_token:
            headers["Authorization"] = f"Bearer {self._target.auth_token}"

        attempts = 2 if self._baton is None else 1
        last_exc: Exception | None = None
        raw_body: bytes | None = None
        status = 0

        for attempt in range(attempts):
            try:
                conn, path = self._ensure_http(self._base_url)
                conn.request("POST", path, body=payload, headers=headers)
                resp = conn.getresponse()
                status = resp.status
                raw_body = resp.read()
                break
            except (http.client.RemoteDisconnected, BrokenPipeError, ConnectionResetError) as exc:
                self._close_http()
                last_exc = exc
                if attempt + 1 >= attempts:
                    raise sqlite3.OperationalError(f"Turso connection error: {exc}") from exc
            except (http.client.HTTPException, OSError, ssl.SSLError) as exc:
                self._close_http()
                raise sqlite3.OperationalError(f"Turso request failed: {exc}") from exc

        if raw_body is None:
            raise sqlite3.OperationalError(f"Turso connection error: {last_exc}")

        if status >= 400:
            detail = raw_body.decode("utf-8", errors="replace").strip()
            raise sqlite3.OperationalError(f"Turso HTTP {status}: {detail or 'request failed'}")

        try:
            data = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise sqlite3.OperationalError(f"Invalid JSON from Turso: {exc}") from exc

        self._baton = data.get("baton")
        if data.get("base_url"):
            self._base_url = str(data["base_url"]).rstrip("/")

        results = data.get("results") or []
        for entry in results:
            if entry.get("type") == "error":
                err = entry.get("error") or {}
                msg = err.get("message") or str(err) or "Turso SQL error"
                raise _sqlite_error_from_message(msg)
        return results

    @staticmethod
    def _stmt_request(sql: str, params=()) -> dict:
        if isinstance(params, dict):
            stmt = {
                "sql": sql,
                "named_args": [{"name": str(k), "value": _encode_arg(v)} for k, v in params.items()],
            }
        else:
            params_list = list(params)
            stmt = {"sql": sql}
            if params_list:
                stmt["args"] = [_encode_arg(v) for v in params_list]
        return {"type": "execute", "stmt": stmt}

    @staticmethod
    def _cursor_from_result(entry: dict) -> TursoCursor:
        result = (entry.get("response") or {}).get("result") or {}
        cols = [c.get("name", "") for c in (result.get("cols") or [])]
        rows = [
            TursoRow(cols, [_decode_cell(cell) for cell in raw_row])
            for raw_row in (result.get("rows") or [])
        ]
        affected = result.get("affected_row_count")
        rowcount = int(affected) if affected is not None else -1
        last_id = result.get("last_insert_rowid")
        return TursoCursor(rows, rowcount=rowcount, lastrowid=last_id)

    def _prelude_requests(self, need_tx: bool) -> list[dict]:
        reqs: list[dict] = []
        if not self._fk_sent:
            reqs.append(self._stmt_request("PRAGMA foreign_keys = ON"))
        if need_tx and not self._in_tx:
            reqs.append(self._stmt_request("BEGIN"))
        return reqs

    def execute(self, sql: str, params=()) -> TursoCursor:
        kw = _first_keyword(sql)
        if kw == "COMMIT":
            self.commit()
            return TursoCursor([], rowcount=0)
        if kw == "ROLLBACK":
            self.rollback()
            return TursoCursor([], rowcount=0)

        need_tx = _is_dml(sql)
        reqs = self._prelude_requests(need_tx=need_tx)
        reqs.append(self._stmt_request(sql, params))
        results = self._pipeline(reqs)
        self._fk_sent = True
        if need_tx or kw == "BEGIN":
            self._in_tx = True
        return self._cursor_from_result(results[-1])

    def executemany(self, sql: str, seq_of_params) -> TursoCursor:
        items = list(seq_of_params)
        if not items:
            return TursoCursor([], rowcount=0)
        need_tx = _is_dml(sql)
        reqs = self._prelude_requests(need_tx=need_tx)
        for params in items:
            reqs.append(self._stmt_request(sql, params))
        results = self._pipeline(reqs)
        self._fk_sent = True
        if need_tx:
            self._in_tx = True
        return self._cursor_from_result(results[-1])

    def executescript(self, sql_script: str) -> TursoCursor:
        if self._in_tx:
            self.commit()
        stmts = split_sql_statements(sql_script)
        if not stmts:
            return TursoCursor([], rowcount=0)
        reqs: list[dict] = []
        first_is_fk = _first_keyword(stmts[0]) == "PRAGMA" and "FOREIGN_KEYS" in stmts[0].upper()
        if not self._fk_sent and not first_is_fk:
            reqs.append(self._stmt_request("PRAGMA foreign_keys = ON"))
        for stmt in stmts:
            reqs.append(self._stmt_request(stmt))
        results = self._pipeline(reqs)
        self._fk_sent = True
        return self._cursor_from_result(results[-1])

    def commit(self):
        if not self._in_tx:
            return
        self._pipeline([self._stmt_request("COMMIT")])
        self._in_tx = False

    def rollback(self):
        if not self._in_tx:
            return
        try:
            self._pipeline([self._stmt_request("ROLLBACK")])
        finally:
            self._in_tx = False

    def close(self):
        try:
            if self._baton:
                try:
                    self._pipeline([{"type": "close"}])
                except sqlite3.Error:
                    pass
        finally:
            self._baton = None
            self._in_tx = False
            self._fk_sent = False
            self._close_http()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, _exc_val, _exc_tb):
        if exc_type is not None:
            self.rollback()
        else:
            self.commit()
        self.close()


def connect(target):
    if is_remote(target):
        return TursoConnection(target)
    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn
