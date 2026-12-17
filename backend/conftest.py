"""Shared test setup: never let a test reach a real AI provider."""
import pytest

import ai_suggest


@pytest.fixture(autouse=True)
def no_real_env_file(monkeypatch, tmp_path):
    """The AI settings dialog writes backend/.env. Point every app at a temp file
    instead, so no test can read or overwrite the developer's real keys."""
    import app

    monkeypatch.setattr(app, "LOCAL_ENV_PATH", tmp_path / "test.env")


@pytest.fixture(autouse=True)
def fixed_booking_clock(monkeypatch):
    """Booking rules refuse times before now. Tests book fixed dates in Nov-Dec
    2026, so the rules see a fixed "now" before them; tests about the past
    patch gpu.current_time themselves."""
    from datetime import datetime

    import gpu

    monkeypatch.setattr(gpu, "current_time", lambda: datetime(2026, 11, 1, 8, 0))


@pytest.fixture(autouse=True)
def no_real_login(monkeypatch, tmp_path):
    """Ignore the password set on this machine; test_auth.py sets its own."""
    import auth

    monkeypatch.setattr(auth, "AUTH_PATH", tmp_path / "no_auth.json")
    monkeypatch.delenv("BOARD_REQUIRE_LOGIN", raising=False)


@pytest.fixture(autouse=True)
def no_ai_keys(monkeypatch):
    """The app reads AI settings only from the env file (a temp file in tests, see
    no_real_env_file), never from os.environ. Drop the provider keys anyway, so a
    key set in the developer's shell can't reach a test even if that changes."""
    for provider in ai_suggest.PROVIDERS.values():
        monkeypatch.delenv(provider.key_env, raising=False)
        if provider.model_env:
            monkeypatch.delenv(provider.model_env, raising=False)
    monkeypatch.delenv(ai_suggest.PROVIDER_ENV, raising=False)
    # No automatic backfill of AI estimates at app start-up; tests that want it ask for it.
    monkeypatch.setenv("BOARD_ESTIMATE_BACKLOG", "0")
    # No nvidia-smi calls: results must not depend on the developer's GPU.
    monkeypatch.setenv("BOARD_LOCAL_GPUS", "0")
