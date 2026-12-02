import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate } from 'react-router'
import type { S } from '../api/client'
import { problem, useBudget, useProviders, useReviewer, useRoles, useStartRun } from '../api/queries'
import { pts } from './format'
import { ModelPicker } from './settings'
import { Select } from './Select'
import { useEscape } from './useEscape'

const PRESET_PTS = [10, 25, 50, 100]

type ReviewerModeChoice = '' | 'off' | 'advisor' | 'monitor' | 'gate'
type StoppingChoice = '' | 'whole' | 'goal'

export function WakeNowDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  useEscape(open, onClose)
  const nav = useNavigate()
  const providers = useProviders()
  const budget = useBudget()
  const roles = useRoles()
  const reviewer = useReviewer()
  const start = useStartRun()

  const worker = roles.data?.roles.find((r) => r.role === 'worker')
  const defaultProvider = worker?.provider ?? budget.data?.providers[0]?.provider ?? 'claude-subscription'
  const defaultTier = worker?.tier ?? 'sonnet/medium'
  const defaultRevProvider = reviewer.data?.provider ?? defaultProvider
  const defaultRevTier = reviewer.data?.tier ?? 'opus/medium'

  const [provider, setProvider] = useState(defaultProvider)
  const [tier, setTier] = useState(defaultTier)
  const [points, setPoints] = useState(25)
  const [goal, setGoal] = useState('')
  const [reviewerInstructions, setReviewerInstructions] = useState('')
  const [moreOpen, setMoreOpen] = useState(false)
  const [reviewerMode, setReviewerMode] = useState<ReviewerModeChoice>('')
  const [overrideRevModel, setOverrideRevModel] = useState(false)
  const [revProvider, setRevProvider] = useState(defaultRevProvider)
  const [revTier, setRevTier] = useState(defaultRevTier)
  const [maxMinutes, setMaxMinutes] = useState<string>('')
  const [stopping, setStopping] = useState<StoppingChoice>('')
  const [reason, setReason] = useState('')
  const [err, setErr] = useState<string | null>(null)

  useEffect(() => {
    if (!open) return
    setProvider(defaultProvider)
    setTier(defaultTier)
    setRevProvider(defaultRevProvider)
    setRevTier(defaultRevTier)
    setErr(null)
  }, [open, defaultProvider, defaultTier, defaultRevProvider, defaultRevTier])

  if (!open) return null

  const provBudget = budget.data?.providers.find((p) => p.provider === provider)
  const provList = providers.data ?? []
  const effectiveRevMode = reviewerMode || reviewer.data?.mode || 'monitor'

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    if (points <= 0) { setErr('Budget must be more than 0 pts.'); return }
    const mins = maxMinutes.trim() ? Number(maxMinutes) : undefined
    if (mins !== undefined && (Number.isNaN(mins) || mins <= 1 || mins > 720)) {
      setErr('Max duration must be between 2 and 720 minutes.')
      return
    }
    const body: S['RunStart'] = {
      budget: points,
      provider,
      tier,
      reason: reason.trim() || 'manual',
      goal: goal.trim() || null,
      reviewer_mode: reviewerMode || null,
      reviewer_instructions: reviewerInstructions.trim() || null,
      reviewer_provider: overrideRevModel ? revProvider : null,
      reviewer_tier: overrideRevModel ? revTier : null,
      max_minutes: mins ?? null,
      use_whole_budget: stopping === 'whole' ? true : stopping === 'goal' ? false : null,
    }
    start.mutate(body, {
      onSuccess: (r) => {
        onClose()
        nav(`/runs/${r.id}`)
      },
      onError: (x) => setErr(problem(x)),
    })
  }

  return createPortal(
    <>
      <div className="scrim" onClick={onClose} />
      <form className="cal-editor card" role="dialog" aria-modal="true" aria-label="Wake now"
        style={{ width: 'min(540px, calc(100vw - 24px))', maxHeight: 'calc(100vh - 32px)', overflow: 'auto', gap: 12 }}
        onSubmit={submit} onClick={(e) => e.stopPropagation()}>
        <div className="row-between">
          <div style={{ font: '500 16px var(--sans)' }}>Wake now</div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close">×</button>
        </div>

        <div className="stack" style={{ gap: 4 }}>
          <span className="sub" style={{ fontSize: 12 }}>Model & provider</span>
          <ModelPicker label="Wakeup model" providers={provList} provider={provider} tier={tier}
            onChange={(p, t) => { setProvider(p); setTier(t) }} />
          {provBudget && (
            <span className="sub" style={{ fontSize: 12 }}>
              {pts(provBudget.left)} of {pts(provBudget.allowance)} pts left this {provBudget.period ?? 'week'} · {provBudget.native}
            </span>
          )}
        </div>

        <div className="stack" style={{ gap: 6 }}>
          <div className="row-between">
            <span className="sub" style={{ fontSize: 12 }}>Budget (pts)</span>
            <div className="chips" style={{ gap: 4 }}>
              {PRESET_PTS.map((n) => (
                <button key={n} type="button" className={`chip-opt ${points === n ? 'on' : ''}`}
                  style={{ padding: '2px 8px', fontSize: 12 }} onClick={() => setPoints(n)}>
                  {n} pts
                </button>
              ))}
            </div>
          </div>
          <input className="input" type="number" min={1} max={1000} step="any" value={points}
            aria-label="Budget (pts)" onChange={(e) => setPoints(Number(e.target.value))} />
        </div>

        <label className="stack" style={{ gap: 4 }}>
          <span className="sub" style={{ fontSize: 12 }}>Wakeup goal (optional)</span>
          <textarea className="textarea" rows={3} value={goal} onChange={(e) => setGoal(e.target.value)}
            placeholder="What should the assistant focus on during this wakeup?" />
        </label>

        {effectiveRevMode !== 'off' && (
          <label className="stack" style={{ gap: 4 }}>
            <span className="sub" style={{ fontSize: 12 }}>Custom instructions to the reviewer (optional)</span>
            <textarea className="textarea" rows={2} value={reviewerInstructions} onChange={(e) => setReviewerInstructions(e.target.value)}
              placeholder="Guidance only the reviewer sees for this wakeup (e.g. be strict about tests, or let it stop once the goal is done)." />
          </label>
        )}

        <div className="stack" style={{ gap: 8 }}>
          <button type="button" className="link-btn" style={{ alignSelf: 'flex-start', fontSize: 12.5 }}
            aria-expanded={moreOpen} onClick={() => setMoreOpen(!moreOpen)}>
            {moreOpen ? '▾ Hide more settings' : '▸ More settings (reviewer, duration, stopping rule)'}
          </button>

          {moreOpen && (
            <div className="stack" style={{ gap: 10, padding: '10px 12px', background: 'var(--side)', borderRadius: 8 }}>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <label className="stack" style={{ gap: 3, flex: 1, minWidth: 160 }}>
                  <span className="sub" style={{ fontSize: 12 }}>Reviewer mode</span>
                  <Select variant="input" value={reviewerMode} label="Reviewer mode"
                    options={[
                      { value: '' as const, label: `Default (${reviewer.data?.mode ?? 'monitor'})` },
                      { value: 'off' as const, label: 'Off' },
                      { value: 'advisor' as const, label: 'Advisor' },
                      { value: 'monitor' as const, label: 'Monitor' },
                      { value: 'gate' as const, label: 'Gate' },
                    ]}
                    onChange={setReviewerMode} />
                </label>
                <label className="stack" style={{ gap: 3, flex: 1, minWidth: 140 }}>
                  <span className="sub" style={{ fontSize: 12 }}>Max duration (min)</span>
                  <input className="input" type="number" min={2} max={720} placeholder="Default" value={maxMinutes}
                    onChange={(e) => setMaxMinutes(e.target.value)} />
                </label>
              </div>

              {effectiveRevMode !== 'off' && (
                <div className="stack" style={{ gap: 4 }}>
                  <label className="row-start" style={{ gap: 6, fontSize: 12.5, cursor: 'pointer' }}>
                    <input type="checkbox" checked={overrideRevModel} onChange={(e) => setOverrideRevModel(e.target.checked)} />
                    <span>Override reviewer model for this wakeup</span>
                  </label>
                  {overrideRevModel && (
                    <ModelPicker label="Reviewer model override" providers={provList} provider={revProvider} tier={revTier}
                      onChange={(p, t) => { setRevProvider(p); setRevTier(t) }} />
                  )}
                </div>
              )}

              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <label className="stack" style={{ gap: 3, flex: 1, minWidth: 160 }}>
                  <span className="sub" style={{ fontSize: 12 }}>Stopping rule</span>
                  <Select variant="input" value={stopping} label="Stopping rule"
                    options={[
                      { value: '' as const, label: 'Default setting' },
                      { value: 'whole' as const, label: 'Use whole budget' },
                      { value: 'goal' as const, label: 'Stop when done (IDLE)' },
                    ]}
                    onChange={setStopping} />
                </label>
                <label className="stack" style={{ gap: 3, flex: 1, minWidth: 160 }}>
                  <span className="sub" style={{ fontSize: 12 }}>Label / reason</span>
                  <input className="input" placeholder="e.g. Sprint push" value={reason} onChange={(e) => setReason(e.target.value)} />
                </label>
              </div>
            </div>
          )}
        </div>

        {err && <div className="error" role="alert">{err}</div>}

        <div className="btns" style={{ justifyContent: 'flex-end', marginTop: 4 }}>
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn primary" disabled={start.isPending}>
            {start.isPending ? 'Waking…' : `Wake now · ${points} pts`}
          </button>
        </div>
      </form>
    </>,
    document.body,
  )
}
