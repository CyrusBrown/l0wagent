# Changelog

Each release's section becomes its GitHub release notes, which the app shows in the
"Update available" banner. Versions follow the milestones until 1.0.

## Unreleased

- Settings → Advanced → System has an **Update channel**: stable (releases) or edge (every build of main). On edge the
  update banner offers the newest build with the commits it adds, and **Update now** installs it. Switching back to
  stable waits for the next release. On edge, a change to `compose.yaml` still needs `git pull` on the server.
- **Shared memory across all providers.** Claude Code's private auto-memory is disabled so every runtime (Claude Code,
  OpenCode, Antigravity CLI, 1:1 chat, and the reviewer) reads and writes `/workspace` (`NOW.md`, `notes/`, `journal/`).
  Runs receive an automatic memory snapshot, `assistant search` and 1:1 chat search now index `/workspace` markdown
  files via FTS5, `assistant memory` provides `list|read|save|search` (with duplicate-note detection on save), and
  compaction hooks (`PreCompact` / `SessionStart(compact)` on Claude Code, `experimental.session.compacting` on
  OpenCode) preserve live run context and shared-memory pointers across compaction. A built-in weekly `memory_review`
  routine runs automatically on monthly providers.
- **Loop & stall detector** (Settings → Advanced → **Loop detector**): detects repeated tool calls, consecutive errors,
  oversized tool output, and budget spent without visible progress, nudging the agent (and optionally waking the
  reviewer) with full tuning knobs in Advanced settings. Non-empty hook deliveries now carry a 1-line live budget &
  time-remaining footer, and runs get a soft wrap-up warning near their budget or deadline.
- **Zero-cost reminders, auto-reply, and smarter wakeups:** `assistant remind at|list|cancel` posts reminders to you
  without spending a run; threads have an **Auto-reply** toggle (`off`, `1h`, or `always`); `assistant wake at --if SCRIPT`
  runs a cheap pre-check before starting a run; `assistant job start --wake-when-done` wakes the assistant when a long
  job exits (and dead jobs are surfaced with log tails in "Since your last run").
- **Run brief inspector, project briefs, and capability sheet:** the Run screen now includes a collapsible
  **See what it was told** inspector for the exact brief and system prompt; active project docs in `projects/<slug>.md`
  are automatically included in briefs; and `assistant can` prints a compact capability sheet.
- **Force stop on runs:** clicking **Stop** (on the Run screen or topbar) asks the run to finish cleanly and switches
  the button to **Force stop**, which immediately kills the session (`SIGKILL`) and revokes its provider lease (also
  available as `./l0w stop <id> --force`).
- Fixed: Google AI Pro (`agy`) sign-in detection now checks `~/.gemini/antigravity-cli/antigravity-oauth-token` (falling
  back to `~/.gemini/jetski-standalone-oauth-token`), fixing OAuth login timing out on `agy` 1.5.23's onboarding screen.
- **Provider-neutral workspace manual (`ASSISTANT.md`):** the assistant's manual in `/workspace` is now `ASSISTANT.md`
  (existing workspaces migrate automatically from `CLAUDE.md` on startup while preserving git history) and is loaded
  explicitly on Claude Code, OpenCode, and Antigravity CLI.
- Fixed: Antigravity CLI (`agy`) reviewer turns no longer get cancelled when running read-only shell commands (removed
  `--mode plan`, added `--dangerously-skip-permissions` alongside OS-level `reviewer` user isolation), empty reviewer
  replies are logged as errors instead of blank `Reviewer:` rows, and `agy` tool cards now appear when the tool starts
  (keeping tool and reviewer timeline entries in chronological order).
- **Antigravity CLI mid-run delivery hooks:** registers a global `PreInvocation` hook in `~/.gemini/config/hooks.json`
  pointing at `assistant-hook` so owner messages, ask answers, reviewer interjections, loop warnings, and wrap-up
  reminders are injected between turns on Google AI Pro runs instead of staying queued.
