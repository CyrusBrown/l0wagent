"""Tests for the batch feature release:
- #14 Loop & stall detector (with Advanced tunables) + 1-line hook budget/time footer
- #13 Zero-cost scheduled reminders (`assistant remind`)
- #17 Claude Code PreCompact / SessionStart(compact) hook + `/api/agent/compact-context`
- #85 Capability sheet (`assistant can` / `/api/agent/can`)
- #21 Per-thread auto-reply (`off` / `until` / `on`)
- #64 Brief & prompt inspector (`RunDetail.brief_text`, `system_text`)
- #20 Project-aware briefs (`projects/<slug>.md` auto-included)
- #7 Job `--wake-when-done`, wakeup `--if script`, and dead-job detection in "Since your last run"
- Duplicate-note detector in `assistant memory save`
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from l0w_control.api import agent as agent_api
from l0w_control.api import schemas as s
from l0w_control.app import create_app
from l0w_control.auth import iso
from l0w_control.backends.sqlite import SqliteBackend
from l0w_control.config import ADVANCED, SPECS, Env

from .stack import REPO

sys.path.insert(0, str(REPO / "agent" / "runner"))
import runner  # noqa: E402

PW = "correct horse battery"
AGENT = {"X-Agent-Token": "agent-secret"}
CLI = REPO / "agent" / "bin" / "assistant"
HOOK = REPO / "agent" / "bin" / "assistant-hook"


@pytest.fixture
def env_be(tmp_path, monkeypatch):
    ws = tmp_path / "workspace"
    work = tmp_path / "work"
    ws.mkdir()
    work.mkdir()
    monkeypatch.setenv("L0W_SCHEDULER", "0")
    monkeypatch.setenv("L0W_WORKSPACE_DIR", str(ws))
    monkeypatch.setenv("L0W_WORK_DIR", str(work))
    env = Env(data_dir=tmp_path / "data", agent_token="agent-secret", sandbox_subnet="10.255.255.0/24",
              runner_url="http://127.0.0.1:9", egress_url="http://127.0.0.1:9", agent_home=tmp_path / "agent-home")
    be = SqliteBackend(env=env)
    be.setup_owner(s.SetupOwnerRequest(username="mara", password=PW, timezone="UTC"))
    return ws, work, be


def add_run(be: SqliteBackend, **kw) -> int:
    now = datetime.now(UTC)
    row = {"kind": "wakeup", "why": "planned", "provider": "claude-subscription", "tier": "sonnet/medium", "budget": 20.0,
           "used": 0.0, "status": "running", "started_at": iso(now - timedelta(minutes=20)), "bucket": "allowance",
           "deadline": iso(now + timedelta(minutes=40))} | kw
    cols = ",".join(row)
    return be.db.ex(f"INSERT INTO runs({cols}) VALUES({','.join('?' * len(row))})", tuple(row.values()))


# ── #14 Loop & stall detector + Advanced tunables + 1-line hook footer ─────
def test_loop_detector_advanced_settings_and_alerts(env_be, monkeypatch):
    _, _, be = env_be
    for key in ("LOOP_DETECT_ON", "LOOP_REPEAT_COUNT", "LOOP_WINDOW_TOOLS", "LOOP_CONSECUTIVE_ERRORS",
                "LOOP_OUTPUT_WARN_CHARS", "LOOP_BUDGET_NO_CLAIM_PCT", "LOOP_COOLDOWN_MINUTES", "LOOP_NOTIFY_REVIEWER",
                "WRAPUP_WARN_PCT", "WRAPUP_WARN_MINUTES", "JOB_WAKE_PTS", "JOB_WAKE_LIMIT_PER_DAY"):
        assert key in SPECS and key in ADVANCED

    t0 = datetime(2027, 4, 1, 10, 0, tzinfo=UTC)
    now = {"t": t0}
    monkeypatch.setattr(agent_api, "utcnow", lambda: now["t"])
    agent_api._loop_nudged.clear()
    agent_api._wrapup_warned.clear()
    agent_api._note_nudged.clear()

    rid = add_run(be, budget=20.0, used=12.0, started_at=iso(t0 - timedelta(minutes=10)), deadline=iso(t0 + timedelta(minutes=30)))

    # 1) Repeated identical tool call (4x) + consecutive errors (4x)
    for _ in range(4):
        be.db.ex("INSERT INTO timeline_items(run_id, at, kind, simple, text, data_json) VALUES(?, ?, 'tool', 0, ?, ?)",
                 (rid, iso(t0), "$ pytest tests/test_bad.py", json.dumps({"name": "bash", "is_error": True})))
    # 2) Oversized run_event
    sid = be.db.ex("INSERT INTO run_sessions(run_id, runtime, session_id, log_path, started_at) VALUES(?, 'opencode', 's1', 'x', ?)", (rid, iso(t0)))
    be.db.ex("INSERT INTO run_events(run_id, session_id, at, raw_json) VALUES(?,?,?,?)", (rid, sid, iso(t0), "x" * 16000))

    alert = agent_api._loop_warning(be, rid)
    assert alert is not None
    assert "Loop alert:" in alert
    assert "Stall alert:" in alert
    assert "Context alert:" in alert
    assert "Progress alert:" in alert

    # Cooldown suppresses immediate repeat of same alerts.
    assert agent_api._loop_warning(be, rid) is None

    # Hook endpoint appends 1-line budget/time footer when text is non-empty.
    be.db.ex("INSERT INTO agent_notifications(run_id, body, created_at) VALUES(NULL, 'Hello future self', ?)", (iso(t0),))
    c = TestClient(create_app(be))
    body = c.get("/api/agent/inbox?hook=true", headers=AGENT).json()["text"]
    assert "Hello future self" in body
    assert f"[run #{rid}: 12.0/20 pts · 30 min left]" in body
    agent_api._note_nudged.clear()
    agent_api._loop_nudged.clear()
    agent_api._wrapup_warned.clear()


# ── #13 Zero-cost scheduled reminders ──────────────────────────────────────
def test_zero_cost_reminders_create_list_deliver_and_cancel(env_be):
    _, _, be = env_be
    c = TestClient(create_app(be))
    tid = be.db.ex("INSERT INTO threads(title, status, created_by, created_at, updated_at) VALUES('Domain', 'open', 'owner', ?, ?)", (be.db.now(), be.db.now()))

    t_due = datetime.now(UTC) + timedelta(minutes=5)
    t_later = datetime.now(UTC) + timedelta(hours=2)
    r1 = c.post("/api/agent/reminders", json={"at": iso(t_due), "text": "Renew l0w.run domain", "thread": tid}, headers=AGENT)
    assert r1.status_code == 200, r1.text
    r2 = c.post("/api/agent/reminders", json={"at": iso(t_later), "text": "Water the ferns"}, headers=AGENT)
    assert r2.status_code == 200, r2.text

    listed = c.get("/api/agent/reminders", headers=AGENT).json()
    assert len(listed) == 2

    # Cancel r2.
    assert c.delete(f"/api/agent/reminders/{r2.json()['id']}", headers=AGENT).status_code == 200
    assert len(c.get("/api/agent/reminders", headers=AGENT).json()) == 1

    # Deliver r1 at due time with zero runs started.
    be.scheduler.fire_reminders(t_due + timedelta(seconds=10))
    msgs = be.db.q("SELECT body, sender FROM messages WHERE thread_id=?", (tid,))
    assert len(msgs) == 1 and msgs[0]["body"] == "**Reminder:** Renew l0w.run domain"
    assert c.get("/api/agent/reminders", headers=AGENT).json() == []


# ── #17 PreCompact / SessionStart(compact) hooks + compact-context ─────────
def test_precompact_settings_and_compact_context(env_be):
    _, _, be = env_be
    settings = json.loads((REPO / "agent" / "runner" / "claude-settings.json").read_text())
    assert "PreCompact" in settings["hooks"] and "SessionStart" in settings["hooks"]
    assert settings["hooks"]["SessionStart"][0]["matcher"] == "compact"

    rid = add_run(be, budget=30.0, used=11.5, now_sentence="Indexing docs")
    tid = be.db.ex("INSERT INTO threads(title, status, created_by, created_at, updated_at) VALUES('Search', 'open', 'owner', ?, ?)", (be.db.now(), be.db.now()))
    be.db.ex("INSERT INTO claims(run_id, thread_id, plan, status, created_at, updated_at) VALUES(?,?, 'Build FTS', 'in_progress', ?, ?)",
             (rid, tid, be.db.now(), be.db.now()))

    c = TestClient(create_app(be))
    txt = c.get("/api/agent/compact-context", headers=AGENT).json()["text"]
    assert "/workspace/NOW.md" in txt and f"Active run #{rid}" in txt and "11.5/30 pts" in txt and "Build FTS" in txt

    # Hook falls back cleanly when control is unreachable.
    res = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"hook_event_name": "PreCompact"}),
                         capture_output=True, text=True, env={"CONTROL_URL": "http://127.0.0.1:1", "AGENT_API_TOKEN": "x", "PATH": "/usr/bin:/bin"})
    assert res.returncode == 0
    assert "/workspace" in json.loads(res.stdout)["systemMessage"]


# ── #85 Capability sheet (`assistant can`) ─────────────────────────────────
def test_capability_sheet_lists_secrets_mcp_limits(env_be):
    _, _, be = env_be
    be.vault.set("MY_API_KEY", "secret_value_12345678", "Example service")
    rid = add_run(be, budget=25.0, used=3.0)
    c = TestClient(create_app(be))
    txt = c.get("/api/agent/can", headers=AGENT).json()["text"]
    assert f"Run #{rid}" in txt
    assert "MY_API_KEY" in txt and "secret_value_12345678" not in txt
    assert "## Budget & limits" in txt and "## Brokered MCP integrations" in txt


# ── #21 Per-thread auto-reply ──────────────────────────────────────────────
def test_thread_auto_reply_patch_and_trigger(env_be):
    _, _, be = env_be
    t = be.conv.create_thread("Quick chat", None, "owner")
    assert t.auto_reply == "off" and t.auto_reply_until is None

    t1 = be.patch_thread(t.id, s.ThreadPatch(auto_reply="until", auto_reply_hours=1))
    assert t1.auto_reply == "until" and t1.auto_reply_until is not None

    t2 = be.patch_thread(t.id, s.ThreadPatch(auto_reply="on"))
    assert t2.auto_reply == "on" and t2.auto_reply_until is None

    triggered: list[int] = []
    be.reply_now = lambda tid: triggered.append(tid)  # type: ignore[method-assign]

    class FakeLoop:
        def is_running(self):
            return True

    be.loop = FakeLoop()  # type: ignore[assignment]
    be.post_message(t.id, s.MessageCreate(body="ping", idempotency_key=None))
    assert triggered == [t.id]

    # Turning off stops auto-trigger.
    be.patch_thread(t.id, s.ThreadPatch(auto_reply="off"))
    be.post_message(t.id, s.MessageCreate(body="ping 2", idempotency_key=None))
    assert triggered == [t.id]


# ── #64 Brief inspector + #20 Project-aware briefs + Dead-job detection ────
def test_brief_inspector_project_context_and_dead_jobs(env_be):
    ws, work, be = env_be
    (ws / "projects").mkdir()
    (ws / "projects" / "solar.md").write_text("# Solar\n\nInverter runs Modbus TCP on 192.168.1.40.\n")
    be.conv.create_project("Solar", "solar", "Solar array monitoring", "owner")
    tid = be.conv.create_thread("Inverter", "solar", "owner").id

    # Previous run + a dead background job with a log file.
    prev = add_run(be, status="done", ended_at=iso(datetime.now(UTC) - timedelta(minutes=10)), started_at=iso(datetime.now(UTC) - timedelta(minutes=40)))
    log_file = work / "train.log"
    log_file.write_text("epoch 1 ok\nCUDA out of memory\n")
    job = be.jobs_.start(prev, "Train model", 999999, "/work/train.log", 60, False, wake_when_done=False)
    be.jobs_.mark_lost(set())  # pid 999999 not alive -> marked lost

    # Claim on solar thread so new run gets solar.md automatically.
    be.db.ex("INSERT INTO claims(run_id, thread_id, plan, status, created_at, updated_at) VALUES(?,?, 'Check inverter', 'in_progress', ?, ?)",
             (prev, tid, be.db.now(), be.db.now()))

    rid = add_run(be, status="running")
    brief, system = be.runs_mgr._prompt(rid)
    assert "## Active project context" in brief and "Modbus TCP on 192.168.1.40" in brief
    assert f"job #{job.id}" in brief and "CUDA out of memory" in brief

    # #64 RunDetail exposes redacted brief_text and system_text.
    detail = be.run(rid)
    assert detail.brief_text == brief and detail.system_text == system


# ── #7 Job --wake-when-done & wakeup --if check_script ─────────────────────
def test_job_wake_when_done_and_wakeup_check_script(env_be):
    ws, _, be = env_be
    # Job with wake_when_done schedules a control wakeup when marked done.
    be.budgets.add_api_provider("sk-go-test-0123456789abcdefghij", None, "opencode-go")
    roles = [r.model_copy(update={"provider": "opencode-go", "tier": "opencode-go/glm-5.3/medium"}) if r.role == "worker" else r
             for r in be.budgets.roles()]
    be.budgets.set_roles(roles)

    j = be.jobs_.start(None, "Nightly export", None, None, 30, False, wake_when_done=True)
    assert j.wake_when_done is True
    be.jobs_.update(j.id, None, "done", "exported 42 rows")
    w = be.db.q1("SELECT * FROM wakeups WHERE reason LIKE ? AND status='planned'", (f"Job #{j.id}%",))
    assert w is not None and w["created_by"] == "control"

    # Wakeup --if script: runner /check executes script inside workspace; non-zero skips wakeup!
    (ws / "tools").mkdir()
    chk = ws / "tools" / "check.sh"
    chk.write_text("#!/bin/bash\nexit 1\n")
    old_ws = runner.WORKSPACE
    runner.WORKSPACE = ws
    try:
        runner.TOKEN = "tok"
        rc = TestClient(runner.app)
        res = rc.post("/check", json={"script": "tools/check.sh"}, headers={"X-Runner-Token": "tok"})
        assert res.status_code == 200 and res.json()["ok"] is False and res.json()["returncode"] == 1
        assert rc.post("/check", json={"script": "../etc/passwd"}, headers={"X-Runner-Token": "tok"}).status_code == 400
    finally:
        runner.WORKSPACE = old_ws

    # Scheduler skips wakeup when check script returns ok=False.
    async def fake_check(script, timeout=60):
        return {"ok": False, "returncode": 1, "output": "no new data"}

    be.runs_mgr.runner.check = fake_check  # type: ignore[method-assign]
    wid = be.scheduler._insert("opencode-go", datetime.now(UTC) - timedelta(minutes=1), 10.0, "opencode-go/glm-5.3/medium",
                               "Conditional check", "planned", "assistant", check_script="tools/check.sh")
    asyncio.run(be.scheduler._start(be.db.q1("SELECT * FROM wakeups WHERE id=?", (wid,)), datetime.now(UTC)))
    after = be.db.q1("SELECT status, status_reason FROM wakeups WHERE id=?", (wid,))
    assert after["status"] == "skipped" and "no new data" in (after["status_reason"] or "")


# ── Duplicate-note detector in `assistant memory save` ─────────────────────
def test_memory_save_flags_similar_existing_notes(tmp_path: Path):
    ws = tmp_path / "workspace"
    ws.mkdir()
    env = {**os.environ, "WORKSPACE": str(ws)}

    r1 = subprocess.run([sys.executable, str(CLI), "memory", "save", "server-backups",
                         "--summary", "Restic nightly server backups to Backblaze",
                         "Restic runs at 03:00 daily to Backblaze bucket."], capture_output=True, text=True, env=env)
    assert r1.returncode == 0, r1.stderr
    assert "related existing notes" not in r1.stdout

    r2 = subprocess.run([sys.executable, str(CLI), "memory", "save", "backblaze-restic",
                         "--summary", "Backblaze restic retention policy",
                         "Keep 14 daily restic backups in Backblaze."], capture_output=True, text=True, env=env)
    assert r2.returncode == 0, r2.stderr
    assert "related existing notes found (server-backups.md)" in r2.stdout
