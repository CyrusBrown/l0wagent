"""Shared long-term memory across all providers: runtime config parity, memory bootstrap in
briefs, workspace FTS5 + multi-word search, `assistant memory` CLI, wrap-up warnings/check,
and weekly memory consolidation on monthly providers."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from l0w_control import tools as T
from l0w_control.api import agent as agent_api
from l0w_control.api import schemas as s
from l0w_control.app import create_app
from l0w_control.auth import iso
from l0w_control.backends.sqlite import SqliteBackend
from l0w_control.config import ADVANCED, SPECS, Env
from l0w_control.runs.manager import WRAPUP_MARK, Session

from .stack import REPO

sys.path.insert(0, str(REPO / "agent" / "runner"))
import runner  # noqa: E402

PW = "correct horse battery"
AGENT = {"X-Agent-Token": "agent-secret"}
CLI = REPO / "agent" / "bin" / "assistant"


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
    return ws, be


def add_run(be: SqliteBackend, **kw) -> int:
    now = datetime.now(UTC)
    row = {"kind": "wakeup", "why": "planned", "provider": "claude-subscription", "tier": "sonnet/medium", "budget": 20.0,
           "used": 0.0, "status": "running", "started_at": iso(now - timedelta(minutes=30)), "bucket": "allowance",
           "deadline": iso(now + timedelta(minutes=60))} | kw
    cols = ",".join(row)
    return be.db.ex(f"INSERT INTO runs({cols}) VALUES({','.join('?' * len(row))})", tuple(row.values()))


# ── 1. Runtime config parity ───────────────────────────────────────────────
def test_runtime_configs_share_assistant_md_and_disable_auto_memory(tmp_path: Path, monkeypatch):
    settings = json.loads((REPO / "agent" / "runner" / "claude-settings.json").read_text())
    assert settings.get("autoMemoryEnabled") is False
    assert (REPO / "agent" / "seed" / "ASSISTANT.md").is_file()
    assert not (REPO / "agent" / "seed" / "CLAUDE.md").exists()

    ws = tmp_path / "ws"
    ws.mkdir()
    manual = ws / "ASSISTANT.md"
    manual.write_text("# Shared Manual\n\nAlways store facts in /workspace/knowledge/.\n")
    (ws / "AGENTS.md").write_text("# Shadow attempt\n")
    sys_file = tmp_path / "system.md"
    sys_file.write_text("Core prompt")

    assert runner.workspace_manual(ws) == manual
    cfg = runner.opencode_config(sys_file, workspace=ws)
    assert cfg["instructions"] == [str(manual)]
    assert cfg["agent"]["l0w"]["prompt"] == "{file:" + str(sys_file) + "}"
    review = runner.opencode_config(sys_file, reviewer=True, workspace=ws)
    assert "instructions" not in review

    first = json.loads(runner.agy_prompt_line("Run brief", "Core prompt", resumed=False, manual_path=manual))
    assert "Core prompt" in first["message"]["content"]
    assert "Your manual (/workspace/ASSISTANT.md)" in first["message"]["content"]
    assert "Shared Manual" in first["message"]["content"]
    assert "Run brief" in first["message"]["content"]

    resumed = json.loads(runner.agy_prompt_line("Carry on", "Core prompt", resumed=True, manual_path=manual))
    assert resumed["message"]["content"] == "Carry on"

    # Legacy fallback: an unmigrated CLAUDE.md is still picked up, and seed_workspace migrates it cleanly.
    legacy_ws = tmp_path / "legacy"
    legacy_ws.mkdir()
    legacy_manual = legacy_ws / "CLAUDE.md"
    legacy_manual.write_text("# Legacy Manual\n")
    assert runner.workspace_manual(legacy_ws) == legacy_manual
    monkeypatch.setattr(runner, "WORKSPACE", legacy_ws)
    monkeypatch.setattr(runner, "SEED", tmp_path / "no-seed")
    runner.seed_workspace()
    assert not legacy_manual.exists()
    assert (legacy_ws / "ASSISTANT.md").read_text() == "# Legacy Manual\n"


def test_agy_reviewer_argv_and_chronological_tool_updates(env_be):
    _, be = env_be
    argv = runner.gemini_argv("gemini-4-carbon", "medium", reviewer=True)
    assert "--dangerously-skip-permissions" in argv
    assert "--mode" not in argv
    assert "--add-dir" in argv

    # AgyFilter emits tool on first RUNNING update, skips dupes, marks DONE _update_only so timeline stays chronological
    flt = runner.AgyFilter("gemini-4-neon")
    running1 = {"event": "step_update", "step_update": {"step_type": "tool", "state": "RUNNING", "step_index": 7,
                                                        "tool_info": {"name": "Bash", "parameters": {"command": "assistant reviewer ask hi"}}}}
    running2 = {"event": "step_update", "step_update": {"step_type": "tool", "state": "RUNNING", "step_index": 7,
                                                        "tool_info": {"name": "Bash", "parameters": {"command": "assistant reviewer ask hi"}}}}
    done = {"event": "step_update", "step_update": {"step_type": "tool", "state": "DONE", "step_index": 7,
                                                    "tool_info": {"name": "Bash", "parameters": {"command": "assistant reviewer ask hi"}, "output": "ok"}}}
    ev1 = flt.process(running1)
    assert ev1 is not None
    assert flt.process(running2) is None
    ev3 = flt.process(done)
    assert ev3 is not None and ev3["step_update"].get("_update_only") is True

    from l0w_control.runs.runtime import ADAPTERS
    ad = ADAPTERS["gemini-cli"]
    p1 = ad.parse(ev1)
    assert len(p1.items) == 1 and p1.items[0].kind == "tool" and p1.tool_results == []
    p3 = ad.parse(ev3)
    assert p3.items == [] and p3.tool_results == [("step_7", "ok", False)]

    # Empty reviewer reply must never emit a blank "Reviewer: " timeline row
    rid = add_run(be, reviewer_mode="gate")

    class EmptyReviewerRunner:
        async def consult(self, payload):
            return {"ok": True, "text": "", "session_id": "s1", "usage": {}, "messages": []}

    be.reviewer.runner = EmptyReviewerRunner()  # type: ignore[assignment]
    reply, mid = asyncio.run(be.reviewer.turn(rid, "check this", "ask"))
    assert reply is None and mid is None
    items = be.timeline(rid, "detailed", None, None)
    assert not any(i.text.strip() == "Reviewer:" for i in items)
    assert any(i.kind == "error" and "empty reply" in i.text for i in items)


def test_agy_preinvocation_hook_registration_and_payload(tmp_path: Path):
    hooks_file = tmp_path / "config" / "hooks.json"
    hooks_file.parent.mkdir(parents=True)
    hooks_file.write_text(json.dumps({"custom-hook": {"Stop": [{"command": "true"}]}}))
    runner.ensure_agy_hooks(hooks_file)
    cfg = json.loads(hooks_file.read_text())
    assert "custom-hook" in cfg
    assert cfg["l0w-delivery"]["PreInvocation"][0]["command"] == "/usr/local/bin/assistant-hook"

    # assistant-hook returns valid JSON ({}) on agy PreInvocation when control is unreachable (never breaks agy)
    hook_bin = REPO / "agent" / "bin" / "assistant-hook"
    r = subprocess.run(
        [sys.executable, str(hook_bin)],
        input=json.dumps({"hookEventName": "PreInvocation", "invocationNum": 2}),
        text=True, capture_output=True, check=False,
        env={**os.environ, "CONTROL_URL": "http://127.0.0.1:9", "AGENT_API_TOKEN": "tok", "TMPDIR": str(tmp_path)},
    )
    assert r.returncode == 0
    assert json.loads(r.stdout.strip()) == {}


def test_agy_live_per_step_usage_updates_budget_without_double_counting(env_be):
    _, be = env_be
    be.add_google_provider()
    rid = add_run(be, provider="google-ai-pro", tier="google-ai-pro/gemini-4-neon/high", budget=25.0)
    sid = be.db.ex(
        "INSERT INTO run_sessions(run_id, runner_session, session_id, runtime, log_path, state, started_at) "
        "VALUES(?, 'rs-agy', '', 'gemini-cli', '/tmp/rs-agy.ndjson', 'running', ?)",
        (rid, be.db.now()),
    )
    from l0w_control.runs.manager import Session
    sess = Session(sid, "rs-agy", 0, "", "gemini-cli")

    flt = runner.AgyFilter("gemini-4-neon")
    step1 = flt.process({
        "event": "step_update",
        "step_update": {
            "conversation_id": "conv-94", "step_index": 1, "state": "DONE", "step_type": "agent_response",
            "text_delta": "Working", "usage": {"input_tokens": 50_000, "output_tokens": 10_000, "cache_read_tokens": 200_000},
        },
    })
    step2 = flt.process({
        "event": "step_update",
        "step_update": {
            "conversation_id": "conv-94", "step_index": 2, "state": "DONE", "step_type": "agent_response",
            "text_delta": "Done", "usage": {"input_tokens": 50_000, "output_tokens": 10_000, "cache_read_tokens": 200_000},
        },
    })
    assert step1 is not None and step2 is not None
    be.runs_mgr._process(rid, sess, step1, 10)
    mid_used = be.runs_mgr.run(rid).used
    assert mid_used > 0  # budget updates live after step 1, before result arrives

    be.runs_mgr._process(rid, sess, step2, 10)
    after_steps_used = be.runs_mgr.run(rid).used
    assert after_steps_used > mid_used

    # Final result reconciles total without double-counting the per-step usage
    res = flt.process({
        "event": "result",
        "result": {
            "conversation_id": "conv-94", "status": "SUCCESS", "response": "Done", "num_turns": 2,
            "usage": {"input_tokens": 100_000, "output_tokens": 20_000, "cache_read_tokens": 400_000},
        },
    })
    assert res is not None and res["result"].get("_had_step_usage") is True
    be.runs_mgr._process(rid, sess, res, 10)
    final_used = be.runs_mgr.run(rid).used
    assert abs(final_used - after_steps_used) < 0.05
    row = be.db.q1("SELECT input_tokens, output_tokens, cache_read_tokens, cost_final FROM usage_ledger WHERE session_id=?", (sid,))
    assert row["input_tokens"] == 100_000 and row["output_tokens"] == 20_000 and row["cache_read_tokens"] == 400_000
    assert row["cost_final"] == 1


def test_opencode_plugin_declares_compaction_hook():
    src = (REPO / "agent" / "runner" / "opencode-plugin.js").read_text()
    assert "tool.execute.after" in src
    assert "experimental.session.compacting" in src
    assert "/workspace/NOW.md" in src and "/workspace/knowledge/INDEX.md" in src


# ── 2. Memory bootstrap in briefs ──────────────────────────────────────────
def test_memory_bootstrap_injected_into_wakeup_and_reply_briefs(env_be):
    ws, be = env_be
    (ws / "NOW.md").write_text("# Now\n\nFinishing the solar inverter log parser.\n")
    (ws / "knowledge").mkdir()
    (ws / "knowledge" / "user.md").write_text("# Owner\n\nPrefers concise bullet lists and metric units.\n")
    (ws / "knowledge" / "INDEX.md").write_text("# Knowledge index\n\n- `inverter.md`: Modbus register map. Last verified: 2026-12-01.\n")
    (ws / "projects").mkdir()
    (ws / "projects" / "solar.md").write_text("# Solar\n")
    (ws / "projects" / "README.md").write_text("# Projects\n")
    (ws / "decisions").mkdir()
    (ws / "decisions" / "0001-sqlite-wal.md").write_text("# Use WAL\n")

    # Secret inside NOW.md must be redacted before reaching the brief.
    be.vault.set("SOLAR_KEY", "sk_live_supersecretvalue123", "solar api")
    (ws / "NOW.md").write_text("# Now\n\nUsing sk_live_supersecretvalue123 on solar.\n")

    rid = add_run(be, kind="wakeup")
    brief, system = be.runs_mgr._prompt(rid)
    assert "## Your memory (from /workspace)" in brief
    assert "### NOW.md" in brief
    assert "[secret:SOLAR_KEY]" in brief and "sk_live_supersecretvalue123" not in brief
    assert "Prefers concise bullet lists" in brief
    assert "`inverter.md`: Modbus register map" in brief
    assert "`projects/solar.md`" in brief and "README.md" not in brief
    assert "`decisions/0001-sqlite-wal.md`" in brief
    assert "assistant memory save" in system

    # Reply-now gets the lighter snapshot (user + index, not NOW.md).
    tid = be.db.ex("INSERT INTO threads(title, status, created_by, created_at, updated_at) VALUES('Quick Q', 'open', 'owner', ?, ?)", (be.db.now(), be.db.now()))
    reply_id = add_run(be, kind="reply", bucket="reply", thread_id=tid, budget=6.0)
    rbrief, _ = be.runs_mgr._prompt(reply_id)
    assert "### knowledge/user.md" in rbrief and "### knowledge/INDEX.md" in rbrief
    assert "### NOW.md" not in rbrief


# ── 3. Workspace FTS5 + multi-word search (agent, owner, 1:1 chat) ─────────
def test_workspace_fts_and_multiword_search_and_redaction(env_be):
    ws, be = env_be
    (ws / "knowledge").mkdir()
    (ws / "knowledge" / "backups.md").write_text("# Server Backups\n\nNightly restic snapshots run at 03:00 to Backblaze.\n")
    (ws / "projects").mkdir()
    (ws / "projects" / "homelab.md").write_text("# Homelab\n\nTracks Docker compose stacks and UPS monitoring.\n")
    (ws / "binary.md").write_bytes(b"\x00\x01\x02not text")
    secret_target = ws.parent / "outside.md"
    secret_target.write_text("# Outside\n\nShould never be indexed via symlink.\n")
    (ws / "escape.md").symlink_to(secret_target)

    # Also add a thread message to verify multi-word non-contiguous search on SQLite too.
    tid = be.db.ex("INSERT INTO threads(title, status, created_by, created_at, updated_at) VALUES('Ops notes', 'open', 'owner', ?, ?)", (be.db.now(), be.db.now()))
    be.db.ex("INSERT INTO messages(thread_id, sender, body, created_at) VALUES(?, 'owner', ?, ?)",
             (tid, "Let's check the Backblaze retention policy for our nightly snapshots soon.", be.db.now()))

    changed = be.workspace_index.sync(force=True)
    assert changed == 2  # backups.md + homelab.md (skipped binary and symlink)

    c = TestClient(create_app(be))
    # Multi-word query in arbitrary order finds BOTH the workspace note and the thread message.
    res = c.get("/api/agent/search", params={"q": "Backblaze snapshots"}, headers=AGENT).json()
    kinds = {h["kind"] for h in res}
    assert {"file", "message"} <= kinds
    file_hit = next(h for h in res if h["kind"] == "file")
    assert file_hit["link"] == "l0wagent://file/workspace/knowledge/backups.md"
    assert "Server Backups" in file_hit["title"]

    # Symlink target must never appear.
    assert c.get("/api/agent/search", params={"q": "symlink"}, headers=AGENT).json() == []

    # Project filter matches projects/<slug>.md.
    proj_hits = be.search("UPS monitoring", kind="file", project="homelab", since=None)
    assert len(proj_hits) == 1 and proj_hits[0].project == "homelab"

    # 1:1 chat `search` tool uses the same backend search and recalls workspace memory.
    chat_res = json.loads(T.search(T.Ctx(be=be), {"query": "restic Backblaze"}))
    assert any(h["kind"] == "file" and h["link"].endswith("knowledge/backups.md") for h in chat_res)

    # Vault scrub removes secrets from indexed workspace_docs too.
    (ws / "knowledge" / "oops.md").write_text("# Oops\n\nLeaked token tok_secret_9876543210 here.\n")
    be.workspace_index.sync(force=True)
    assert len(be.search("tok_secret_9876543210", kind="file", project=None, since=None)) == 1
    be.vault.set("OOPS_TOKEN", "tok_secret_9876543210")
    assert be.search("tok_secret_9876543210", kind="file", project=None, since=None) == []
    assert len(be.search("[secret:OOPS_TOKEN]", kind="file", project=None, since=None)) == 1

    # Deleted file leaves the index on next sync.
    (ws / "knowledge" / "backups.md").unlink()
    be.workspace_index.sync(force=True)
    assert not any(h.link.endswith("backups.md") for h in be.search("restic", kind="file", project=None, since=None))


# ── 4. `assistant memory` CLI ──────────────────────────────────────────────
def test_assistant_memory_cli_save_append_list_read_search(tmp_path: Path):
    ws = tmp_path / "workspace"
    ws.mkdir()
    env = {**os.environ, "WORKSPACE": str(ws)}

    def run_cli(*args: str, stdin: str | None = None, ok: bool = True) -> subprocess.CompletedProcess:
        r = subprocess.run([sys.executable, str(CLI), *args], input=stdin, capture_output=True, text=True, env=env)
        if ok:
            assert r.returncode == 0, r.stderr
        return r

    # Save a new note.
    run_cli("memory", "save", "home-network", "--summary", "Router VLANs and static IPs", "--source", "thread #12",
            "Main subnet is 192.168.10.0/24; NAS is at .50.")
    note = ws / "knowledge" / "home-network.md"
    idx = ws / "knowledge" / "INDEX.md"
    assert note.is_file() and idx.is_file()
    assert "192.168.10.0/24" in note.read_text() and "thread #12" in note.read_text()
    assert "- `home-network.md`: Router VLANs and static IPs. Last verified:" in idx.read_text()

    # Append without --summary preserves existing index summary and refreshes date.
    run_cli("memory", "save", "home-network", "--append", "--status", "assumed", "-", stdin="IoT VLAN is likely 192.168.20.0/24.")
    assert "## Update (" in note.read_text() and "192.168.20.0/24" in note.read_text()
    assert "- `home-network.md`: Router VLANs and static IPs. Assumed (" in idx.read_text()

    # Read, list (including flagging unindexed files), and multi-word search.
    assert "NAS is at .50" in run_cli("memory", "read", "home-network").stdout
    (ws / "knowledge" / "orphan.md").write_text("# Orphan\n\nExtra solar calibration notes.\n")
    listed = run_cli("memory", "list").stdout
    assert "home-network.md" in listed and "Unindexed files" in listed and "orphan.md" in listed

    found = run_cli("memory", "search", "NAS subnet").stdout
    assert "knowledge/home-network.md:" in found
    assert "Nothing found" in run_cli("memory", "search", "nonexistent xyzzy").stdout

    # Bad slugs / traversal rejected.
    assert run_cli("memory", "save", "../escape", "--summary", "x", "bad", ok=False).returncode != 0
    assert run_cli("memory", "read", "INDEX", ok=False).returncode != 0


# ── 5. Wrap-up warnings and clean-end wrap-up check ────────────────────────
def test_wrapup_warnings_fire_once_on_budget_and_deadline(env_be, monkeypatch):
    _, be = env_be
    t0 = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)
    now = {"t": t0}
    monkeypatch.setattr(agent_api, "utcnow", lambda: now["t"])
    agent_api._wrapup_warned.clear()

    rid = add_run(be, budget=20.0, used=10.0, started_at=iso(t0), deadline=iso(t0 + timedelta(minutes=60)))
    assert agent_api._wrapup_warning(be, rid) is None

    # Crossing 80% budget triggers budget warning once.
    be.db.ex("UPDATE runs SET used=16.5 WHERE id=?", (rid,))
    w1 = agent_api._wrapup_warning(be, rid)
    assert w1 and "assistant memory save" in w1 and "16.5 of 20 pts" in w1
    assert agent_api._wrapup_warning(be, rid) is None  # not repeated

    # Reaching <= 10 min before deadline triggers deadline warning once.
    now["t"] = t0 + timedelta(minutes=52)
    w2 = agent_api._wrapup_warning(be, rid)
    assert w2 and "about 8 min left" in w2
    assert agent_api._wrapup_warning(be, rid) is None

    # Reply runs never get wrap-up warnings.
    reply_id = add_run(be, kind="reply", bucket="reply", budget=6.0, used=5.5, started_at=iso(t0), deadline=iso(t0 + timedelta(minutes=15)))
    assert agent_api._wrapup_warning(be, reply_id) is None


def test_wrapup_check_resumes_once_when_memory_untouched(env_be):
    ws, be = env_be
    assert SPECS["WRAPUP_CHECK"].default is True and "WRAPUP_CHECK" in ADVANCED

    # Pre-existing old NOW.md (older than the run).
    now_file = ws / "NOW.md"
    now_file.write_text("# Now\n\nOld.\n")
    old_t = time.time() - 7200
    os.utime(now_file, (old_t, old_t))

    rid = add_run(be, budget=20.0, used=5.0, started_at=iso(datetime.now(UTC) - timedelta(minutes=20)))
    for i in range(6):
        be.db.ex("INSERT INTO timeline_items(run_id, at, kind, simple, text, data_json) VALUES(?,?, 'tool', 0, ?, ?)",
                 (rid, be.db.now(), f"$ pytest {i}", json.dumps({"name": "bash"})))

    resumed_prompts: list[str] = []

    async def fake_start(run_id, resume=None, reason=None, prompt=None):
        resumed_prompts.append(prompt or "")
        return Session(2, "rs2", 0, resume or "", "opencode")

    be.runs_mgr._start_session = fake_start  # type: ignore[method-assign]
    sess = Session(1, "rs1", 0, "ses_123", "opencode")

    # First check: substantive run with untouched NOW.md/journal/ -> resumes once.
    assert asyncio.run(be.runs_mgr._wrapup_check(rid, sess, {"ok": True, "text": "IDLE: done"})) is True
    assert len(resumed_prompts) == 1 and "assistant memory save" in resumed_prompts[0]
    assert be.db.q1("SELECT 1 FROM timeline_items WHERE run_id=? AND text LIKE ?", (rid, WRAPUP_MARK + "%"))

    # Second check on the same run: never repeats.
    assert asyncio.run(be.runs_mgr._wrapup_check(rid, sess, {"ok": True, "text": "IDLE: done"})) is False

    # Another run where NOW.md IS updated on disk: no wrap-up resume needed.
    rid2 = add_run(be, budget=20.0, used=5.0, started_at=iso(datetime.now(UTC) - timedelta(minutes=5)))
    for i in range(6):
        be.db.ex("INSERT INTO timeline_items(run_id, at, kind, simple, text, data_json) VALUES(?,?, 'tool', 0, ?, ?)",
                 (rid2, be.db.now(), f"$ echo {i}", json.dumps({"name": "bash"})))
    now_file.write_text("# Now\n\nUpdated during run.\n")
    assert asyncio.run(be.runs_mgr._wrapup_check(rid2, sess, {"ok": True, "text": "IDLE: done"})) is False


# ── 6. Weekly memory consolidation on monthly providers ────────────────────
def test_weekly_memory_tidy_turns_on_for_monthly_providers(env_be):
    _, be = env_be
    # Default worker is claude-subscription (weekly): memory_review exists but is paused.
    mr = be.db.q1("SELECT * FROM routines WHERE builtin='memory_review'")
    assert mr is not None and mr["enabled"] == 0

    # Add opencode-go (monthly) and switch worker to it -> scheduler auto-enables weekly memory tidy.
    be.budgets.add_api_provider("sk-go-test-0123456789abcdefghij", None, "opencode-go")
    roles = [r.model_copy(update={"provider": "opencode-go", "tier": "opencode-go/glm-5.3/medium"}) if r.role == "worker" else r
             for r in be.budgets.roles()]
    be.budgets.set_roles(roles)
    be.scheduler.routines_to_plan(datetime(2027, 3, 1, 12, tzinfo=UTC))

    mr2 = be.db.q1("SELECT * FROM routines WHERE builtin='memory_review'")
    assert mr2["provider"] == "opencode-go" and mr2["enabled"] == 1
    w = be.db.q1("SELECT * FROM wakeups WHERE routine_id=? AND status='planned'", (mr2["id"],))
    assert w is not None and "Weekly memory tidy" in w["reason"]

    # Switching back to claude-subscription (weekly) disables it again.
    roles_back = [r.model_copy(update={"provider": "claude-subscription", "tier": "sonnet/medium"}) if r.role == "worker" else r
                  for r in be.budgets.roles()]
    be.budgets.set_roles(roles_back)
    be.scheduler.routines_to_plan(datetime(2027, 3, 1, 12, tzinfo=UTC))
    mr3 = be.db.q1("SELECT * FROM routines WHERE builtin='memory_review'")
    assert mr3["provider"] == "claude-subscription" and mr3["enabled"] == 0
