"""Updates: the "Update available" check, and draining for `./l0w update`.

- **The check**: every few hours control asks GitHub what's newest on the owner's channel
  (Settings → Advanced → System, UPDATE_CHANNEL; it starts as the install's L0W_CHANNEL) and compares
  it with its own version. Stable: the latest release. Edge: the newest successful image build of main
  (the Release workflow), named like the images name themselves, `<latest release>-edge.<sha>`, with
  the commits since this build as its notes. The UI shows a banner; applying it is Update now (ops) or
  `./l0w update` on the host (no Docker socket in control). Moving from edge to stable waits for the
  next release, so the database never meets older code than the one that last ran.
- **Draining** (`./l0w update` turns it on through `python -m l0w_control.hostctl drain on`):
  no new run starts (wakeups wait, Reply now and Wake now are refused), the current run
  finishes, and jobs marked "don't interrupt" are waited for. The flag lives in the database
  with an expiry, so it survives the restart and can't strand the assistant. `./l0w update`
  renews it while it works (heartbeat); one not renewed for STALE_AFTER is a leftover from an
  update that died, and is cleared. The owner can also cancel it (POST /api/system/update/cancel).
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timedelta

import httpx

from . import __version__
from .api import schemas as s
from .auth import iso, parse, utcnow
from .db import Database

log = logging.getLogger("l0w.updates")
RELEASES_URL = os.environ.get("L0W_UPDATE_URL", "https://api.github.com/repos/CyrusBrown/l0wagent/releases/latest")
REPO_API = RELEASES_URL.rsplit("/releases/", 1)[0]
REPO_WEB = REPO_API.replace("https://api.github.com/repos/", "https://github.com/")
EDGE_RUNS = REPO_API + "/actions/workflows/release.yml/runs?branch=main&event=push&status=success&per_page=1"
EDGE_RE = re.compile(r"-edge\.([0-9a-f]{7,40})$")
NOTES_COMMITS = 60
CHECK_EVERY = timedelta(hours=6)
DRAIN_KEY = "drain_until"
DRAIN_BY_KEY = "drain_by"
STALE_AFTER = timedelta(minutes=10)


def _ver(v: str | None) -> tuple[int, ...] | None:
    m = re.match(r"v?(\d+)\.(\d+)\.(\d+)", v or "")
    return tuple(int(x) for x in m.groups()) if m else None


def _release(v: str | None) -> bool:
    """A plain release version (1.2.3): not an edge or development build."""
    return bool(re.fullmatch(r"v?\d+\.\d+\.\d+", v or ""))


def edge_sha(v: str | None) -> str | None:
    m = EDGE_RE.search(v or "")
    return m.group(1) if m else None


def draining(db: Database) -> datetime | None:
    row = db.q1("SELECT value, updated_at FROM kv WHERE key=?", (DRAIN_KEY,))
    if not row:
        return None
    until, renewed = parse(row["value"]), parse(row["updated_at"])
    if not until or until <= utcnow():
        return None
    if renewed and renewed < utcnow() - STALE_AFTER:  # nobody has renewed it: the updater died
        log.warning("clearing a stale update drain (last renewed %s)", row["updated_at"])
        set_drain(db, False)
        return None
    return until


def set_drain(db: Database, on: bool, minutes: float = 120, by: str | None = None) -> None:
    """Turn the drain on, or renew it (each call is a heartbeat), or off."""
    if on:
        upsert = "INSERT INTO kv(key, value, updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at"
        db.ex(upsert, (DRAIN_KEY, iso(utcnow() + timedelta(minutes=minutes)), db.now()))
        if by:
            db.ex(upsert, (DRAIN_BY_KEY, by, db.now()))
    else:
        db.ex("DELETE FROM kv WHERE key IN (?,?)", (DRAIN_KEY, DRAIN_BY_KEY))


def blockers(db: Database) -> list[str]:
    """What an update is waiting for."""
    out = [f"run #{r['id']} ({r['kind']}) is in progress" for r in db.q("SELECT id, kind FROM runs WHERE status IN ('starting','running')")]
    out += [f"job #{r['id']} “{r['label']}” is marked don't interrupt" for r in db.q("SELECT id, label FROM jobs WHERE status='running' AND dont_interrupt=1")]
    return out


class Updates:
    def __init__(self, db: Database, settings=None):
        self.db, self.settings = db, settings

    def channel(self) -> str:
        """The owner's update channel (Settings → Advanced); it starts as the install's L0W_CHANNEL."""
        if self.settings is not None:
            v = self.settings.get("UPDATE_CHANNEL")
        else:
            v = os.environ.get("L0W_CHANNEL", "stable")
        return v if v in ("stable", "edge") else "stable"

    def _cached(self) -> dict:
        row = self.db.q1("SELECT value FROM kv WHERE key='update_check'")
        return json.loads(row["value"]) if row else {}

    async def check(self, force: bool = False) -> dict:
        cached = self._cached()
        channel = self.channel()
        fresh = cached.get("checked_at") and parse(cached["checked_at"]) > utcnow() - CHECK_EVERY  # type: ignore[operator]
        if not force and fresh and cached.get("channel", "stable") == channel and cached.get("checked_for") == __version__:
            return cached
        result: dict = {"checked_at": iso(utcnow()), "checked_for": __version__, "channel": channel, "latest": None, "notes": None, "url": None, "error": None}
        try:
            async with httpx.AsyncClient(timeout=15, headers={"Accept": "application/vnd.github+json", "User-Agent": "l0wagent-update-check"}) as c:
                r = await c.get(RELEASES_URL)
                if r.status_code == 200:
                    data = r.json()
                    result.update(latest=(data.get("tag_name") or "").lstrip("v") or None, notes=(data.get("body") or "")[:8000], url=data.get("html_url"))
                elif r.status_code != 404:  # 404: no releases yet
                    result["error"] = f"The release check got HTTP {r.status_code} from GitHub; it will try again later."
                if channel == "edge" and not result["error"]:
                    await self._check_edge(c, result)
        except httpx.HTTPError as e:
            result["error"] = f"Couldn't reach GitHub to check for updates ({e.__class__.__name__}); it will try again later."
        self.db.ex("INSERT INTO kv(key, value, updated_at) VALUES('update_check', ?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                   (json.dumps(result), self.db.now()))
        return result

    async def _check_edge(self, c: httpx.AsyncClient, result: dict) -> None:
        """The newest edge build: main's last successful image build, and the commits it adds to this one."""
        base = result["latest"] or "0.0.0"
        result.update(latest=None, notes=None, url=None)
        r = await c.get(EDGE_RUNS)
        if r.status_code != 200:
            result["error"] = f"The edge build check got HTTP {r.status_code} from GitHub; it will try again later."
            return
        runs = r.json().get("workflow_runs") or []
        sha = (runs[0].get("head_sha") or "") if runs else ""
        if not sha:
            return
        result.update(latest=f"{base}-edge.{sha[:7]}", url=f"{REPO_WEB}/commit/{sha}")
        here = edge_sha(__version__) or (f"v{__version__}" if _release(__version__) else None)
        if not here or sha.startswith(here):
            return
        r = await c.get(f"{REPO_API}/compare/{here}...{sha}")
        if r.status_code != 200:
            return
        data = r.json()
        if data.get("status") in ("behind", "identical"):
            result["behind"] = True
            return
        subjects = [((x.get("commit") or {}).get("message") or "").split("\n", 1)[0] for x in data.get("commits") or []]
        subjects = [x for x in reversed(subjects) if x][:NOTES_COMMITS]
        if subjects:
            result["notes"] = "\n".join(f"- {x}" for x in subjects)[:8000]
            result["url"] = data.get("html_url") or result["url"]

    def cancel(self) -> s.UpdateInfo:
        """Clear the drain (owner action): new runs may start again."""
        set_drain(self.db, False)
        return self.info()

    def info(self) -> s.UpdateInfo:
        c = self._cached()
        channel = self.channel()
        if c.get("channel", "stable") != channel or (channel == "edge" and c.get("checked_for") != __version__):
            c = {k: v for k, v in c.items() if k not in ("latest", "notes", "url", "behind")}
        if channel == "edge":
            # An edge build is newer unless it's this one (or behind it); a release moves to edge; a development build never does.
            new, here = edge_sha(c.get("latest")), edge_sha(__version__)
            available = bool(new) and not c.get("behind") and (not here.startswith(new) and not new.startswith(here) if here else _release(__version__))
        else:
            cur, latest = _ver(__version__), _ver(c.get("latest"))
            available = bool(cur and latest and latest > cur)
        until = draining(self.db)
        return s.UpdateInfo(current=__version__, channel=channel, latest=c.get("latest"), available=available, notes=c.get("notes") if available else None,  # type: ignore[arg-type]
                            url=c.get("url"), checked_at=parse(c.get("checked_at")), error=c.get("error"), draining_until=until, waiting_for=blockers(self.db))
