"""Full-text index over /workspace (the assistant's shared long-term memory).

Control mounts /workspace read-only and never follows symlinks (files.Storage). This module
incrementally mirrors small text/markdown files into SQLite's `workspace_docs` + `workspace_fts`
so `assistant search`, the web palette, 1:1 chat, and the MCP connector can all recall stored
notes, journals, project docs and decisions across every provider.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime

from .backends.base import BadRequest, NotFound
from .db import Database
from .files import Storage

log = logging.getLogger("l0w.workspace_index")

INDEX_EXTS = {".md", ".markdown", ".txt", ".rst", ".org"}
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".ruff_cache"}
MAX_FILE_BYTES = 256 * 1024
MAX_FILES = 2000
SYNC_TTL_S = 5.0


def _extract_title(rel: str, text: str) -> str:
    for line in text.splitlines()[:20]:
        s = line.strip()
        if s.startswith("#"):
            heading = s.lstrip("#").strip()
            if heading:
                return f"{heading} ({rel})" if rel not in heading else heading
    return rel


def _project_for_path(rel: str) -> str | None:
    if rel.startswith("projects/") and rel.lower().endswith(".md") and rel.count("/") == 1:
        stem = rel[len("projects/"):-3]
        if stem.lower() != "readme":
            return stem
    return None


class WorkspaceIndex:
    def __init__(self, db: Database, storage: Storage, redact: Callable[[str | None], str | None]):
        self.db = db
        self.storage = storage
        self.redact = redact
        self._lock = threading.Lock()
        self._last_sync = 0.0

    def sync(self, force: bool = False) -> int:
        """Incrementally sync /workspace text files into workspace_docs. Returns count of upserts+deletes."""
        now_m = time.monotonic()
        if not force and (now_m - self._last_sync) < SYNC_TTL_S:
            return 0
        with self._lock:
            now_m = time.monotonic()
            if not force and (now_m - self._last_sync) < SYNC_TTL_S:
                return 0
            found: dict[str, tuple[float, int]] = {}
            try:
                self._scan("", found)
            except (BadRequest, NotFound, OSError):
                self._last_sync = time.monotonic()
                return 0
            existing = {r["path"]: (float(r["mtime"]), int(r["size"])) for r in self.db.q("SELECT path, mtime, size FROM workspace_docs")}
            removed = [p for p in existing if p not in found]
            to_read = [p for p, (mt, sz) in found.items() if p not in existing or abs(existing[p][0] - mt) > 1e-6 or existing[p][1] != sz]
            updates: list[tuple[str, float, int, str, str]] = []
            for rel in to_read:
                mt, sz = found[rel]
                try:
                    raw = self.storage.read("workspace", rel, limit=MAX_FILE_BYTES)
                except (BadRequest, NotFound, OSError):
                    continue
                if b"\x00" in raw[:4096]:
                    continue
                body = raw.decode("utf-8", errors="replace")
                title = _extract_title(rel, body)
                updates.append((rel, mt, sz, self.redact(title) or rel, self.redact(body) or ""))
            changes = len(removed) + len(updates)
            if changes:
                with self.db.tx() as db:
                    for rel in removed:
                        db.ex("DELETE FROM workspace_docs WHERE path=?", (rel,))
                    for rel, mt, sz, title, body in updates:
                        db.ex(
                            "INSERT INTO workspace_docs(path, mtime, size, title, body) VALUES(?,?,?,?,?) "
                            "ON CONFLICT(path) DO UPDATE SET mtime=excluded.mtime, size=excluded.size, title=excluded.title, body=excluded.body",
                            (rel, mt, sz, title, body),
                        )
            self._last_sync = time.monotonic()
            return changes

    def _scan(self, prefix: str, found: dict[str, tuple[float, int]]) -> None:
        if len(found) >= MAX_FILES:
            return
        try:
            entries = self.storage.list("workspace", prefix)
        except (BadRequest, NotFound, OSError):
            return
        for e in entries:
            if len(found) >= MAX_FILES:
                return
            if e.symlink:
                continue
            rel = f"{prefix}/{e.name}" if prefix else e.name
            if e.dir:
                if e.name in SKIP_DIRS or e.name.startswith("."):
                    continue
                self._scan(rel, found)
                continue
            ext = os.path.splitext(e.name)[1].lower()
            if ext not in INDEX_EXTS:
                continue
            size = int(e.size or 0)
            if size <= 0 or size > MAX_FILE_BYTES:
                continue
            found[rel] = (float(e.mtime or 0.0), size)

    @staticmethod
    def doc_project(rel: str) -> str | None:
        return _project_for_path(rel)

    @staticmethod
    def doc_time(mtime: float) -> datetime | None:
        return datetime.fromtimestamp(mtime, UTC) if mtime > 0 else None
