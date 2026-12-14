"""Tests for scripts/deploy_cloud.py using mocked Turso & Render HTTP APIs."""
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import deploy_cloud  # noqa: E402


def test_normalize_github_repo_and_validate_name():
    assert (
        deploy_cloud.normalize_github_repo("git@github.com:MiniSnow0613/ai-in-the-loop-group22.git")
        == "https://github.com/MiniSnow0613/ai-in-the-loop-group22"
    )
    assert (
        deploy_cloud.normalize_github_repo("https://github.com/MiniSnow0613/ai-in-the-loop-group22.git/")
        == "https://github.com/MiniSnow0613/ai-in-the-loop-group22"
    )
    assert deploy_cloud.validate_name("  lab-board-1  ") == "lab-board-1"
    for bad in ("ab", "Bad_Name", "-bad", "bad-", "a" * 49):
        with pytest.raises(deploy_cloud.DeployError):
            deploy_cloud.validate_name(bad)


class _FakeHttpResponse:
    def __init__(self, payload):
        self._data = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_deploy_cloud_happy_path_and_no_ai_keys(monkeypatch, capsys):
    calls = []
    deploy_polls = [0]

    def fake_urlopen(req, timeout=30):
        body = json.loads(req.data.decode("utf-8")) if req.data else None
        calls.append((req.get_method(), req.full_url, req.get_header("Authorization"), body))
        url = req.full_url
        method = req.get_method()

        if url == "https://api.turso.tech/v1/organizations":
            return _FakeHttpResponse([{"slug": "my-org", "name": "My Org"}])
        if url == "https://api.turso.tech/v1/organizations/my-org/groups" and method == "GET":
            return _FakeHttpResponse({"groups": []})
        if url == "https://api.turso.tech/v1/organizations/my-org/groups" and method == "POST":
            return _FakeHttpResponse({"group": {"name": "default", "location": "nrt"}})
        if url == "https://api.turso.tech/v1/organizations/my-org/databases" and method == "POST":
            return _FakeHttpResponse({
                "database": {"Name": "lab-board", "Hostname": "lab-board-my-org.aws-ap-northeast-1.turso.io"}
            })
        if url.startswith("https://api.turso.tech/v1/organizations/my-org/databases/lab-board/auth/tokens"):
            return _FakeHttpResponse({"jwt": "turso-db-jwt-secret"})
        if url == "https://api.render.com/v1/owners?limit=20":
            return _FakeHttpResponse([{"owner": {"id": "usr-123", "name": "Team"}}])
        if url == "https://api.render.com/v1/services" and method == "POST":
            # Exercise fallback from `runtime` to `env` if Render rejects `runtime`
            if "runtime" in body["serviceDetails"]:
                raise urllib.error.HTTPError(
                    url, 400, "Bad Request", {}, io.BytesIO(b'{"message":"unknown field runtime"}')
                )
            return _FakeHttpResponse({
                "service": {
                    "id": "srv-999",
                    "serviceDetails": {"url": "https://lab-board.onrender.com"},
                },
                "deployId": "dep-1",
            })
        if url == "https://api.render.com/v1/services/srv-999/deploys/dep-1":
            deploy_polls[0] += 1
            status = "build_in_progress" if deploy_polls[0] == 1 else "live"
            return _FakeHttpResponse({"id": "dep-1", "status": status})
        raise AssertionError(f"Unexpected request: {method} {url}")

    seeded_args = []
    monkeypatch.setattr(deploy_cloud.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(deploy_cloud.time, "sleep", lambda _s: None)
    monkeypatch.setattr(deploy_cloud, "seed_turso_demo", lambda u, t: seeded_args.append((u, t)))
    monkeypatch.setenv("TURSO_API_TOKEN", "turso-platform-secret")
    monkeypatch.setenv("RENDER_API_KEY", "render-api-secret")

    rc = deploy_cloud.main([
        "--name", "lab-board",
        "--passcode", "team-secret-pass",
        "--repo", "https://github.com/MiniSnow0613/ai-in-the-loop-group22",
        "--branch", "main",
        "--seed-demo",
    ])
    assert rc == 0

    out = capsys.readouterr().out
    assert "https://lab-board.onrender.com" in out
    # Secrets must never be printed to terminal output
    for secret in ("turso-platform-secret", "render-api-secret", "turso-db-jwt-secret", "team-secret-pass"):
        assert secret not in out

    # Demo seeding received the created Turso DB coordinates
    assert seeded_args == [("libsql://lab-board-my-org.aws-ap-northeast-1.turso.io", "turso-db-jwt-secret")]

    # Verify Render payload: Docker + Free plan + no AI keys in envVars
    render_post = [c for c in calls if c[0] == "POST" and c[1].endswith("/v1/services")][-1][3]
    assert render_post["serviceDetails"]["env"] == "docker"
    assert render_post["serviceDetails"]["plan"] == "free"
    assert render_post["serviceDetails"]["healthCheckPath"] == "/api/health"
    env_map = {item["key"]: item["value"] for item in render_post["envVars"]}
    assert env_map == {
        "TURSO_DATABASE_URL": "libsql://lab-board-my-org.aws-ap-northeast-1.turso.io",
        "TURSO_AUTH_TOKEN": "turso-db-jwt-secret",
        "BOARD_PASSCODE": "team-secret-pass",
    }


def test_deploy_cloud_reports_failed_deploy(monkeypatch, capsys):
    def fake_urlopen(req, timeout=30):
        url = req.full_url
        if "turso.tech/v1/organizations" in url and url.endswith("/organizations"):
            return _FakeHttpResponse([{"slug": "org1"}])
        if url.endswith("/groups"):
            return _FakeHttpResponse({"groups": [{"name": "default"}]})
        if url.endswith("/databases"):
            return _FakeHttpResponse({"database": {"Name": "b", "Hostname": "b-org1.turso.io"}})
        if "/auth/tokens" in url:
            return _FakeHttpResponse({"jwt": "jwt-1"})
        if "/owners" in url:
            return _FakeHttpResponse([{"owner": {"id": "usr-1"}}])
        if url.endswith("/services"):
            return _FakeHttpResponse({"service": {"id": "srv-1"}, "deployId": "dep-fail"})
        if url.endswith("/deploys/dep-fail"):
            return _FakeHttpResponse({"id": "dep-fail", "status": "build_failed"})
        raise AssertionError(url)

    monkeypatch.setattr(deploy_cloud.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(deploy_cloud.time, "sleep", lambda _s: None)
    monkeypatch.setenv("TURSO_API_TOKEN", "tok")
    monkeypatch.setenv("RENDER_API_KEY", "rk")

    rc = deploy_cloud.main(["--name", "board-one", "--passcode", "pass123"])
    assert rc == 1
    assert "build_failed" in capsys.readouterr().err


def test_interactive_prompts_are_visible_and_explicit_ids_skip_lookups(monkeypatch, capsys):
    seen_urls = []

    def fake_urlopen(req, timeout=30):
        seen_urls.append(req.full_url)
        url = req.full_url
        if url.endswith("/organizations/explicit-org/groups"):
            return _FakeHttpResponse({"groups": [{"name": "default"}]})
        if url.endswith("/organizations/explicit-org/databases"):
            return _FakeHttpResponse({"database": {"Name": "my-board", "Hostname": "my-board-explicit-org.turso.io"}})
        if "/auth/tokens" in url:
            return _FakeHttpResponse({"jwt": "db-jwt"})
        if url.endswith("/services"):
            return _FakeHttpResponse({
                "service": {"id": "srv-2", "serviceDetails": {"url": "https://my-board.onrender.com"}},
                "deployId": "dep-2",
            })
        raise AssertionError(f"Unexpected lookup URL: {url}")

    # Includes an invalid name first to verify _prompt_name re-prompts cleanly
    answers = iter(["turso-tok", "render-tok", "Bad_Name", "my-board", "visible-pass"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(answers))
    monkeypatch.delenv("TURSO_API_TOKEN", raising=False)
    monkeypatch.delenv("RENDER_API_KEY", raising=False)
    monkeypatch.delenv("BOARD_PASSCODE", raising=False)
    monkeypatch.setattr(deploy_cloud.urllib.request, "urlopen", fake_urlopen)

    rc = deploy_cloud.main(["--turso-org", "explicit-org", "--render-owner", "tea-123", "--no-wait"])
    assert rc == 0

    out = capsys.readouterr().out
    assert "All groups (organization-scoped)" in out
    assert "Web and private services, static sites, background workers, and cron jobs" in out
    assert "Environment variables and secret files" in out
    assert "change to Write" in out
    assert "Deployment information" in out
    assert "Run deployments" in out
    assert "Members, notifications, webhooks, and log and metric streams" in out
    assert "3-48 chars" in out
    assert not any(u.endswith("/organizations") or "/owners" in u for u in seen_urls)