- Fixed: Antigravity CLI (`agy`) runs now record per-step token usage live on each `agent_response` step (and reconcile
  the session total on `result` without double-counting), so the live budget bar, wrap-up reminder, and budget stop
  trigger fire during the run instead of jumping at the end.
- Fixed: reviewer context and mid-run updates now include both owner messages and assistant replies in chronological
  order so the reviewer doesn't ask the assistant to re-answer questions it already replied to.

## 0.8.1

- **Hubs.** Your assistant can join a hub: it gets its own hostnames on the internet without opening a port at home
  (Settings → Hub). Joining needs your authenticator app or a passkey. A new `gateway` container holds the instance's keys
  and never hands them out, and a `tunnel` container connects out to the hub. The hub itself runs on Cloudflare (`hub/`),
  and the protocol is in `protocol/`. Also new: the files app on its own hostname, safe previews (PDFs, SVG as images),
  device tokens limited to full, CLI or read-only access, and encrypted `./l0w backup` and `./l0w restore`.
- **Friends.** On a hub, you can add other people's assistants as friends with a friend code. Messages between instances
  are end-to-end encrypted. Files can be sent both ways, a friend can ask to wake your assistant, and you choose what
  friends see about what it's up to. A spend breaker stops friends' activity from using up your points (the Friends
  screen; the agent gets `assistant` commands for it).
- **Hub services.** A hub can offer services, the first being a shared board and shared spaces. Settings → Hub lists
  them with a switch for each; the assistant calls them with `assistant hubnet`, and extensions can use them (SDK 1.2).
  Everything a service sends is treated as untrusted. A hub no longer offers "own URL" membership.
- **Google AI Pro** is a new provider. Each provider has its own point limits, period and caps. A planned wakeup can
  name a provider (`assistant wake at --provider`), and **Wake now** takes a goal for that run, plus the reviewer's
  instructions, mode and model, a duration and when to stop.
- **The 1:1 chat** opens at the latest message, keeps text you haven't sent when you leave, and queues messages you send
  while it's replying (you can remove one before it goes). Messages are easier to read: short paragraphs, lists, and
  tables, which now render.
- **Signing in to Claude again** from Settings → Providers. The card notices when Anthropic turns the login down
  (or a login file has no token) and offers the sign-in.
- **Runs work more like the old assistant's:** on the Max level, control paces wakeups through the week (see "Pacing
  on the Max level" in the assistant's news). The agent is reminded to write run notes. The reviewer sees your new
  messages, and staying silent no longer counts as agreeing. You can give bonus points (Settings → Budget). The Runs
  screen shows how each run ended, and a shelf item shows the run that last updated it.
- Fixed: the live cost estimate priced Claude above its current list prices (about 45% over), so runs stopped before
  their budget was used.
- Fixed: extensions' managed folders could be read half-written; writes are now atomic.

- Google AI Pro now runs on Antigravity CLI (`agy`, pinned to 1.5.23) instead of Gemini CLI, with Gemini 4 Hydrogen, Neon,
  Carbon and the Orchestrator models and their effort levels. Sign in again under Settings → Providers: the old Gemini CLI
  login isn't used. agy's own self-update is off; updates come with the image.
- Google AI Pro: added Gemini 4 (Hydrogen, Neon, Carbon) and Gemini 3 models and pricing to the model catalog, and switched the Budgets & levels provider selector to a dropdown.
- Fixed: adding Google AI Pro failed with "no sign-in link from `gemini`". The Gemini CLI had no login method set, refused
  untrusted folders and won't do a manual Google login headless; the runner now sets those up and shows the real sign-in link.

- New `ops` container: installs extensions at a pinned commit from a git URL (the web UI will call it; `extensions/.ops.toml`
  records what it installed, and `./l0w extensions sync` reads that file too). `./l0w install` now asks whether the web UI
  may also update this install (default no): that starts `ops-docker`, the one container with the Docker socket, which can only
  pull this project's images and start the updater. Change it later with `./l0w ops enable-updates` or `disable-updates`.
  `./l0w update` adds the new tokens to an older `.env` by itself and gains `--no-drain`.
