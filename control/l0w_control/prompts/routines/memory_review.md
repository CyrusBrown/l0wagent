<!-- Control-owned. Built-in weekly memory consolidation for providers with monthly reset periods. Archive old text before editing. -->
This is the **weekly memory tidy** (on monthly providers, the full periodic review only runs before the monthly reset, so this keeps long-term memory fresh every week).

1. Read the last 7 days of `journal/`, plus `NOW.md`, `knowledge/INDEX.md`, `knowledge/user.md`, and `assistant runs -n 20`.
2. Distill durable facts, owner preferences, decisions and gotchas into `knowledge/` using `assistant memory save <slug> --summary "…" …` (and update `knowledge/user.md` / `knowledge/machine.md` / `projects/*.md` where needed). Fix or remove stale notes.
3. Make sure `knowledge/INDEX.md` matches every file in `knowledge/` (`assistant memory list`) and `NOW.md` reflects what is actually in flight and next.
4. Keep this short and focused; once memory is tidy, end with `IDLE: weekly memory tidy complete` (or move on to the backlog if "Use the whole budget" is on).
