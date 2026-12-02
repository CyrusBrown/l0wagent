#!/usr/bin/env python3
"""A stand-in for `gemini --output-format stream-json`, for development and tests.

Runs fake_claude.py (so every scenario there works on Gemini CLI too: replies, asks,
promote, budgets, the reviewer, jobs) and rewrites its stream-json into Gemini CLI's events:

  init · message · tool_use · tool_result · error · result (with stats.tokens)

The system prompt comes from $GEMINI_SYSTEM_MD, the prompt from stdin (or -p), `-m/--model`
maps model names to fake_claude price tiers (flash/lite -> haiku, pro -> sonnet, else opus),
and `--resume ID` resumes a session.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def arg(name: str) -> str | None:
    a = sys.argv
    return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else None


def family(model: str) -> str:
    m = model.lower()
    if "lite" in m or "flash" in m:
        return "haiku"
    if "ultra" in m:
        return "opus"
    return "sonnet"


def main() -> int:
    if "--version" in sys.argv:
        print("0.30.0 (fake)")
        return 0
    model = arg("--model") or arg("-m") or "pro"
    fam = family(model)
    resume = arg("--resume") or arg("-r")
    prompt = arg("-p") or arg("--prompt")
    if prompt is None:
        prompt = sys.stdin.read()
    sys_md = os.environ.get("GEMINI_SYSTEM_MD")
    sys_text = ""
    if sys_md and Path(sys_md).is_file():
        sys_text = Path(sys_md).read_text()
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(sys_text)
        sys_file = f.name
    argv = [sys.executable, str(HERE / "fake_claude.py"), "-p", "--output-format", "stream-json", "--model", fam, "--append-system-prompt-file", sys_file]
    if resume:
        argv += ["--resume", resume.removeprefix("gem_")]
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
    inited = False

    def emit(obj: dict) -> None:
        obj.setdefault("timestamp", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        sys.stdout.write(json.dumps(obj) + "\n")
        sys.stdout.flush()

    for raw in child.stdout:
        try:
            ev = json.loads(raw)
        except json.JSONDecodeError:
            continue
        t = ev.get("type")
        if ev.get("session_id") and not sid:
            sid = "gem_" + ev["session_id"] if not str(ev["session_id"]).startswith("gem_") else ev["session_id"]
        if not inited and sid:
            emit({"type": "init", "session_id": sid, "model": model})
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
                    emit({"type": "message", "role": "assistant", "content": block["text"], "delta": False})
                elif bt == "tool_use":
                    emit({"type": "tool_use", "tool_name": block.get("name", "bash"), "tool_id": block.get("id", ""), "parameters": block.get("input") or {}})
        elif t == "user":
            for block in (ev.get("message") or {}).get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    content = block.get("content")
                    if isinstance(content, list):
                        content = "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
                    emit({"type": "tool_result", "tool_id": block.get("tool_use_id", ""), "status": "error" if block.get("is_error") else "success", "output": content or ""})
        elif t == "result":
            is_err = bool(ev.get("is_error"))
            text = ev.get("result") or last_text
            if is_err:
                emit({"type": "error", "severity": "error", "message": text})
            emit({
                "type": "result",
                "status": "error" if is_err else "success",
                "session_id": sid,
                "model": model,
                "result": text,
                "stats": {
                    "total_tokens": total_in + total_out,
                    "input_tokens": total_in,
                    "output_tokens": total_out,
                    "cached": total_cached,
                    "tool_calls": turns,
                },
            })
    rc = child.wait()
    Path(sys_file).unlink(missing_ok=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