- Update from the app: with updating from the web turned on (`./l0w ops enable-updates`), the update banner has **Update now**.
  The assistant finishes what it's doing first (up to an hour; Settings → Advanced → System), then the app updates and restarts
  by itself, and the banner and a notification say how it went. Settings → Extensions can **Install from git** (pick a branch or
  tag; the one commit it points to is installed, off until you turn it on) and remove what it installed. Settings → Hub lists the
  hub's services with their switches; a service's extension has its own switch and is installed for you, and a newer commit from the
  hub is applied and logged, or waits for your OK in the Inbox if you turn on "Ask before a hub updates its extensions".
- Hubs: when your hub offers the faster `cloudflared` connection, the tunnel container uses it (Settings → Hub,
  on by default) and falls back to the normal tunnel by itself if it stops working.
- Hubs: the join screen previews your hostnames as you type a name, and a name-bound invite fills in the name and locks it.
- Fixed: runs were charged far too many points. Claude Code reports a conversation's running total, and a run resumes its
  conversation for every step (the reviewer keeps one a day), so each step was charged everything before it too. Each
  turn now counts only what it added. Points recorded before this update stay as they were.
- Fixed: over a hub, chat replies could stop after their first words until a refresh (the live stream now tells
  Cloudflare not to compress it, which held small updates back).
- Fixed: push notifications never reached iPhones, iPads or Safari. Apple refused them because of the made-up contact
  address they were signed with; they're now signed with your public URL (your hub hostname).
- Fixed: a bare `l0wagent://thread/20` in a chat or agent message now shows as a link ("thread #20").
- Hubs: after an internet outage, the faster `cloudflared` connection switches itself back on (and checks every 15 minutes
  that it still is). From hub-0.4.0, a hub moves your hostnames back to the normal tunnel while your server can't be
  reached, so visitors see an "offline" page instead of a Cloudflare error.
- Fixed: a project with a long name lost its "›" (open the project) in the sidebar; the name now shortens instead.
- A running run has a "+10 pts" button beside Stop to give it more points.
- After an update, while the agent computer reinstalls its tools, runs wait with a note ("still setting up") instead of
  failing, and Settings and Home say it's setting up instead of "unreachable".
- Fixed: the authenticator app's QR code didn't show. Edge builds now report a version a hub can compare
  (`0.8.0-edge.<commit>`), so a hub no longer turns them away as too old.

## 0.8.0

- Extensions (SDK v1): put an extension in `extensions/<name>/` next to `compose.yaml` and switch it on in
  Settings → Extensions (or `./l0w extensions …`). They can add pages, sidebar sections, project tabs,
  Inbox cards, file previews, settings, routines, integration presets, prompt text and `assistant ext`
  commands. A broken one is switched off with its error shown. Guide: `docs/EXTENDING.md`; example:
  `extensions/examples/plantlog`.
- "Use the whole budget" (Settings → Advanced, on by default): a wakeup keeps working on the backlog
  instead of stopping when its planned work is done, and is told to carry on (twice by default) if it
  stops early; in Gate mode the reviewer's default answer to ending early is no.
- Waiting for your reply: each reply restarts the wait, the wait no longer counts against the run's
  time limit, and a run may wait for up to 10 replies (was 3).
- Settings → Advanced: the wait length, time limits, Reply-now and Wake-now budgets and other tuning
  knobs; the 1:1 chat can change them too.
- Standing instructions have a second box only the reviewer reads.
- The reviewer orients itself at the start of each conversation (the assistant's workspace, your recent
  messages, open claims) and hands the assistant concrete next tasks; the assistant must tell it when it
  starts and finishes each piece of work.
- More settings in Settings → Advanced (and through the 1:1 chat): the reviewer's Gate rounds, the
  fallback wakeup's hour and how many empty nights trigger it, how far ahead wakeups may be planned,
  brief list sizes, open asks per run, ask notifications per hour, upload, snapshot and folder-download
  limits, chat steps and reply length, the integration timeout, the lost-contact timeout and sign-in
  history retention.
