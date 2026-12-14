"""One-command cloud deployment script for Group 22 (Turso + Render).

Creates a free Turso database and auth token, optionally seeds the demo board,
creates a free Render Docker web service connected to this repo, and prints the
permanent sharable HTTPS URL. Uses only the Python standard library so it works
natively on Windows PowerShell, macOS, and Linux without extra CLIs or WSL.

AI provider keys are NOT entered here: once the URL is live, open AI settings
in the AI Assistant panel and keys are stored automatically in Turso.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPO_URL = "https://github.com/MiniSnow0613/ai-in-the-loop-group22"
TURSO_API_BASE = "https://api.turso.tech/v1"
RENDER_API_BASE = "https://api.render.com/v1"

TURSO_TOKENS_PAGE = "https://app.turso.tech"
RENDER_KEYS_PAGE = "https://dashboard.render.com/u/settings#api-keys"

TERMINAL_FAIL_STATUSES = {"build_failed", "update_failed", "pre_deploy_failed", "canceled", "deactivated"}


class DeployError(RuntimeError):
    """User-facing provisioning error (never includes secret tokens)."""


def normalize_github_repo(url: str) -> str:
    cleaned = url.strip().rstrip("/")
    ssh_match = re.match(r"^(?:ssh://)?git@github\.com[:/](.+?)(?:\.git)?$", cleaned)
    if ssh_match:
        return f"https://github.com/{ssh_match.group(1).rstrip('/')}"
    if cleaned.endswith(".git"):
        cleaned = cleaned[:-4].rstrip("/")
    return cleaned


def detect_git_defaults(cwd: Path = REPO_ROOT) -> tuple[str, str]:
    def run_git(*args: str) -> str:
        try:
            res = subprocess.run(
                ["git", *args],
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=5,
                check=True,
            )
            return res.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""

    origin = run_git("remote", "get-url", "origin")
    repo = normalize_github_repo(origin) if origin else DEFAULT_REPO_URL
    branch = run_git("rev-parse", "--abbrev-ref", "HEAD")
    if not branch or branch == "HEAD":
        branch = "main"
    return repo, branch


NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{1,46}[a-z0-9]$")
NAME_RULES = (
    "3-48 chars; lowercase letters (a-z), digits (0-9), and hyphens (-) only; "
    "must start and end with a letter or digit; unique on Turso & Render"
)


def validate_name(raw: str) -> str:
    name = raw.strip()
    if not NAME_PATTERN.fullmatch(name):
        raise DeployError(f"Invalid board/service name: {NAME_RULES}.")
    return name


def slugify_name(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", raw.strip().lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)
    if len(slug) < 3 or len(slug) > 48:
        raise DeployError("Board/service name must contain 3–48 letters, digits, or hyphens.")
    return slug


def http_json(
    method: str,
    url: str,
    token: str,
    body: dict | None = None,
    urlopen=None,
    timeout: float = 30.0,
):
    opener = urlopen or urllib.request.urlopen
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "group22-deploy-cloud/1.0",
    }
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with opener(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace").strip()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw_err = exc.read().decode("utf-8", errors="replace").strip()
        detail = raw_err
        try:
            parsed = json.loads(raw_err)
            detail = parsed.get("message") or parsed.get("error") or raw_err
        except (ValueError, AttributeError):
            pass
        path = urllib.parse.urlparse(url).path
        raise DeployError(f"{method} {path} failed (HTTP {exc.code}): {detail or exc.reason}") from None
    except urllib.error.URLError as exc:
        path = urllib.parse.urlparse(url).path
        raise DeployError(f"{method} {path} network error: {exc.reason}") from None


# ---------- Turso Platform API ----------

def turso_resolve_org(token: str, preferred_org: str | None = None, urlopen=None) -> str:
    if preferred_org and preferred_org.strip():
        return preferred_org.strip()
    data = http_json("GET", f"{TURSO_API_BASE}/organizations", token, urlopen=urlopen)
    orgs = data if isinstance(data, list) else data.get("organizations", [])
    if not orgs:
        raise DeployError("No Turso organizations found for this API token.")
    slug = orgs[0].get("slug")
    if not slug:
        raise DeployError("Turso returned an organization without a slug.")
    return slug


def turso_ensure_group(
    token: str,
    org: str,
    preferred_group: str | None = None,
    location: str = "nrt",
    urlopen=None,
) -> str:
    url = f"{TURSO_API_BASE}/organizations/{urllib.parse.quote(org)}/groups"
    data = http_json("GET", url, token, urlopen=urlopen)
    groups = data.get("groups", []) if isinstance(data, dict) else []
    names = [g.get("name") for g in groups if g.get("name")]

    if preferred_group:
        if preferred_group in names:
            return preferred_group
        http_json("POST", url, token, body={"name": preferred_group, "location": location}, urlopen=urlopen)
        return preferred_group

    if "default" in names:
        return "default"
    if names:
        return names[0]

    http_json("POST", url, token, body={"name": "default", "location": location}, urlopen=urlopen)
    return "default"


def turso_create_database(
    token: str,
    org: str,
    db_name: str,
    group: str,
    urlopen=None,
) -> tuple[str, str]:
    url = f"{TURSO_API_BASE}/organizations/{urllib.parse.quote(org)}/databases"
    data = http_json("POST", url, token, body={"name": db_name, "group": group}, urlopen=urlopen)
    db = data.get("database", data) if isinstance(data, dict) else {}
    name = db.get("Name") or db.get("name") or db_name
    hostname = db.get("Hostname") or db.get("hostname")
    if not hostname:
        raise DeployError("Turso created the database but did not return its hostname.")
    return name, f"libsql://{hostname}"


def turso_create_db_token(
    token: str,
    org: str,
    db_name: str,
    urlopen=None,
) -> str:
    url = (
        f"{TURSO_API_BASE}/organizations/{urllib.parse.quote(org)}"
        f"/databases/{urllib.parse.quote(db_name)}/auth/tokens?expiration=never&authorization=full-access"
    )
    data = http_json("POST", url, token, urlopen=urlopen)
    jwt = data.get("jwt") if isinstance(data, dict) else None
    if not jwt:
        raise DeployError("Turso did not return a database auth token.")
    return jwt


def seed_turso_demo(turso_url: str, turso_token: str):
    backend_dir = str(REPO_ROOT / "backend")
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)
    import db as db_mod
    import seed_demo

    target = db_mod.TursoTarget(db_mod.normalize_turso_url(turso_url), turso_token)
    seed_demo.build(target)


# ---------- Render REST API ----------

def render_resolve_owner(token: str, preferred_owner: str | None = None, urlopen=None) -> str:
    if preferred_owner and preferred_owner.strip().startswith(("usr-", "tea-")):
        return preferred_owner.strip()
    data = http_json("GET", f"{RENDER_API_BASE}/owners?limit=20", token, urlopen=urlopen)
    items = data if isinstance(data, list) else data.get("owners", [])
    owners = [item.get("owner", item) for item in items if isinstance(item, dict)]
    if not owners:
        raise DeployError("No Render workspaces/owners found for this API key.")
    if preferred_owner:
        for owner in owners:
            if owner.get("id") == preferred_owner or (owner.get("name") or "").lower() == preferred_owner.lower():
                return owner["id"]
        raise DeployError(f"Render owner {preferred_owner!r} not found.")
    owner_id = owners[0].get("id")
    if not owner_id:
        raise DeployError("Render returned an owner without an id.")
    return owner_id


def render_create_web_service(
    token: str,
    owner_id: str,
    name: str,
    repo: str,
    branch: str,
    region: str,
    env_vars: dict[str, str],
    urlopen=None,
) -> tuple[str, str, str | None]:
    def make_payload(runtime_key: str) -> dict:
        return {
            "type": "web_service",
            "name": name,
            "ownerId": owner_id,
            "repo": repo,
            "branch": branch,
            "autoDeploy": "yes",
            "serviceDetails": {
                runtime_key: "docker",
                "plan": "free",
                "region": region,
                "healthCheckPath": "/api/health",
                "envSpecificDetails": {
                    "dockerfilePath": "./Dockerfile",
                    "dockerContext": ".",
                },
            },
            "envVars": [{"key": k, "value": v} for k, v in env_vars.items()],
        }

    url = f"{RENDER_API_BASE}/services"
    try:
        data = http_json("POST", url, token, body=make_payload("runtime"), urlopen=urlopen)
    except DeployError as exc:
        if "HTTP 400" in str(exc) and ("runtime" in str(exc).lower() or "env" in str(exc).lower()):
            data = http_json("POST", url, token, body=make_payload("env"), urlopen=urlopen)
        else:
            raise

    svc = data.get("service", data) if isinstance(data, dict) else {}
    service_id = svc.get("id")
    if not service_id:
        raise DeployError("Render created the service but did not return its service id.")
    details = svc.get("serviceDetails") or {}
    service_url = details.get("url") or f"https://{name}.onrender.com"
    deploy_id = data.get("deployId") if isinstance(data, dict) else None
    return service_id, service_url.rstrip("/"), deploy_id


def render_wait_for_live(
    token: str,
    service_id: str,
    deploy_id: str | None = None,
    timeout_seconds: int = 720,
    poll_interval: int = 10,
    sleep=None,
    urlopen=None,
    on_status=None,
) -> str:
    sleep_fn = sleep or time.sleep
    deadline = time.monotonic() + timeout_seconds
    last_status = None

    while True:
        if deploy_id:
            url = f"{RENDER_API_BASE}/services/{urllib.parse.quote(service_id)}/deploys/{urllib.parse.quote(deploy_id)}"
            data = http_json("GET", url, token, urlopen=urlopen)
            deploy = data.get("deploy", data) if isinstance(data, dict) else {}
        else:
            url = f"{RENDER_API_BASE}/services/{urllib.parse.quote(service_id)}/deploys?limit=1"
            data = http_json("GET", url, token, urlopen=urlopen)
            items = data if isinstance(data, list) else data.get("deploys", [])
            first = items[0] if items else {}
            deploy = first.get("deploy", first) if isinstance(first, dict) else {}

        status = (deploy.get("status") or "unknown").lower()
        if status != last_status:
            last_status = status
            if on_status:
                on_status(status)

        if status == "live":
            return "live"
        if status in TERMINAL_FAIL_STATUSES:
            raise DeployError(f"Render deploy ended with status {status!r}. Check logs in the Render dashboard.")
        if time.monotonic() >= deadline:
            raise DeployError(
                f"Timed out waiting for Render deploy (last status: {status}). Check the Render dashboard."
            )
        sleep_fn(poll_interval)


# ---------- CLI ----------

def _prompt_value(label: str, env_name: str, cli_value: str | None = None) -> str:
    if cli_value is not None and cli_value.strip():
        return cli_value.strip()
    from_env = os.environ.get(env_name, "").strip()
    if from_env:
        return from_env
    value = input(f"{label}: ").strip()
    if not value:
        raise DeployError(f"{label} is required.")
    return value


def _prompt_name(cli_value: str | None = None) -> str:
    if cli_value is not None and cli_value.strip():
        return validate_name(cli_value)
    print(f"\nBoard / service name rules: {NAME_RULES}.")
    while True:
        raw = input("Board / service name (e.g. lab-board-1): ")
        try:
            return validate_name(raw)
        except DeployError as exc:
            print(f"  {exc}")


def parse_args(argv=None):
    default_repo, default_branch = detect_git_defaults()
    parser = argparse.ArgumentParser(
        description="Provision a Turso cloud database and Render Free Docker web service in one step."
    )
    parser.add_argument(
        "--name",
        help="Board / service / Turso database name (3-48 chars: lowercase a-z, 0-9, hyphens '-', start/end alphanumeric)",
    )
    parser.add_argument("--passcode", help="Shared team BOARD_PASSCODE")
    parser.add_argument("--repo", default=default_repo, help=f"Public GitHub repo URL (default: {default_repo})")
    parser.add_argument("--branch", default=default_branch, help=f"Git branch to deploy (default: {default_branch})")
    parser.add_argument("--turso-org", help="Turso organization slug (default: first org on token)")
    parser.add_argument("--turso-group", help="Turso database group (default: 'default' or first group)")
    parser.add_argument("--turso-location", default="nrt", help="Turso group location if created (default: nrt)")
    parser.add_argument("--render-owner", help="Render owner/workspace ID or name (default: first owner)")
    parser.add_argument("--render-region", default="singapore", help="Render region (default: singapore)")
    parser.add_argument("--seed-demo", action="store_true", help="Pre-populate the LeRobot demo board in Turso")
    parser.add_argument("--no-wait", action="store_true", help="Do not wait for Render build to finish")
    parser.add_argument(
        "--open-token-pages",
        action="store_true",
        help="Open the Turso and Render token pages in your browser before prompting",
    )
    return parser.parse_args(argv)


def _print_token_guidelines():
    print("You only need two API tokens (no credit card, no AI keys needed, and no expiration field on either modal;")
    print("delete/revoke both tokens in the dashboards after deploy finishes):")
    print(f"\n  1. Turso Platform API token : {TURSO_TOKENS_PAGE}  (Settings -> API Tokens -> Create Token)")
    print("       - Name             : any label (e.g. deploy-script)")
    print("       - Group (optional) : All groups (organization-scoped)")
    print(f"\n  2. Render API key           : {RENDER_KEYS_PAGE}")
    print("     (top-right Account menu -> Account settings -> API Keys -> Create API key -> enter API key name -> Continue -> select workspace)")
    print("     Leave all other toggles OFF (Workflows, Sandboxes, Shared filesystems, Monitoring, Postgres, Key Value,")
    print("     Projects, Environment groups, Blueprints, Audit logs); enable ONLY these 3 (or click 'All' if revoking right after):")
    print("       - Services   -> ON:")
    print("           * Web and private services, static sites, background workers, and cron jobs : change to Read & write")
    print("           * Environment variables and secret files                                      : change to Write")
    print("       - Deploys    -> ON (skip if using --no-wait):")
    print("           * Deployment information                                                      : keep default Read")
    print("           * Run deployments                                                             : keep default —")
    print("       - Workspaces -> ON (skip if passing --render-owner ID):")
    print("           * Members, notifications, webhooks, and log and metric streams                : keep default Read\n")


def main(argv=None) -> int:
    args = parse_args(argv)
    print("=== Group 22 One-Step Cloud Deploy (Turso + Render Free Tier) ===")
    _print_token_guidelines()
    if args.open_token_pages:
        webbrowser.open(TURSO_TOKENS_PAGE)
        webbrowser.open(RENDER_KEYS_PAGE)

    try:
        turso_token = _prompt_value("Turso Platform API token", "TURSO_API_TOKEN")
        render_key = _prompt_value("Render API key", "RENDER_API_KEY")
        service_name = _prompt_name(cli_value=args.name)
        passcode = _prompt_value("Shared team passcode (BOARD_PASSCODE)", "BOARD_PASSCODE", args.passcode)
        repo_url = normalize_github_repo(args.repo)

        print("\n[1/4] Resolving Turso organization and group...")
        org = turso_resolve_org(turso_token, preferred_org=args.turso_org)
        group = turso_ensure_group(
            turso_token, org, preferred_group=args.turso_group, location=args.turso_location
        )

        print(f"[2/4] Creating Turso database '{service_name}' in org '{org}' (group '{group}')...")
        db_name, turso_url = turso_create_database(turso_token, org, service_name, group)
        turso_db_jwt = turso_create_db_token(turso_token, org, db_name)
        if args.seed_demo:
            print("      Seeding LeRobot demo board into Turso...")
            seed_turso_demo(turso_url, turso_db_jwt)

        print(f"[3/4] Creating Render Free Docker Web Service '{service_name}' ({repo_url} @ {args.branch})...")
        owner_id = render_resolve_owner(render_key, preferred_owner=args.render_owner)
        service_id, live_url, deploy_id = render_create_web_service(
            render_key,
            owner_id=owner_id,
            name=service_name,
            repo=repo_url,
            branch=args.branch,
            region=args.render_region,
            env_vars={
                "TURSO_DATABASE_URL": turso_url,
                "TURSO_AUTH_TOKEN": turso_db_jwt,
                "BOARD_PASSCODE": passcode,
            },
        )

        if args.no_wait:
            print(f"\nDeployment triggered! Service ID: {service_id}")
            print(f"Permanent URL (once build finishes): {live_url}")
            return 0

        print("[4/4] Waiting for Render Docker build and health check (typically 2-4 min)...")
        render_wait_for_live(
            render_key,
            service_id=service_id,
            deploy_id=deploy_id,
            on_status=lambda s: print(f"      Render status: {s}"),
        )
        print("\n=== Deployment Live! ===")
        print(f"Permanent sharable URL : {live_url}")
        print("Next step: open that URL, enter your BOARD_PASSCODE, and open 'AI settings' in the")
        print("AI Assistant panel to pick your free model and paste an API key (saved in Turso).")
        return 0
    except (DeployError, KeyboardInterrupt) as exc:
        print(f"\nError: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
