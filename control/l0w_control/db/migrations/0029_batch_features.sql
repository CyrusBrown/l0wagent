-- Batch features: zero-cost scheduled reminders (#13), per-thread auto-reply (#21),
-- run brief & prompt inspector (#64), job --wake-when-done and wakeup --if check script (#7).
CREATE TABLE reminders (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id     INTEGER REFERENCES runs(id),
  thread_id  INTEGER REFERENCES threads(id),
  at         TEXT NOT NULL,
  text       TEXT NOT NULL,
  status     TEXT NOT NULL DEFAULT 'pending',
  created_by TEXT NOT NULL DEFAULT 'assistant',
  created_at TEXT NOT NULL,
  sent_at    TEXT
);
CREATE INDEX idx_reminders_due ON reminders(status, at);

ALTER TABLE threads ADD COLUMN auto_reply TEXT NOT NULL DEFAULT 'off';
ALTER TABLE threads ADD COLUMN auto_reply_until TEXT;

ALTER TABLE runs ADD COLUMN brief_text TEXT;
ALTER TABLE runs ADD COLUMN system_text TEXT;

ALTER TABLE jobs ADD COLUMN wake_when_done INTEGER NOT NULL DEFAULT 0;
ALTER TABLE wakeups ADD COLUMN check_script TEXT;