- Budgets → level limits: changes are a draft with Save and Discard, the "You customized…" banner is
  gone (a "Modified from <level>'s defaults · Reset to default" line replaces it), and the sweep
  window can be changed.
- Enter sends in every message box, phones included; Shift+Enter is a new line.
- Long jobs past their estimate say so, instead of "expected in 1 minute".

## 0.6.0

- `./l0w update` no longer stops when the registry lacks one of the images (issue #2): it keeps a copy
  already on the machine and only stops, before changing anything, if an image is nowhere. It also
  says when the folder's checkout isn't the release the images come from, and how to match it.
- This release publishes the chat-runtime image as `:stable` (0.5.0 predates it).
- `./l0w migrate --from OLD_DIR` moves the old assistant into this instance.
- Runs no longer report "Lost touch with the agent computer" while a session is just quiet, and a
  quiet run can't be given up on after 10 minutes (issue #1): the runner sends a heartbeat on a quiet
  log, and an idle reconnect isn't counted as lost contact.
- The 1:1 chat: on an Anthropic API key or opencode Go, with tools that read your assistant's threads,
  runs and files; it can attach files, propose settings changes and hand work to the assistant (you
  approve each on a card), and answers how-to questions from a built-in guide.
- Monthly budgets with spending caps (opencode Go's default); opencode providers' models are a list
  you pick from the catalog, and any model can be used in a chat.
- The UI matches the mockup more closely (layouts, type, spacing, colors, motion); General threads
  overflow to their own screen; settings save as you change them; the reviewer's mode is a slider;
  providers are added from a searchable popup; a copy button for files.
- The app's own dropdowns replace the browser's native selects, and Escape closes popups and menus.
- Custom date and time pickers replace the system ones in the Calendar and notification quiet hours.
- Settings → Appearance has a 24-hour or 12-hour time setting (kept in this browser).
- Threads: an empty thread says so, the header stays put while you scroll, the project files sidebar
  no longer overflows and can be resized, and a file's copy menu is on the shelf too. The security
  card no longer offers "+ Add comment". The Files copy popup no longer overflows the window.
- A Network page (egress rules and the request log), also a "Network rules" tab in Tools & Secrets.
- Secrets have scopes: all projects, one project, one routine, or "Integrations only" (never in the
  assistant's environment). The reviewer, chat and connector never get values.
- Brokered MCP integrations: connect a remote MCP server (control holds its token), with a per-tool
  policy (Allowed, Ask or Blocked; Ask tools make a permission each time) and a GitHub preset.
- Guided GitHub setup from the chat: a secure card takes the token and connects it, and the chat
  only hears the outcome.
- The MCP connector at `/mcp`: OAuth 2.1 with a consent screen, connected apps (each with its own
  chat, revocable) and a downloadable skill for the outside model.
- 1:1 chats on the Claude subscription, through a chat-runtime sidecar that control calls per turn.

## 0.5.0

First friends release (M5).
- Install with `./l0w install`; update with `./l0w update`, which waits until the assistant is idle.
- The web app is installable, works offline (cached threads and an outbox), and sends push notifications.
- The `l0w` CLI covers what the old `ops` script did, for you or a coding agent on the host.
- No Claude subscription needed: the assistant can run on **opencode Go** (open models through
  opencode). Choose it in the setup wizard or add the key under Settings → Providers.

## 0.4.0

Budgets, wakeups and runs (M4): points, levels and Boost, the assistant's own wakeup plan with
fallback and sweep wakeups, routines with the weekly review, the reviewer, long jobs, the Calendar.

## 0.3.0

Files (M3): the file browser, project shelves with live items, previews, the assistant's web page.

## 0.2.0

Conversations (M2): projects, threads, asks, claims, suggestions, Reply now, secrets.

## 0.1.0

The core platform (M1): accounts, runs that survive restarts, the usage gate, egress.
