-- Full-text search index (FTS5, trigram) over markdown/text files in /workspace (the agent's
-- shared long-term memory). Synced incrementally by control (read-only on /workspace) after
-- run commits and before searches, with all indexed text passed through vault.redact.
CREATE TABLE workspace_docs (
  id    INTEGER PRIMARY KEY AUTOINCREMENT,
  path  TEXT UNIQUE NOT NULL,
  mtime REAL NOT NULL,
  size  INTEGER NOT NULL,
  title TEXT NOT NULL,
  body  TEXT NOT NULL
);

CREATE VIRTUAL TABLE workspace_fts USING fts5(
  path, title, body,
  content='workspace_docs',
  content_rowid='id',
  tokenize='trigram'
);

CREATE TRIGGER workspace_fts_ai AFTER INSERT ON workspace_docs BEGIN
  INSERT INTO workspace_fts(rowid, path, title, body) VALUES (new.id, new.path, new.title, new.body);
END;
CREATE TRIGGER workspace_fts_ad AFTER DELETE ON workspace_docs BEGIN
  INSERT INTO workspace_fts(workspace_fts, rowid, path, title, body) VALUES ('delete', old.id, old.path, old.title, old.body);
END;
CREATE TRIGGER workspace_fts_au AFTER UPDATE OF path, title, body ON workspace_docs BEGIN
  INSERT INTO workspace_fts(workspace_fts, rowid, path, title, body) VALUES ('delete', old.id, old.path, old.title, old.body);
  INSERT INTO workspace_fts(rowid, path, title, body) VALUES (new.id, new.path, new.title, new.body);
END;
