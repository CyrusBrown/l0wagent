# Development plan

The order of work, what each milestone delivers, and how we know it's done. Part of the [overhaul plan](README.md).

**Rule: the assistant and its UI come first.** Everything hub-related (friends, board, email, shared spaces, published services, streams) and the other optional extras wait until the owner says to start them (the hub: started 2026-11-17, see below). Early milestones leave **seams** for them (auth modes, capability flags, UI slots), not features.

## Tracks
- **Backend** (control, runner, agent image, egress) and **UI** (the React app, starting from the mockup) move together. Every milestone includes the screens for what it builds, so each one ends with something usable end to end.
- **The old assistant** keeps running on the home server, untouched, until migration (M7).

## Repo layout

```
l0wagent/
  control/       FastAPI app (Python 3.12, SQLite, no ORM) + tests
  web/           React + TypeScript + Vite app (from the mockup) + tests
  agent/         agent image: runner, `assistant` CLI, hook, workspace seed
  egress/        egress proxy (carried over from the old repo, adapted)
  agent-web/     LAN forwarder for the agent's port (carried over)
  chat-runtime/  stateless sidecar for CLI-only chat providers (M6)
  cli/           `l0w` host CLI (successor to `scripts/ops`)
  dev/           fake runner, fixtures, mock data
  design/mockup/ the mockup as exported (kept for reference)
  docs/          plans, operations, architecture
  compose.yaml  compose.dev.yaml  .github/workflows/
  CLAUDE.md      orientation for coding agents (invariants, conventions, commit rules)
```

Code is reused from the old repo where it fits: egress, the agent-web forwarder, the runner's process handling, vault redaction, the usage reader, and parts of the `assistant` CLI and `ops`.

## Definition of done (every milestone)
- **Tests**: unit tests for control (pytest) and the web app (Vitest), plus a fake-runner integration test of the milestone's main flow. From M1, a browser test (Playwright) of that flow.
- **Isolation checks still pass**: the agent can't reach the internet except through egress, can't reach the LAN, the control UI or the ops/owner API, and can't reach model providers without a lease.
- **The OpenAPI spec is updated**, and the web app's types are regenerated from it.
- **Docs**: the plan files and `CLAUDE.md` reflect what was built, including decisions made along the way.
- **It runs** locally with `compose.dev.yaml` (on the Mac, with Docker).

---

