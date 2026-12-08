"""Tests for run stop → force stop escalation and agy OAuth token detection."""

from __future__ import annotations

import asyncio
from datetime import timedelta

from fastapi.testclient import TestClient

from l0w_control.app import create_app
from l0w_control.auth import iso, utcnow
from l0w_control.backends.sqlite import SqliteBackend
from l0w_control.budgets import has_google_token
from l0w_control.config import Env
from l0w_control.runs.endings import ending


class FakeRunner:
    def __init__(self, stopping: bool = True):
        self.stops: list[tuple[str, bool]] = []
        self.stopping = stopping

    async def stop(self, sid: str, force: bool = False) -> dict:
        self.stops.append((sid, force))
        return {"stopping": self.stopping}

    async def commit(self, message: str, since: str | None = None) -> dict:
        return {"status": "nothing to commit"}


class FakeEgress:
    def __init__(self):
        self.releases: list[tuple[str, str]] = []

    async def release(self, name: str, reason: str = "") -> dict:
        self.releases.append((name, reason))
        return {"ok": True}


def _env(tmp_path) -> Env:
    env = Env(data_dir=tmp_path / "data", runner_url="http://127.0.0.1:9", egress_url="http://127.0.0.1:9", agent_home=tmp_path / "agent-home")
    env.agent_home.mkdir(parents=True, exist_ok=True)
    return env


def _seed_running_run(be: SqliteBackend) -> int:
    now = iso(utcnow())
    deadline = iso(utcnow() + timedelta(minutes=30))
    rid = be.db.ex(
        "INSERT INTO runs(kind, why, status, started_at, deadline, provider, tier, budget, used) "
        "VALUES('wakeup', 'manual', 'running', ?, ?, 'claude-subscription', 'sonnet/medium', 20, 1.5)",
        (now, deadline),
    )
    be.db.ex(
        "INSERT INTO run_sessions(run_id, runner_session, session_id, runtime, log_path, state, started_at) VALUES(?, 'rs-1', 'rt-1', 'claude-code', '/tmp/rs-1.ndjson', 'running', ?)",
        (rid, now),
    )
    return rid


def test_stop_then_force_stop_escalates_and_revokes_egress(tmp_path):
    be = SqliteBackend(_env(tmp_path))
    fake_runner = FakeRunner()
    fake_egress = FakeEgress()
    be.runs_mgr.runner = fake_runner  # type: ignore[assignment]
    be.runs_mgr.egress = fake_egress  # type: ignore[assignment]
    rid = _seed_running_run(be)
    # Keep a dummy task entry so stop(force=True) exercises the live-session kill path without auto-finishing.
    be.runs_mgr.tasks[rid] = object()  # type: ignore[assignment]

    assert be.status().run_stopping is False

    # 1. Soft stop: sets stop_requested_at, signals SIGINT (force=False), flips status.run_stopping
    r1 = asyncio.run(be.runs_mgr.stop(rid, force=False))
    assert r1.stop_requested_at is not None
    assert be.status().run_stopping is True
    assert fake_runner.stops == [("rs-1", False)]
    assert fake_egress.releases == []

    # 2. Force stop: signals SIGKILL (force=True), revokes egress lease, logs timeline item
    r2 = asyncio.run(be.runs_mgr.stop(rid, force=True))
    assert r2.stop_requested_at is not None
    assert fake_runner.stops == [("rs-1", False), ("rs-1", True)]
    assert fake_egress.releases == [(f"run-{rid}", f"run #{rid} force-stopped")]
    items = [i.text for i in be.timeline(rid, "simple", None, None)]
    assert any("Stop requested" in t for t in items)
    assert any("Force stop requested" in t for t in items)

    # Finishing produces "Force-stopped by you."
    asyncio.run(be.runs_mgr._finish(rid, "exited", None))
    final = be.runs_mgr.run(rid)
    assert final.status == "stopped"
    assert final.ending == "Force-stopped by you."
    assert rid not in be.runs_mgr._force_stopped


def test_force_stop_api_route_and_direct_force_finishes_orphaned_run(tmp_path):
    be = SqliteBackend(_env(tmp_path))
    fake_runner = FakeRunner(stopping=False)
    fake_egress = FakeEgress()
    be.runs_mgr.runner = fake_runner  # type: ignore[assignment]
    be.runs_mgr.egress = fake_egress  # type: ignore[assignment]
    app = create_app(be)
    with TestClient(app) as client:
        assert client.post("/api/setup/owner", json={"username": "owner", "password": "correct-horse-battery", "timezone": "UTC"}).status_code == 200
        tok = client.post("/api/auth/login", json={"username": "owner", "password": "correct-horse-battery", "want": "device_token"}).json()["device_token"]
        h = {"Authorization": f"Bearer {tok}"}
        rid = _seed_running_run(be)
        # First soft stop via HTTP route
        res1 = client.post(f"/api/runs/{rid}/stop", headers=h)
        assert res1.status_code == 200
        assert res1.json()["stop_requested_at"] is not None
        assert client.get("/api/status", headers=h).json()["run_stopping"] is True
        assert fake_runner.stops[-1] == ("rs-1", False)

        # Second call with ?force=true; with no drive task and runner returning stopping=False, finishes cleanly
        res2 = client.post(f"/api/runs/{rid}/stop?force=true", headers=h)
        assert res2.status_code == 200
        body = res2.json()
        assert body["status"] == "stopped"
        assert body["ending"] == "Force-stopped by you."
        assert fake_runner.stops[-1] == ("rs-1", True)
        assert (f"run-{rid}", f"run #{rid} force-stopped") in fake_egress.releases


def test_has_google_token_accepts_antigravity_cli_and_legacy_paths(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    assert has_google_token(home) is False

    tok = home / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"
    tok.parent.mkdir(parents=True)
    tok.write_text("oauth-token")
    assert has_google_token(home) is True

    tok.unlink()
    assert has_google_token(home) is False

    legacy = home / ".gemini" / "jetski-standalone-oauth-token"
    legacy.write_text("legacy-token")
    assert has_google_token(home) is True


def test_force_stopped_ending_sentence():
    assert ending("stopped", "stopped", "force-stopped by you") == "Force-stopped by you."
    assert ending("stopped", "stopped", "stopped by you") == "Stopped by you."
