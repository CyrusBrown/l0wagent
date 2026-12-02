-- Per-run wakeup overrides (Wake now dialog): wakeup goal, per-run reviewer instructions & model, and use-whole-budget override.
ALTER TABLE runs ADD COLUMN goal TEXT;
ALTER TABLE runs ADD COLUMN reviewer_instructions TEXT;
ALTER TABLE runs ADD COLUMN reviewer_provider TEXT;
ALTER TABLE runs ADD COLUMN reviewer_tier TEXT;
ALTER TABLE runs ADD COLUMN use_whole_budget INTEGER;