## M0: Setup and contract
**Goal:** a repo where both tracks can start, and one contract they share.
- Repo skeleton (layout above), `CLAUDE.md` for coding agents (the invariants from [server-platform.md](server-platform.md#security-invariants); conventions; commits authored by the owner only, no AI co-author lines), CI (lint + tests).
- **Import the mockup** into `design/mockup/` and start `web/` from it.
- **Mockup review**: list where the mockup and [ui.md](ui.md) differ, and settle each (update the plan or the mockup).
- **Data model** (first schema) and **OpenAPI v0** covering M1–M3 screens: auth, meta, sync feed, live stream, projects, threads, messages, asks, claims, suggestions, Inbox, runs, files and shelf.
- **Mock server** generated from the spec, so the web app runs against realistic data before the backend exists.
- `compose.dev.yaml` with control, web dev server and the fake runner.

**Done when:** the mockup runs as the web app against the mock server, and the spec is reviewed.

## M1: Core platform
**Goal:** log in, start a run, watch it live, and nothing breaks if control restarts.
- **Control skeleton**: FastAPI, SQLite with versioned migrations, settings (`config.SPECS`-style), the request guard (sandbox, owner, agent token), and the auth-mode seams (session, device token, agent token; OAuth and signed requests come later).
- **Owner account and login**: one owner, username + password (argon2id, breached-password check, rate limits, global slow-down), optional TOTP, sessions and device tokens, new-device alerts (Inbox card).
- **API foundations**: `/api/meta`, the live event stream (fetch-readable with a token), the sync feed, idempotency keys.
- **Agent stack**: the agent image, egress (lease, rules, log), agent-web. The runner writes events to an append-only log, and control **re-attaches after a restart**; the agent resumes with `--resume` after an agent restart.
- **Runtime adapter interface + Claude Code adapter**; the Claude subscription usage reader; the fail-closed usage gate.
- **`assistant` CLI basics**: note, status, run describe, inbox, wait, notify, news.
- **Isolation self-test** (runnable from the UI).
- **UI**: login, Home (status, current run), a basic runs list and live run timeline, Settings → account and sessions.

**Done when:** you log in, start a manual run, watch its timeline live, restart control mid-run, and the run carries on.

**Status (2026-11-15): built.** The done-when flow is the browser test `web/e2e/m1.spec.ts`; `control/tests/test_runs_integration.py` also covers the agent computer restarting mid-run (resumed with `--resume`), stopping, and the fail-closed gate; `dev/isolation-test.sh` passes on Docker Desktop. Decisions along the way:
- **Deferred (owner, 2026-11-14): the breached-password check.** Passwords are argon2id with a 12-character minimum.
- **The runner owns sessions.** It appends each session's output to a log on the agent's home volume and keeps running when control disconnects. Control stores each log line and the new offset in one transaction. While control is down, nothing supervises a session, but the egress lease (240 s, renewed every 30 s) runs out, so the agent loses model access. An agent-container restart marks the session `lost`; control resumes it (up to `RUN_MAX_RESUMES`).
- **Usage before budgets:** `Status.budget` is absent until M4, and Home and the status chip show the provider's own meter (weekly and 5-hour %). The gate refuses runs when usage is unknown (`USAGE_UNKNOWN_POLICY=refuse`) or at the reserve (80% weekly, 70% 5-hour). `compose.dev.yaml` sets `allow`, because the fake runtime has no login.
- **Fake runtime:** `agent/runner/fake_claude.py` replaces the old fake runner. The real runner drives it, so tests exercise the runner too.
- **Idempotency keys:** the table and contract exist, but M1 has no offline-queued creates (starting a run is online only). The first user is M2's messages.
- **UI additions not in the mockup**, designed in its style: Settings → Account and System, the M1 steps of the setup wizard, and "Wake now" on Runs (see `design/mockup/REVIEW.md`).

## M2: Conversations
**Goal:** talk to the assistant the way the UI plan describes.
- **Projects, threads, messages**: General and per-project threads, created by owner or assistant; archive; unread counts.
- **Asks**: questions (four kinds + default + note), permissions with actions (egress rule, secret, setting), tasks. Mid-run delivery through the hook, `assistant wait`, holding a run open for replies.
- **Claims** and **suggestions** (thread and project level, accept/dismiss, "Accept all").
- **Reply now** (a simple version; the reply budget arrives in M4) and the **queued** indicator.
- **Typed links** (`l0wagent://…` and in-app), **search** and the command palette.
- **Secrets, basic**: write-only vault, redaction, env injection to the agent only (the full Tools & Secrets page is M6).
- **UI**: sidebar, thread view with cards and composer (paste, attachments), project view, projects list, Inbox with History.

**Done when:** you message the assistant, press Reply now, and it replies, claims a task and files a question you answer in place, all live.

**Status (2026-11-15): built, without a logged-in Claude account.** The fake runtime plays the agent: it reads the thread, claims it, replies, files a question, and picks up your answer through the real `assistant-hook` after a tool call. The done-when flow is the browser test `web/e2e/m2.spec.ts` and `test_reply_now_claims_asks_and_hears_the_answer`. Decisions along the way:
- **Still unverified with real Claude Code:** that the PostToolUse hook fires in a real session (same settings file as the old assistant), and how a real model uses the new commands. One logged-in session covers both.
- **Reply now has no cost yet.** It runs on `REPLY_TIER` (default sonnet) for up to `REPLY_MAX_MINUTES` (15), and is available whenever no run is active and the usage gate is open. The reply budget and promote-to-run arrive in M4. Promote cards can be decided, but nothing files them yet.
- **Holding a run open:** if a session messaged you or left an ask open, the run waits `HOLD_MINUTES` (5) for your response and resumes the same conversation with it, up to `HOLD_MAX_ROUNDS` (3). A message to a thread while a run is active reaches the agent after its next tool call; otherwise it waits for the next run's brief.
- **Approval scopes:** `always` keeps the action. `once` undoes it when the run that asked ends (egress rule removed, setting restored, secret deleted). `project` is offered when the ask is in a project's thread and for now behaves like `always`; it is recorded so project-scoped enforcement can come later.
- **Secrets (basic):** encrypted at rest, write-only, all in the agent's environment (scope "agent only"), readable by the agent with `assistant secret get` (counted). Values are redacted from everything control stores, and setting a secret scrubs it from stored history. The owner adds them on Tools & Secrets or through a secure-input card (a permission whose actions are secrets).
- **Uploads came forward from M3:** the composer attaches files, and control writes them into `/work/_inbox/<project|general>/` through a volume subpath mount. `/work` is otherwise read-only to control, and writes never follow symlinks. The files browser and shelf stay in M3.
- **Typed links:** `@project` and `#thread` in the composer insert `l0wagent://` links, and your messages render as sanitized Markdown so the links work. `/file` links wait for M3.
- **Suggestions are carried out by control** when accepted (rename, move, archive, merge, split, stale), with "moved here" system messages.
- **UI additions not in the mockup** (see `design/mockup/REVIEW.md`): a thread actions menu (rename, move, pin, archive), a Decline button on secure-input cards, and the project view's Asks and Activity tabs filled with real data.

## M3: Files
**Goal:** see and get what the assistant makes.
- **Storage split**: `/workspace`, `/work` (with `_inbox/`), `/cache` volumes.
- **Shelf**: live and snapshot items, kept versions, `assistant shelf add`.
- **Uploads** into `_inbox/` (control's only write path there).
- **Files browser**: `/workspace` and `/work`, previews, downloads, git history and diffs, "add to shelf".
- **Previews**: markdown, code, images, PDF, CSV, audio, video, 3D (STL/STEP/3MF), HTML and notebooks, with agent-made HTML on a **separate origin** in a sandboxed frame. Symlink-safe path resolution.
- The **assistant's web page** panel (port 8787).

**Done when:** the assistant shelves a script's output, it updates in the project's Files tab when the script reruns, and an uploaded file reaches the assistant.

**Status (2026-11-15): built, without a logged-in Claude account.** The fake runtime reads an uploaded CSV, shelves a script's output live with `--keep 3`, and reruns the script; the done-when flow is the browser test `web/e2e/m3.spec.ts`, with `control/tests/test_files.py` covering the browser, git history, the files origin and the shelf. Decisions along the way:
- **Shelf copies live in control's data dir** (`shelf/<item>/<n>`), never in the agent's storage. Control watches live items and stores a version when one changes (if the item keeps versions); a missing file marks the item missing, not removed.
- **Reading the agent's storage is symlink-safe:** every path is opened one component at a time with `O_NOFOLLOW`, and special files are refused. Git history comes from dulwich (pure Python), so control never runs `git` on the agent's repos.
- **The files origin** is a second port of control (`L0W_FILES_PORT`, 8001 in compose). The UI sends HTML, SVG, PDFs, images and media there through short-lived signed links scoped to one file, folder or shelf item; no cookies are used, every response carries a `sandbox` CSP (except PDFs, which browsers won't render sandboxed), and frames add their own `sandbox`.
- **3D previews:** STL and 3MF with three.js; STEP converted in the browser by occt-import-js (WebAssembly), loaded only when needed.
- **Attachments in thread history:** a reply run's brief and `assistant messages` list each message's attachments, so an upload still reaches the agent when an earlier run already delivered the message.
- **Not yet checked in Docker** in this pass: `compose.dev.yaml` now publishes the files origin; run the stack and `dev/isolation-test.sh` before calling M3 reviewed.

## M4: Budgets, wakeups and runs
**Goal:** the assistant runs itself within the budgets you set. This replaces nightly, review and turbo.
- **Providers and roles** (Claude subscription and Anthropic API; opencode waits for a key, see M8), the **usage ledger** with you-vs-assistant attribution.
- **Budgets**: allowance, reserve (80% weekly / 70% 5-hour), allowed hours, wakeup limits, allowed tiers, level presets and Boost, the **reply budget** and **promote-to-run** (approval card).
- **Wakeup planning**: `assistant wake plan|at`, `assistant budget`, control-side validation, the **fallback** wakeup (2 nights), the **sweep**.
- **Routines**: owner-created and agent-proposed, plus the built-in weekly review (on only with a Claude subscription).
- **Reviewer**: on by default in Monitor mode, with mode, tier rights, interval and budget share.
- **Stopping contract** (`IDLE:`) and the **job registry**.
- **Runs**: the timeline normalizer, the simple and detailed views, file-change tallies.
- **Prompts rewrite** (core, wakeup brief, reviewer) and the **new workspace seed**.
- **UI**: Calendar, Settings → budgets and levels / providers / roles / reviewer / standing instructions, both run views, long jobs.

**Done when:** a test instance runs unattended for a week within its budget, schedules a timed wakeup for a real event, and its runs read clearly in both views.

**Status (2026-11-16): built, without a logged-in Claude account.** The browser test `web/e2e/m4.spec.ts` picks a level, sets a standing instruction and wakes the assistant: the fake runtime checks its budget, asks the reviewer, registers a long job and plans its next wakeup, which shows on the Calendar. `control/tests/test_budgets.py` covers points, levels, Boost, the ledger, wakeup validation, the fallback, the sweep, routines, jobs, the reviewer's gate and tier changes, and **a simulated two weeks** in which a planning agent stays within its allowance; `test_m4_integration.py` covers a wakeup with the reviewer, a promoted reply and a run stopped at its budget. Decisions along the way:
- **Points** (owner): 1 pt = 0.1% of a Claude subscription's week, $0.10 on an API key. Levels Dormant 0 / Frugal 50 / Steady 150 / Busy 400 / Max 850 pts a week; each level also sets allowed hours, wakeups per day, gap, points per wakeup, tiers, sweep and fallback (`budgets.py`). The owner can override any of them; choosing a level clears the overrides; a Boost uses its level's limits as they are.
- **Measuring the assistant's use:** each model message's tokens are priced at API rates as they arrive (live `used`, so the monitor stops a run at its budget), then replaced by the runtime's own `total_cost_usd`. On a subscription, dollars become points through a calibration learned from how far the weekly meter moved during runs (starts at 2 pts/$). The owner's own use is the weekly meter minus the assistant's and chat use. **Unverified with a real account**: the calibration's starting value and how fast it settles.
- **Buckets:** Reply-now runs spend the reply budget (at most `REPLY_RUN_MAX_PTS`, 6, each); an approved promote moves the rest of the run onto the allowance; sweep runs spend only room below the sweep ceiling, on top of the allowance. Owner-started runs (Wake now) default to `MANUAL_RUN_PTS` (20) and aren't capped by the allowance; neither are wakeups the owner adds on the Calendar.
- **Fallback:** if nothing is planned in the next 48 hours, control plans one at 03:00 (owner's time, moved into the allowed hours) for 10% of the allowance (Steady: 15 pts) and tells the agent; any wakeup the agent plans replaces it.
- **Missed wakeups:** one run at a time; a wakeup that can't start within `WAKEUP_LATE_MINUTES` (30) is marked missed and the agent hears about it.
- **Routines** are owner-created or agent-proposed (a permission card whose action is the routine), plus the built-in weekly review 6 hours before the weekly reset. They keep their own schedule (not bound by allowed hours) but spend the allowance. Dormant skips them.
- **The reviewer** runs through the runner's new `/consult` (a second, read-only `claude -p`; no hook, secrets or agent token) and is ported from the old turbo reviewer: Monitor by default, watching every 10 minutes only when something new happened, at most 25% of a wakeup's budget, one conversation per day. Gate mode holds back `IDLE` (up to 3 rounds) and `claim done`. `LEVEL:` lines switch the worker's tier by interrupting and resuming the session. **Unverified with a real model**: how often it interjects and whether the tier switch's resume is smooth.
- **Jobs:** `assistant job start|progress|done`; logs must live under `/work` or `/workspace` and are tailed through the symlink-safe reader; the runner's `/procs` tells control when a job's process is gone (marked lost, the agent is told). "Don't interrupt" is recorded for M5's updates.
- **Prompts:** core, brief, reply, reviewer and the weekly review rewritten (placeholders archived in `prompts/archive/`); harness news announces the new commands. The workspace seed now has the full layout and a real manual.
- **Not done:** the planner model and the adaptive reserve (both "Later"); the utility role (stored, not used yet); the "now" sentence fallback; detecting detached processes as jobs.
- **UI additions not in the mockup** (see `design/mockup/REVIEW.md` #32–36).

## M5: Installable and shareable (first friends release)
**Goal:** a friend can install it from the README and keep it updated.
- **Prebuilt images** on GHCR (stable/edge), `compose.yaml`, the `compose.override.yaml` for host resources (GPU, memory, mounts).
- **Installer** (`./l0w install`) and the **first-run wizard**.
- **Updates**: the update check, `./l0w update`, waiting for idle, the update banner. The opt-in updater sidecar is optional here.
- **`l0w` CLI** with `ops` parity, for owners and their coding agents.
- **Installable web app**: manifest, offline cache and outbox, **web push** (with Tailscale HTTPS documented), notification settings (approvals and new-device logins on by default).
- **Docs**: install, operations, troubleshooting, Docker Desktop notes (with the self-test).

**Done when:** a friend installs on a clean Linux machine without your help, gets a push notification on their phone, and later updates without losing a run.

**Status (2026-11-17): built; not yet tried on a clean Linux machine or a phone.** The browser test `web/e2e/m5.spec.ts` covers the offline outbox (a message written offline is sent once when the connection returns), the cached threads and the notification settings; `control/tests/test_m5.py` covers the CLI with a device token, draining for updates, version comparison, control serving the built web app, which events notify, and logging the agent in to Claude through the server. Decisions along the way:
- **Images:** four on GHCR (`l0wagent-control` with the built web app, `-agent`, `-egress`, `-agent-web`), multi-arch. A `vX.Y.Z` tag publishes `:X.Y.Z` and `:stable` plus a GitHub release with that version's `CHANGELOG.md` section; every push to main publishes `:edge`. Versions follow the milestones until 1.0 (this is 0.5.0).
- **Installer:** `./l0w install` checks Docker, picks a free private sandbox subnet, writes `.env` (fresh tokens, mode 600) and `compose.override.yaml` (memory, NVIDIA GPU if present), pulls and starts. The browser wizard does the rest, including the agent's Claude login through the server.
- **Updates:** control checks GitHub's latest release every 6 hours and shows a banner with its notes (stable channel only; edge has no banner). Control has no Docker socket, so applying is `./l0w update` on the host: pull first, then turn on draining (through `docker compose exec control python -m l0w_control.hostctl`), wait for the current run and "don't interrupt" jobs, recreate, check health. Draining is a database flag with an expiry, so it survives the restart and can't strand the assistant; while it's on, no run starts and wakeups wait (they can be marked missed). No updater sidecar.
- **`l0w` CLI:** one stdlib-only Python file (`cli/l0w.py`), host commands (install, update, up/down, logs, claude-login) plus `ops` parity over the owner API with a revocable device token kept in `~/.config/l0w/config.json`.
- **Offline:** projects, threads, messages, the Inbox, shelves, status, budget, calendar and runs are cached in IndexedDB for 7 days (never `me`/`meta`); messages, new threads, answers and finished tasks go to an outbox and are sent in order with their idempotency keys. Approvals, secrets, settings, budgets and promote requests are online only.
- **Notifications:** web push signed with control's own VAPID key, sent straight to the browser's push service; it needs HTTPS (Tailscale HTTPS is documented). ntfy is the fallback for plain-HTTP installs. Approvals and new sign-ins notify by default; questions, tasks, messages and failed runs are opt-in; quiet hours hold back everything else.
- **Not checked in Docker** in this pass: build the images and run `compose.yaml` and `dev/isolation-test.sh` before calling M5 reviewed.

## M6: Chat, tools and the connector (plus opencode Go)
**Goal:** the 1:1 chat, Tools & Secrets, and outside chat services; and friends without Claude can run the assistant on an **opencode Go** subscription.
- **Models (owner feedback, 2026-11-17):** opencode providers have a list of enabled models, picked from the provider's catalog (models.dev, with prices); roles, wakeups and chats name a model and an effort directly instead of mapping onto haiku/sonnet/opus. The full multi-provider model registry is planned for M8.
- **Budget periods (owner, 2026-11-16):** each provider's budget runs per week (as now) or per month with a reset day; opencode Go defaults to monthly, with Go's own caps (any 5 hours ≤ 20% of the month, any week ≤ 50%) as guard rails, like the Claude reserve. Levels, the fallback, the sweep and the UI scale with the period.
- **Moved up from M8 (owner, 2026-11-16): the opencode adapter, for opencode Go.** The runner drives `opencode run --format json`; an `OpenCode` runtime adapter; an `opencode-go` provider (key in the vault, models per tier); mid-run delivery through an opencode plugin (or the CLI fallback); egress gates opencode's model host; a fake opencode runtime for tests. Zen and other opencode providers come later.
- **1:1 chat**: the in-control loop for API providers and the **chat-runtime sidecar** for Claude subscriptions; tools (read assistant data and the workspace, create threads and projects, post as the owner, wake the assistant); hand-off; cards for sensitive actions; independent chats.
- **Tools & Secrets**: secret scopes (agent-only default), **brokered MCP servers**, sandbox MCP registration, per-tool policy, the **GitHub preset**, **secure input cards**, guided setup from the chat.
- **MCP connector** at `/mcp` with OAuth 2.1 and scopes, plus the downloadable skill and the "open in app" link page. Reachable on the LAN/Tailscale until a hub exists.
- **UI**: Chats, Tools & Secrets (secrets, integrations, connected apps), Network page.

**Done when:** you plan something in a chat, hand it to the assistant as a new project thread, set up GitHub through a secure card, and use the connector from Claude Desktop.

**Status (2026-11-18): everything in M6 is built and tested with fakes: opencode Go, the 1:1 chat (key providers in control, the Claude subscription through the chat-runtime sidecar), budget periods, the mockup's run screens, the Network page, secret scopes, brokered MCP integrations with the GitHub preset and guided setup from the chat, and the MCP connector (OAuth 2.1, the skill, connected apps). Not yet checked against the real thing: GitHub's MCP server, Claude Desktop/claude.ai connecting, and the sidecar running real Claude Code in Docker.**

Tools & Secrets and the connector (2026-11-18). Decisions:
- **Secret scopes**: `agent` (every worker session; shown as "All projects"), `project:<slug>` (runs on that project's threads), `routine:<id>` (that routine's runs) and `integrations` (never in the sandbox; only control's brokered calls read it). The reviewer never gets values; neither do chats and the connector. `assistant secret list/get` see only what's in scope (`vault.py`; `control/tests/test_conversations.py::test_secret_scopes`).
- **Brokered integrations** (`integrations.py`, migration 0009): control calls the remote MCP server (streamable HTTP) with the secret as a bearer token, so the credential never enters the sandbox. The agent reaches each one at `/api/agent/mcp/<name>` with its token; the runner registers them in Claude Code's `--mcp-config` and opencode's `mcp` config. Tool policy: read-only tools (`readOnlyHint`) start allowed, the rest on ask; blocked tools aren't listed. An "ask" call files a permission with an `mcp_call` action and returns "asked as permission #N": **Allow once** lets that exact call (same tool and arguments, by hash) through one time; **Allow always** sets the tool to allowed. Calls are logged with redacted arguments; results are redacted. `control/tests/test_integrations.py` runs it against a fake MCP server.
- **GitHub preset**: GitHub's remote MCP server (`https://api.githubcopilot.com/mcp/`) and a fine-grained token saved as `GITHUB_TOKEN` with scope "Integrations only". It needs no egress rule: control makes the calls.
- **Guided setup**: the chat's `propose_integration` card shows the steps and the token page and takes the token in a password field; approving saves it (scope integrations), connects and syncs, and tells the model only the outcome (`control/tests/test_chat_integration.py`).
- **The connector** (`connector.py`, `api/connector_routes.py`, migration 0010): OAuth 2.1 with discovery (RFC 9728/8414), dynamic client registration (public clients, PKCE S256, redirect URIs over https or to loopback), the consent screen at `/connect` in the web app, 1-hour access and 30-day rotating refresh tokens stored as hashes; a replayed code revokes its grant. Scopes: read, write (including cards), wake. Each connected app gets its own chat, read-only for the owner, where its tool calls and cards appear; tools return `https://…/t/N` links. The skill is at `/connector/skill.zip`. `L0W_PUBLIC_URL` sets the issuer when the instance is reached through a proxy. `control/tests/test_connector.py`.
- **"Open in app" page: not built.** The web app is the app (`/t/N` opens the thread); an interstitial that tries `l0wagent://` only matters once a native app exists, so it's on the Later list.
- **The chat-runtime sidecar** (`chat-runtime/`): a stateless service on its own network (`chat`); egress lets that subnet reach only `api.anthropic.com:443`, with no lease, and control's guard lets it call only `/api/chat-runtime/*`. Per turn, control sends the chat as a transcript, the subscription's current token (read from the agent's login) and a one-turn token for `/api/chat-runtime/mcp`, which serves the chat's tools; Claude Code runs with its built-in tools off and no session persistence, in a fresh temporary home.

The 1:1 chat: `control/l0w_control/chat.py` (the loop, model clients, cards, hand-off) and `tools.py` (the tools, written once for the chat and the coming connector). `control/tests/test_chat.py` and the browser test `web/e2e/m6-chat.spec.ts` run it on a scripted model (`L0W_CHAT_FAKE=1`); the opencode Go client was checked against Go's real endpoint on a free model. Decisions:
- **Key providers run in control**: `anthropic-api` through the Anthropic SDK (streaming, adaptive thinking, the tier's effort, server-side refusal fallbacks; its content blocks are stored and replayed unchanged), `opencode-go` through Go's OpenAI-compatible endpoint with a `l0wagent/<version>` user agent and a stable `x-opencode-session` per chat, as Go asks. **Unverified:** the Anthropic path (no key here). **Open question (owner):** Go says it is "designed for OpenCode and other coding agents"; its docs neither allow nor forbid a self-hosted app's chat calling it directly.
- **The Claude subscription runs through the chat-runtime sidecar** (see below); without it configured, a chat on it says so and points to Settings → Providers.
- **Tools** read the assistant's data through control's own backend, write threads and projects as the owner ("via chat"), wake it with Reply now (the reply budget), and only *propose* secrets, levels, network rules and extra wakeups as cards; the owner's action adds a note the model reads (never a secret's value). Tool calls run in a worker thread, off the event loop.
- **Usage** is the owner's own: ledger rows `who='chat'` with the chat's id; the optional `chat_cap` stops a chat at its weekly cap. Go prices come from models.dev (cached a day; a cautious fallback price when it can't be read).
- **Hand-off is the chat's proposal (owner, 2026-11-17)**: `propose_handoff` picks the target (a new thread, a new project, or an existing thread) and the mode (`transcript`: the whole chat attached through `_inbox/` under its message; `message`: only a self-contained brief it writes); the owner approves the card. The header's "Move to the assistant" and "Ask the assistant" are gone; "Pull in a thread" (read-only context) stays.
- **Settings help (owner, 2026-11-17)**: `read_settings` and `propose_settings` (`chat_settings.py`) let the chat help tune budgets, levels and limits, periods and caps, providers' models, roles, the reviewer, standing instructions and notifications; a "settings" card lists each change before → after, and only the owner's approval applies it, through the same backend methods as the Settings screens. Secrets, keys and accounts are never settings here.
- **The user guide**: `control/l0w_control/guide/*.md` (getting around, the assistant, budgets, providers and models, chats, files and tools); the chat's `help` tool lists, reads and searches it. Keep it current when the UI or behavior changes.
- **General threads (owner, 2026-11-17)**: the sidebar shows the three most recent General threads (plus the open one and unread ones) and a subtle `···` to the **General** screen (`/general`): all of them, searchable, open or archived.

Budget periods: `Budgets.week()` now returns the provider's period (a month from `reset_day` when configured); level presets scale to it, an owner-set allowance doesn't; `cap_reason` holds back new runs (not Reply now) past the 5-hour or 7-day share. Covered in `control/tests/test_budgets.py`.

The Runs list and the run screen were ported from the mockup's RUNS LIST and RUN (a summary, with the full timeline behind "Open full timeline →"); `web/e2e/m1.spec.ts`, `m4.spec.ts` and the opencode test follow the new labels.

The opencode Go part: Phase 0 ran against opencode 1.18.31 on opencode Go's free models: `opencode run --format json` (stdin must be closed, or it waits for more input), resume with `--session`, the system prompt as a config-defined agent, `--auto` for no permission prompts, and a plugin's `tool.execute.after` appending to a tool's output, which the model reads. `control/tests/test_opencode.py` covers the adapter, the runner's result line, tier mapping, and a Go-only stack (gate refusing unknown Claude usage) running a wakeup and a Reply now that hears the owner's answer mid-run; the browser test `web/e2e/m6-opencode.spec.ts` saves a key, edits the tier models, moves the worker and wakes it. Decisions:
- **The runtime is per session**, chosen by the run's provider (`claude-code` or `opencode`); the runner gets it in the session request. opencode writes no final result line, so the runner appends one in Claude Code's shape (last reply, steps, summed cost and tokens) and control's handling of results is unchanged.
- **Tiers keep Claude's names.** On opencode Go each of haiku/sonnet/opus maps to a model the owner picks (defaults: deepseek-v4.1-flash, deepseek-v4-pro, glm-5.3), and the effort to the model's closest variant. Roles, levels and wakeup validation are unchanged.
- **Usage:** opencode reports each step's cost at the catalog price; 1 pt = $0.10, as on an API key. Free models cost nothing. Go's own plan limits aren't read (no meter is known); the gate only checks that a key is saved. **Unverified:** what happens when a Go plan limit is hit mid-run.
- **Mid-run delivery:** `agent/runner/opencode-plugin.js` runs the same `assistant-hook` after every tool call and appends its text to the tool's output.
- **The reviewer** runs on its own provider's runtime (opencode with `edit` denied and no plugin).
- **Egress gates `opencode.ai`** like `api.anthropic.com`: model access only under a run's lease.
- **Setup:** the wizard offers "Use opencode Go" next to the Claude login; it moves every role onto Go. The budget overview lists the worker's provider first, and the level and Boost controls act on it.
- **Fake runtime:** `agent/runner/fake_opencode.py` wraps `fake_claude.py`, so every scenario also runs in opencode's event format.
- **Not checked in Docker:** the image installs `opencode-ai@1.18.31` from npm; build it and run one real session through egress before relying on it.

## M7: Migrate your instance (timing is yours)
Once M5 (and ideally M6) work, move the current assistant over as planned in [migration.md](migration.md): export, fresh instance, legacy folder, archived threads, the re-setup run.

**Status (2026-11-18): built.** `./l0w migrate --from <old dir> --stop-old` (cli/l0w.py) stops the old stack (keeping its volumes), runs `cli/migrate_export.py` in a throwaway container to write `/work/_legacy/` (the workspace with its git history, the old home without caches and venvs, and the control export as JSON and Markdown; read-only for the agent), copies the Claude login, pipes the secrets (plaintext in the old database) straight into the vault, and runs `hostctl import-legacy` (`legacy.py`): one archived thread per old project plus General, with questions, permissions and tasks as notes; the old egress rules; and a pinned "Set yourself back up after the move" thread carrying the re-setup brief (`prompts/resetup.md`). Each import step runs once. Tests: `control/tests/test_migrate_export.py`, `test_legacy.py`.

## M8: Extensions
- **Extension SDK v1 with UI support**: everything in [server-platform.md](server-platform.md#extensions), including what hub-service extensions will need (gateway calls, background jobs, managed folders, Inbox and thread types). Plus `extensions/AGENTS.md` and `docs/EXTENDING.md`, and one example extension.

**Done when:** a coding agent, following only the guide, builds a small extension with a page and an agent command, and it survives an update.

**Status (2026-11-18): built.** More opencode providers and the model registry moved to M9; the desktop app moved to Later (owner, 2026-11-18). Not yet done: the "done when" trial itself (a fresh coding agent building one from `docs/EXTENDING.md` alone) and a check in Docker that the read-only `./extensions` mount and the managed folders work there.

Extension SDK v1 (2026-11-18). `control/l0w_control/extensions.py` (discovery, loading, isolation, dispatch, cards, folders), `sdk.py` (the context an extension's `setup(ext)` gets: the only API it may use), migration 0015; the guide is `docs/EXTENDING.md` with `extensions/AGENTS.md`; the example is `extensions/examples/plantlog` (a page, a sidebar section, a project tab, an Inbox card kind, a previewer, settings, a prompt fragment, a routine, two agent commands, a background job, a managed folder). Tests: `control/tests/test_extensions.py`, the browser test `web/e2e/m8-extensions.spec.ts`. Decisions:
- **Where**: `extensions/<name>/extension.toml` next to `compose.yaml`, mounted read-only into control at `/app/extensions` (`L0W_EXTENSIONS_DIR`). Git sources are pinned to a commit in `extensions.toml` and fetched by `./l0w extensions sync`; `./l0w extensions list|enable|disable|rescan` mirror the Settings page. Only `AGENTS.md`, `README.md` and `examples/` are tracked in the repo.
- **Found extensions start off**; enabling is the owner's action. A manifest that doesn't parse, an incompatible SDK major, or an exception in `setup` disables it with the error shown; errors in routes, hooks and jobs are recorded (500 `extension_failed` for a route) and it stays on.
- **Routes**: owner `/api/ext/<name>/…` (the owner dependency, the guard's CSRF header rule), agent `/api/agent/ext/<name>/…` (the guard's sandbox + agent-token rule). Both are mounted dispatchers, so enabling and disabling need no restart. `GET /api/agent/ext` lists enabled extensions and their commands for `assistant ext`.
- **No DB access**: the SDK gives a per-extension JSON store (`extension_kv`, redacted), its declared settings, threads (create, notes as system messages labeled with the extension), projects, runs, `vault.has`, Inbox cards (`extension_cards`; the owner resolves, the extension hears `extension_card_resolved`), managed folders, notifications, live events (`type: extension`), event hooks (run started/ended, wakeup planned, message posted, ask decided, file shelved) in a worker pool, and background jobs (≥ 30 s).
- **Managed folders live under `/work/_inbox/_ext/<name>/<folder>/`**, inside control's existing writable `_inbox` mount: a separate `/work/_ext` subpath mount could race the agent creating it on existing volumes. Writes never follow symlinks or hard links.
- **Prompt fragments** (system, wakeup, reviewer, chat), capped at 6,000 characters each, under "## Extensions"; control adds each extension's commands and folders to the system fragment.
- **Routines** from the manifest are rows with `builtin = ext:<name>:<key>`, off by default, following the extension on and off while keeping the owner's choice. **Presets** join Tools & Secrets as `<name>-<id>`.
- **UI**: ES-module web components. The app imports the module (`/api/extensions/<name>/ui/…`, owner-only, with the version in the URL), creates the element, sets `el.l0w` (`api`, `on`, `navigate`, `theme`) and `el.context`, then attaches it. Slots: pages (`/x/<name>/<path>`, in More), sidebar sections, project tabs (`?tab=ext:<name>:<id>`), run widgets, Inbox cards, previewers, thread types (`threads.type = ext:<name>:<type>`), settings panels; Settings → Extensions lists them with errors, settings forms and commands. Extension UI code runs with the owner's session: it's owner-installed code, and the guide says to escape everything.
- **Hub calls** (`ext.hub`) are in the SDK's shape but raise `HubUnavailable` until a hub exists.

Owner requests during M8 (2026-11-18):
- **Enter sends** in every composer, touch devices included; Shift+Enter (or Alt) is a new line (`web/src/components/sendKey.ts`; the 1:1 chat uses it too).
- **Waiting for the owner's reply**: each wait gets the full `HOLD_MINUTES`, and the time spent waiting no longer counts against the run's wall-clock limit (the deadline moves by it; migration 0016). Before, a wait was clipped to the deadline, so late in a Reply-now run the window shrank or never opened. `HOLD_MAX_ROUNDS` defaults to 10 (was 3).
- **Settings → Advanced** shows the tuning knobs without a screen of their own (`config.ADVANCED`; `GET/PATCH /api/settings/advanced`); the 1:1 chat proposes them as `advanced.<KEY>`. Left out on purpose: `USAGE_UNKNOWN_POLICY` (the gate fails closed; only the host's environment loosens it), `DEFAULT_TIER`/`REPLY_TIER` (roles), the reserve and sweep (Budgets).
- **Use the whole budget** (`USE_WHOLE_BUDGET`, on by default): the old assistant's use-it-or-lose-it mindset, which kept it from ending runs early. It picks the system prompt's "When to stop" section (`prompts/stopping_use_it.md` or `stopping_planned.md`), the reviewer's end-of-run rule (`reviewer.STOP_TEXT`: "the default is no") and the nudge's text; with it on, an `IDLE:` with budget left is nudged too. The nudge runs up to `NUDGE_MAX` (2) times while more than `NUDGE_MIN_LEFT_PCT` (15%) is left (was once, above 25%). Old prompt text: `prompts/archive/2026-11-18-use-it-or-lose-it/`. Also built at the owner's request: **the reviewer's orientation** (`prompts/reviewer_orientation.md`: the first turn of each new reviewer conversation reads the workspace and gets the owner's recent messages, open claims, waiting asks and planned wakeups from control, and keeps a ranked list of next tasks it hands out on `done`, `ask` and an early end), **the reviewer protocol as mandatory** (`core.md`; the reviewer interjects when `start`/`done` are skipped) and **no stop rule of the agent's own** (the seed `CLAUDE.md`; the reviewer flags a contradicting one). Old text: `prompts/archive/2026-11-18-reviewer-orientation/`. Still waiting for the owner: end reviews in Monitor mode and a failing reviewer counting as "not yet" (now it counts as agreement), and projected unspent budget at the reset.
- **Standing instructions for the reviewer**: a second text (`reviewer_text`), only in the reviewer's system prompt; the chat proposes it as `reviewer_instructions`.

## M9: More providers and the model registry (owner, 2026-11-18: moved out of M8)
- **More opencode providers** (Zen and other API providers); the opencode Go adapter itself moved to M6.
- **The model registry (owner, 2026-11-17)**, for instances with several providers that each offer many models. One registry across all connected providers: each provider's catalog (names, prices, context, efforts, tool use, privacy and training flags), synced and searchable; the owner enables models, and can name **model groups** ("fast", "smart", "cheap code") that pick a model per provider with **fallback chains** (a provider is out of quota or down → the next). Roles, levels, routines, chats and the agent's `--tier` refer to groups or models; levels allow groups or a price ceiling instead of Claude's tier names; budgets price every model from the registry. One settings page shows all providers' models side by side, with what each role uses. M6 lays the groundwork: each opencode provider has a list of enabled models picked from its catalog, and roles, wakeups and chats name a model directly (`opencode-go/glm-5.3/high`).

**Done when:** an instance with opencode Go and a second opencode provider shows both providers' models on one page, a role names a model group, and a run falls back to the other provider when the first is out of quota.

## Providers track
Decided 2026-11-16 ([wakeups review](../review/2026-11-16-wakeups-and-providers.md), [agents-and-runs.md](agents-and-runs.md#several-providers-planned)). It makes a second provider useful, and it absorbs the first part of M9's model registry. It can run alongside M9; each step ships on its own, with a harness-news entry.

| Step | Delivers | Done when |
|---|---|---|
| P0 | **Real-account tests**: a smoke suite of five scenarios, and the model proxy's Phase-0 test | The "unverified" notes above are each confirmed or turned into a fix; the proxy is a yes or a no |
| P1 | **Dollars for arithmetic**; warnings at 75% and 90%; the early-end nudge; `IDLE:` on the last line | A run on Claude with a reviewer on opencode Go adds up correctly; a run cut off at its budget had two warnings first |
| P2 | **Schedule and pools**, the instance-wide level, the budget settings screen | Two providers both show a plan on the Calendar |
| P3 | **Groups and routing**, Reply now included; `assistant budget` shows every pool; calibration per family | With the subscription at its reserve, a planned wakeup runs on the second provider |
| P4 | **The model proxy** (if P0 said yes) | No provider credential in the agent container; the ledger matches the provider's own numbers |
| P5 | **Continuations** and limit handling | A run that hits a provider limit finishes on another |
| P6 | **Event and conditional wakeups** | A wakeup starts when a registered job ends, and another is skipped by its check script |
| P7 | **Delegates** | A run on a strong model hands a reading task to a cheap one and uses the result |

---

## The hub (started 2026-11-17)
The owner said to start the hub. Its stages (H1–H7) and their done-when checks are in [hub-development.md](hub-development.md); progress is tracked there. Hub services themselves are built in a separate repo. The SDK was built in M8 (owner, 2026-11-18); hub services' extensions use it.

## Later: not started until you say
- **More providers** (Google AI Studio, OpenRouter, local models), the planner model, the adaptive reserve.
- **The desktop app** (owner, 2026-11-18: set aside; was M9): the Tauri app per [ui.md](ui.md#desktop-tauri), with the connect screen, device token, the cached server UI, native notifications, tray, `l0wagent://` links, drag-and-drop and CI-built unsigned installers. Together with it, the **"Open in app" link page** for the connector's links. The installable web app covers desktop use until then.
- The extension catalog, the CAD visual diff, the desktop app starting a local Docker stack.
- **Backups** (`./l0w backup`, encrypted, restore tested in CI): no longer optional once a hub is joined, since the instance key and the friends list live there. Worth doing before friends rely on an instance at all.
- **Interactive writeups** (owner, 2026-12-02: pinned, to come back to): the assistant writes research writeups as a
  web page instead of a markdown file (charts, interactive widgets, ML results), shown safely in the UI. Related to,
  but separate from, tool pages that talk to the agent's container (being designed now).
- The **breached-password check** at login and setup (k-anonymity range API), deferred from M1.
- **Review of 2026-11-16** ([docs/review/](../review/README.md)): bugs with their fixes (none applied yet), the hub review and the wakeups redesign (both accepted and folded into the plan), and feature ideas (proposals).

### Seams to keep while building the early milestones
So the later work doesn't need rewrites:
- Auth modes with room for **signed requests** (`/api/peer/*`, `/api/hub/*` reserved; `/s/*` to be reserved for published services).
- `/api/meta` **capabilities**, so features can be switched on when a hub advertises them.
- Message `sender` and thread types that can grow (peer, email).
- UI **extension slots** (sidebar sections, pages, Inbox card types, thread types, previewers, settings panels) used by the core screens themselves.
- `/work/_inbox/` subfolders reserved for email and peers.

### UI follow-ups from the 2026-11-16 audit
Found during the dropdown/Escape work; kept here so they don't get lost.
- **Done (2026-11-16):** the dropdown regressions, the Select/Combo/Palette/dialog accessibility pass, the Calendar switch and aria work, number-spinner CSS, the CSS and Escape fixes, custom date/time pickers (`DateTimePicker`, used in Calendar and the notification quiet hours), the 24/12-hour time setting (Settings → Appearance), the thread empty state, sticky thread header, resizable project files panel, shelf copy menu, and the security card without a comment note.
- **Pending: browser coverage.** No e2e opens the wizard's timezone dropdown (the control is in `Setup.tsx`, and the wizard test in `m1.spec.ts` continues past it), and Select's outside-click, Tab and focus behavior is covered only by Vitest (`select.test.tsx`).
- **Pending (if the owner wants it): sync the time-format preference across devices.** It's per-browser like the theme (`web/src/app/timeFormat.tsx`) until there's a server-side setting.
- **Needs an owner decision: "Allow for project" on a permission.** The approval records the scope, but nothing limits it to the project: it behaves like "always". Either hide or relabel it, or implement project scoping.

Backend and docs audit, fixed (confirmed in the tree): guide `{level}` placeholders, README and plan status, install.md tier names (haiku/sonnet/opus), guide pages that described unbuilt pages (Integrations, the connector), the guide's budget-period wording, the CLI no longer hard-coding the provider (`worker_provider` in `cli/l0w.py`), and a root `.dockerignore`. Also fixed: `./l0w compose up|down|restart|ps` no longer crash (only `logs` reads a service), the schemas' and tools' budget wording says "period" instead of "week", the runner's docstring lists every endpoint, and `assistant wake plan` lost its dead `--check` flag (plain `wake plan` prints the check).

## Risks to watch
- **Claude Code's headless interface changes**: keep the adapter thin, and pin the CLI version.
- **Usage measurement**: agent-only attribution needs calibration. Start simple (per-run deltas with token counts) and refine in M4.
- **Docker Desktop isolation** may differ from Linux: the self-test must catch it before friends rely on it.
- **opencode is new**: the adapter arrives in M6 for opencode Go; until then everything assumes Claude Code, with the adapter interface kept honest.
- **Scope creep**: anything not in the current milestone goes into this file's later list, not into the build.
