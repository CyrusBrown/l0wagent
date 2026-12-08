"""Google AI Pro (Antigravity CLI), per-provider budget limits/periods/caps, wakeup model planning,
and Wake now per-run overrides (goal, reviewer instructions/mode/model, duration, stopping rule)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from l0w_control.api import schemas as s
from l0w_control.backends.sqlite import SqliteBackend
from l0w_control.budgets import GOOGLE_AI_PRO, SUBSCRIPTION
from l0w_control.config import Env
from l0w_control.runs.runtime import ADAPTERS

from .stack import Stack

PW = "correct horse battery"
MONDAY = datetime(2027, 3, 1, 0, 0, tzinfo=UTC)


class Clock:
    def __init__(self, t: datetime):
        self.t = t

    def __call__(self) -> datetime:
        return self.t


@pytest.fixture
def be(tmp_path, monkeypatch):
    monkeypatch.setenv("L0W_SCHEDULER", "0")
    monkeypatch.setenv("L0W_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("L0W_WORKSPACE_DIR", str(tmp_path / "workspace"))
    (tmp_path / "work" / "garden").mkdir(parents=True)
    env = Env(data_dir=tmp_path / "data", agent_token="agent-secret", sandbox_subnet="10.255.255.0/24", runner_url="http://127.0.0.1:9",
              egress_url="http://127.0.0.1:9", agent_home=tmp_path / "agent-home")
    b = SqliteBackend(env=env)
    b.setup_owner(s.SetupOwnerRequest(username="mara", password=PW, timezone="UTC"))
    b.clock = Clock(MONDAY + timedelta(hours=12))  # type: ignore[attr-defined]
    b.budgets.now = b.clock  # type: ignore[attr-defined]
    return b


def test_google_ai_pro_provider_catalog_and_runtime_spec(be: SqliteBackend):
    info = be.add_google_provider()
    assert info.id == GOOGLE_AI_PRO
    assert info.kind == GOOGLE_AI_PRO
    assert info.runtime == "gemini-cli"
    assert info.models and any(m.id == "google-ai-pro/gemini-4-neon" for m in info.models)

    cat = be.provider_catalog(GOOGLE_AI_PRO)
    assert any(m.id == "google-ai-pro/gemini-4-hydrogen" for m in cat)
    assert any(m.id == "google-ai-pro/gemini-4-carbon" for m in cat)

    spec = be.budgets.runtime_spec(GOOGLE_AI_PRO, "google-ai-pro/gemini-4-hydrogen")
    assert spec == {"runtime": "gemini-cli", "model": "gemini-4-hydrogen", "effort": None}

    spec_neon = be.budgets.runtime_spec(GOOGLE_AI_PRO, "google-ai-pro/gemini-4-neon/xhigh")
    assert spec_neon == {"runtime": "gemini-cli", "model": "gemini-4-neon", "effort": "xhigh"}

    # Claude-style tier maps to enabled Gemini 4 models by size and keeps effort
    spec_mapped = be.budgets.runtime_spec(GOOGLE_AI_PRO, "sonnet/medium")
    assert spec_mapped == {"runtime": "gemini-cli", "model": "gemini-4-neon", "effort": "medium"}


def test_gemini_cli_adapter_parses_stream_json():
    adapter = ADAPTERS["gemini-cli"]
    # Antigravity CLI (`agy`) stream-json events
    a1 = adapter.parse({"event": "init", "conversation_id": "conv-123", "init": {"model": "gemini-4-neon", "cwd": "/workspace"}})
    assert a1.session_id == "conv-123"
    assert a1.model == "gemini-4-neon"

    a2 = adapter.parse({"event": "step_update", "step_update": {"conversation_id": "conv-123", "step_index": 2, "state": "DONE",
                                                                 "step_type": "agent_response", "text": "Checking workspace..."}})
    assert len(a2.items) == 1 and a2.items[0].kind == "text" and "Checking" in a2.items[0].text

    a3 = adapter.parse({"event": "step_update", "step_update": {"conversation_id": "conv-123", "step_index": 3, "state": "DONE",
                                                                 "step_type": "tool", "tool_name": "run_command",
                                                                 "tool_info": {"name": "run_command", "parameters": {"CommandLine": "ls"}, "output": "ok\n"}}})
    assert a3.items[0].kind == "tool" and "$ ls" in a3.items[0].text
    assert a3.tool_results == [("step_3", "ok", False)]

    a4 = adapter.parse({"event": "result", "result": {"conversation_id": "conv-123", "status": "SUCCESS", "response": "IDLE: all done",
                                                      "model": "gemini-4-neon", "num_turns": 2,
                                                      "usage": {"input_tokens": 200_000, "output_tokens": 10_000, "thinking_tokens": 4_000, "cache_read_tokens": 50_000}}})
    assert a4.result and a4.result["ok"] is True
    assert a4.usage is not None
    assert a4.usage[1] == "gemini-4-neon"
    assert a4.usage[2] == {"input_tokens": 200_000, "output_tokens": 10_000, "cache_read_input_tokens": 50_000}

    # Legacy `@google/gemini-cli` log events still parse cleanly
    p1 = adapter.parse({"type": "init", "session_id": "gem_abc", "model": "gemini-2.5-pro"})
    assert p1.session_id == "gem_abc"
    assert p1.model == "gemini-2.5-pro"

    p5 = adapter.parse({"type": "result", "status": "success", "session_id": "gem_abc", "model": "gemini-2.5-pro",
                        "result": "IDLE: all done", "stats": {"input_tokens": 200_000, "output_tokens": 10_000, "cached": 50_000, "tool_calls": 2}})
    assert p5.result and p5.result["ok"] is True
    assert p5.usage is not None
    assert p5.usage[2]["input_tokens"] == 200_000


def test_per_provider_limits_periods_caps_and_pts_per_usd(be: SqliteBackend):
    be.add_google_provider()
    # Configure Google AI Pro independently: daily period, custom allowance, custom models, pts_per_usd, 24h cap
    g = be.patch_budget(GOOGLE_AI_PRO, s.BudgetPatch(
        period="day",
        pts_per_usd=5.0,
        overrides=s.BudgetLimitsPatch(allowance=120, max_wakeup=40, tiers=["google-ai-pro/gemini-4-neon", "google-ai-pro/gemini-4-hydrogen"]),
        caps=s.BudgetCaps(five_hour=0.5, day=0.8),
    ))
    assert g.period == "day"
    assert g.allowance == 120
    assert g.limits.max_wakeup == 40
    assert g.limits.tiers == ["google-ai-pro/gemini-4-neon", "google-ai-pro/gemini-4-hydrogen"]
    assert g.pts_per_usd == 5.0
    assert g.caps and g.caps.five_hour == 0.5 and g.caps.day == 0.8

    # Claude subscription keeps its own independent weekly limits
    ov = be.budget_overview()
    claude = next(p for p in ov.providers if p.provider == SUBSCRIPTION)
    assert claude.period == "week"
    assert claude.allowance == 150

    # Spending 50 pts 6 hours ago + 50 pts now stays under 5h cap (50 < 60) and trips 24h cap (100 >= 96)
    now = be.budgets.now()
    earlier = now - timedelta(hours=6)
    be.db.ex("INSERT INTO usage_ledger(provider, who, bucket, pts, cost_usd, at, updated_at) VALUES(?,?,?,?,?,?,?)",
             (GOOGLE_AI_PRO, "assistant", "allowance", 50.0, 10.0, earlier.isoformat(), earlier.isoformat()))
    be.db.ex("INSERT INTO usage_ledger(provider, who, bucket, pts, cost_usd, at, updated_at) VALUES(?,?,?,?,?,?,?)",
             (GOOGLE_AI_PRO, "assistant", "allowance", 50.0, 10.0, now.isoformat(), now.isoformat()))
    reason = be.budgets.cap_reason(GOOGLE_AI_PRO, now)
    assert reason is not None and "24 hours" in reason


def test_plan_and_edit_wakeup_with_provider_model_and_note(be: SqliteBackend):
    be.add_google_provider()
    at = MONDAY + timedelta(hours=18)
    w = be.create_wakeup(s.WakeupCreate(
        at=at, budget=20, provider=GOOGLE_AI_PRO, tier="google-ai-pro/gemini-4-neon",
        reason="Gemini research sprint", note="Focus on comparing the two parsers.",
    ))
    assert w.provider == GOOGLE_AI_PRO
    assert w.tier == "google-ai-pro/gemini-4-neon"
    assert w.note == "Focus on comparing the two parsers."

    # Edit wakeup to switch provider, tier, and note
    w2 = be.patch_wakeup(w.id, s.WakeupPatch(
        provider=SUBSCRIPTION, tier="opus/high", note="Switched to Opus for final review.",
    ))
    assert w2.provider == SUBSCRIPTION
    assert w2.tier == "opus/high"
    assert w2.note == "Switched to Opus for final review."


def test_wake_now_run_overrides_and_reviewer_prompt(be: SqliteBackend):
    be.add_google_provider()
    # Stub runner/egress/gate for unit-testing RunManager.start + _prompt + Reviewer._system
    be.settings.set("USAGE_UNKNOWN_POLICY", "allow")
    be.runs_mgr._drive_task = lambda _rid: None  # type: ignore[method-assign]

    req = s.RunStart(
        budget=45,
        provider=GOOGLE_AI_PRO,
        tier="google-ai-pro/gemini-4-neon",
        reason="Deep audit",
        goal="Audit the scheduler for edge cases and add unit tests.",
        reviewer_mode="gate",
        reviewer_instructions="Be strict: require passing tests before AGREE.",
        reviewer_provider=SUBSCRIPTION,
        reviewer_tier="opus/high",
        max_minutes=90,
        use_whole_budget=False,
    )
    run = asyncio.run(be.runs_mgr.start(req))
    assert run.provider == GOOGLE_AI_PRO
    assert run.tier == "google-ai-pro/gemini-4-neon"
    assert run.budget == 45
    assert run.reviewer_mode == "gate"
    assert run.goal == "Audit the scheduler for edge cases and add unit tests."

    row = be.db.q1("SELECT * FROM runs WHERE id=?", (run.id,))
    assert row is not None
    assert row["reviewer_instructions"] == "Be strict: require passing tests before AGREE."
    assert row["reviewer_provider"] == SUBSCRIPTION
    assert row["reviewer_tier"] == "opus/high"
    assert row["use_whole_budget"] == 0

    brief, system = be.runs_mgr._prompt(run.id)
    assert "Wakeup goal from the owner" in brief
    assert "Audit the scheduler for edge cases and add unit tests." in brief
    # use_whole_budget=False overrides the stopping rule
    assert "stopping" not in system.lower() or "IDLE:" in system

    rev_sys = be.reviewer._system(row)
    assert "Special instructions from the owner for THIS wakeup" in rev_sys
    assert "Be strict: require passing tests before AGREE." in rev_sys
    assert "opus/high" in rev_sys

    rev_ctx = be.reviewer._context(row)
    assert "Audit the scheduler for edge cases and add unit tests." in rev_ctx


def test_gemini_cli_end_to_end_run_with_fake_runtime(tmp_path):
    """End-to-end integration test: add Google AI Pro, wake now on Antigravity CLI (fake_gemini.py),
    verify the run completes and records usage."""
    st = Stack(tmp_path, steps=1, delay=0.05).up()
    try:
        st.login()
        # agy's Google sign-in token in the agent's home opens the gate
        gdir = tmp_path / "agent-home" / ".gemini" / "antigravity-cli"
        gdir.mkdir(parents=True, exist_ok=True)
        (gdir / "antigravity-oauth-token").write_text("fake-google-token")

        r = st.client.post("/api/providers/google-ai-pro")
        assert r.status_code == 200, r.text
        assert r.json()["runtime"] == "gemini-cli"

        # Verify health reports gemini_logged_in
        sys_st = st.client.get("/api/system").json()
        assert sys_st["runner"]["gemini_logged_in"] is True

        # Start a Wake now run on Google AI Pro with a goal & reviewer off
        start = st.client.post("/api/runs", json={
            "provider": "google-ai-pro",
            "tier": "google-ai-pro/gemini-4-neon",
            "budget": 15,
            "goal": "Check garden notes using Gemini",
            "reviewer_mode": "off",
        })
        assert start.status_code == 201, start.text
        run_id = start.json()["id"]
        assert start.json()["provider"] == "google-ai-pro"
        assert start.json()["goal"] == "Check garden notes using Gemini"

        st.wait_for(lambda: st.run(run_id)["status"] not in ("starting", "running"), timeout=30, what="gemini run finished")
        final = st.run(run_id)
        assert final["status"] == "done"
        assert final["used"] > 0
    finally:
        st.down()
