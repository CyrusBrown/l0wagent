#!/usr/bin/env python3
"""A stand-in for `agy --input-format stream-json --output-format stream-json`, for dev and tests.

Runs fake_claude.py (so every scenario there works on Google AI Pro too: replies, asks, promote,
budgets, the reviewer, jobs) and rewrites its stream-json into Antigravity CLI's events:

  init · step_update (agent_response / tool) · result (with usage)
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def arg(name: str) -> str | None:
    a = sys.argv
    return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else None


def family(model: str) -> str:
    m = model.lower()
    if "hydrogen" in m or "lite" in m or "flash" in m:
        return "haiku"
    if "carbon" in m or "ultra" in m:
        return "opus"
    return "sonnet"


def _read_prompt() -> str:
    p = arg("-p") or arg("--print") or arg("--prompt")
    if p is not None:
        return p
    raw = sys.stdin.read()
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict) and obj.get("event") == "user":
                content = (obj.get("message") or {}).get("content", "")
                if isinstance(content, list):
                    return "\n".join(b.get("text", "") for b in content if isinstance(b, dict))
                return str(content)
        except json.JSONDecodeError:
            pass
    return raw


def main() -> int:
    if "--version" in sys.argv:
        print("1.5.22 (fake agy)")
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "usage":
        print("Google AI Pro (fake): ok")
        return 0
    model = arg("--model") or arg("-m") or "gemini-4-neon"
    fam = family(model)
    resume = arg("--conversation") or arg("--resume") or arg("-r")
    prompt = _read_prompt()
    # agy has no system-prompt flag: the runner puts control's prompt at the top of the first message.
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        sys_file = f.name
    argv = [sys.executable, str(HERE / "fake_claude.py"), "-p", "--output-format", "stream-json", "--model", fam, "--append-system-prompt-file", sys_file]
    if resume:
        argv += ["--resume", resume.removeprefix("agy_").removeprefix("gem_")]
    child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, start_new_session=False)
    signal.signal(signal.SIGINT, lambda *_: child.send_signal(signal.SIGINT))
    signal.signal(signal.SIGTERM, lambda *_: child.send_signal(signal.SIGTERM))
    assert child.stdin and child.stdout
    child.stdin.write(prompt)
    child.stdin.close()

    sid = resume or ""
    last_text = ""
    total_in, total_out, total_cached = 0, 0, 0
    turns = 0
    step_idx = 0
    inited = False
    pending_tools: dict[str, tuple[str, dict]] = {}

    def emit(obj: dict) -> None:
        sys.stdout.write(json.dumps(obj) + "\n")
        sys.stdout.flush()

    for raw in child.stdout:
        try:
            ev = json.loads(raw)
        except json.JSONDecodeError:
            continue
        t = ev.get("type")
        if ev.get("session_id") and not sid:
            raw_sid = str(ev["session_id"])
            sid = raw_sid if raw_sid.startswith(("agy_", "gem_")) else "agy_" + raw_sid
        if not inited and sid:
            emit({"event": "init", "conversation_id": sid, "init": {"cwd": os.getcwd(), "model": model, "permission_mode": "always-proceed"}})
            inited = True
        if t == "assistant":
            turns += 1
            msg = ev.get("message") or {}
            u = msg.get("usage") or {}
            total_in += int(u.get("input_tokens") or 0)
            total_out += int(u.get("output_tokens") or 0)
            total_cached += int(u.get("cache_read_input_tokens") or 0)
            for block in msg.get("content") or []:
                bt = block.get("type")
                if bt == "text" and block.get("text"):
                    last_text = block["text"]
                    step_idx += 1
                    emit({
                        "event": "step_update",
                        "step_update": {
                            "conversation_id": sid, "step_index": step_idx, "state": "DONE",
                            "step_type": "agent_response", "text_delta": block["text"],
                        },
                    })
                elif bt == "tool_use":
                    tid = block.get("id") or f"t_{step_idx}"
                    pending_tools[tid] = (block.get("name") or "run_command", block.get("input") or {})
        elif t == "user":
            for block in (ev.get("message") or {}).get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    content = block.get("content")
                    if isinstance(content, list):
                        content = "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
                    tid = block.get("tool_use_id") or ""
                    tname, tparams = pending_tools.pop(tid, ("run_command", {}))
                    step_idx += 1
                    info: dict = {"name": tname, "parameters": tparams, "output": content or ""}
                    if block.get("is_error"):
                        info["error"] = {"type": "error", "message": content or "error"}
                    emit({
                        "event": "step_update",
                        "step_update": {
                            "conversation_id": sid, "step_index": step_idx, "state": "DONE",
                            "step_type": "tool", "tool_name": tname, "tool_info": info,
                        },
                    })
        elif t == "result":
            is_err = bool(ev.get("is_error"))
            text = ev.get("result") or last_text
            emit({
                "event": "result",
                "result": {
                    "conversation_id": sid,
                    "status": "ERROR" if is_err else "SUCCESS",
                    "response": "" if is_err else text,
                    "error": text if is_err else None,
                    "model": model,
                    "num_turns": turns,
                    "usage": {
                        "input_tokens": total_in,
                        "output_tokens": total_out,
                        "thinking_tokens": 0,
                        "cache_read_tokens": total_cached,
                        "total_tokens": total_in + total_out,
                    },
                },
            })
    rc = child.wait()
    Path(sys_file).unlink(missing_ok=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
