// l0wagent's opencode plugin:
// 1. Mid-session delivery (`tool.execute.after`): runs `assistant-hook` after every tool call
//    to surface new owner messages, answers, decisions, and run/wrap-up reminders.
// 2. Compaction resilience (`experimental.session.compacting`): preserves pointers to the
//    shared /workspace memory files and reminds the summary to retain unsaved facts & state.
// It must never break a session: any failure leaves output untouched.
import { spawnSync } from "node:child_process"

const HOOK = process.env.L0W_HOOK || "/usr/local/bin/assistant-hook"

const COMPACT_CONTEXT = [
  "Shared memory lives in /workspace (this survives compaction and is shared across all providers):",
  "- /workspace/ASSISTANT.md (manual), /workspace/NOW.md (current handoff), /workspace/knowledge/INDEX.md and /workspace/knowledge/user.md (durable facts).",
  "- Preserve in the compaction summary: active claims/thread IDs, exact file paths, decisions made, and any newly learned facts or progress not yet written to NOW.md, journal/, or `assistant memory save`.",
  "- After compaction, check NOW.md and save any durable facts immediately so nothing is lost if the run stops.",
].join("\n")

export const L0wDelivery = async () => ({
  "tool.execute.after": async (_input, output) => {
    try {
      const r = spawnSync(HOOK, [], { input: "{}", timeout: 10000, encoding: "utf8" })
      const out = (r.stdout || "").trim()
      if (!out) return
      const text = JSON.parse(out)?.hookSpecificOutput?.additionalContext
      if (text) output.output = `${output.output ?? ""}\n\n${text}`
    } catch {
      // never break the session
    }
  },
  "experimental.session.compacting": async (_input, output) => {
    try {
      let live = ""
      try {
        const r = spawnSync(HOOK, [], { input: JSON.stringify({ hook_event_name: "PreCompact" }), timeout: 5000, encoding: "utf8" })
        const out = (r.stdout || "").trim()
        if (out) live = JSON.parse(out)?.systemMessage || ""
      } catch {
        // fall back to static reminder
      }
      if (Array.isArray(output?.context)) {
        output.context.push(live || COMPACT_CONTEXT)
      }
    } catch {
      // never break the session
    }
  },
})
