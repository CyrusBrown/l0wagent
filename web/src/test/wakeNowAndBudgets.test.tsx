import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { routes } from '../app/routes'
import responses from './mock-responses.json'

const table = responses as Record<string, unknown>
let overrides: Record<string, unknown> = {}
const calls: { url: string; method: string; body?: unknown }[] = []

function respond(url: URL, method: string): Response {
  const mk = `${method} ${url.pathname}`
  if (mk in overrides) {
    const o = overrides[mk]
    return o instanceof Response ? o : Response.json(o)
  }
  if (url.pathname in overrides) {
    const o = overrides[url.pathname]
    return o instanceof Response ? o : Response.json(o)
  }
  if (url.pathname === '/api/events') return new Response(new ReadableStream())
  const exact = table[url.pathname + url.search]
  const loose = Object.entries(table).find(([k]) => k.split('?')[0] === url.pathname)?.[1]
  const body = exact ?? loose
  return body === undefined ? new Response('{"error":"not_found"}', { status: 404 }) : Response.json(body)
}

beforeEach(() => {
  localStorage.clear()
  calls.length = 0
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const raw = input instanceof Request ? input.url : String(input)
    const method = input instanceof Request ? input.method : init?.method ?? 'GET'
    let parsed: unknown
    if (method !== 'GET') {
      const txt = input instanceof Request ? await input.clone().text() : typeof init?.body === 'string' ? init.body : ''
      if (txt) {
        try { parsed = JSON.parse(txt) } catch { parsed = txt }
      }
    }
    calls.push({ url: raw, method, body: parsed })
    return respond(new URL(raw, 'http://localhost'), method)
  }))
  window.matchMedia ??= (() => ({ matches: false, addEventListener() {}, removeEventListener() {} })) as never
})
afterEach(() => { vi.unstubAllGlobals(); overrides = {} })

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><RouterProvider router={createMemoryRouter(routes, { initialEntries: [path] })} /></QueryClientProvider>)
}

describe('Wake now dialog', () => {
  it('opens from Runs, configures points, goal, reviewer instructions, and extra settings, then posts to /api/runs', async () => {
    const runObj = (table['/api/runs/123'] as { run: object }).run
    overrides['/api/runs'] = (table['/api/runs'] as object[])
    renderAt('/runs')
    fireEvent.click(await screen.findByRole('button', { name: 'Wake now' }))
    const dialog = screen.getByRole('dialog', { name: 'Wake now' })
    expect(dialog).toBeInTheDocument()

    // Pick 50 pts preset
    fireEvent.click(screen.getByRole('button', { name: '50 pts' }))
    // Fill wakeup goal & reviewer instructions
    fireEvent.change(screen.getByPlaceholderText(/What should the assistant focus on/), { target: { value: 'Ship the parser tests' } })
    fireEvent.change(screen.getByPlaceholderText(/Guidance only the reviewer sees/), { target: { value: 'Require green tests before AGREE' } })

    // Open More settings and set max duration
    fireEvent.click(screen.getByRole('button', { name: /More settings/ }))
    fireEvent.change(screen.getByPlaceholderText('Default'), { target: { value: '60' } })

    // Override POST /api/runs response right before submit
    overrides['POST /api/runs'] = { ...runObj, id: 999 }
    overrides['/api/runs/999'] = table['/api/runs/123']
    fireEvent.click(screen.getByRole('button', { name: /Wake now · 50 pts/ }))

    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/api/runs'))).toBe(true))
    const post = calls.find((c) => c.method === 'POST' && c.url.endsWith('/api/runs'))!
    expect(post.body).toMatchObject({
      budget: 50,
      goal: 'Ship the parser tests',
      reviewer_instructions: 'Require green tests before AGREE',
      max_minutes: 60,
    })
  })
})

describe('Per-provider budgets & Google AI Pro provider', () => {
  it('shows provider dropdown when multiple providers exist and switches to Google AI Pro daily/caps settings', async () => {
    const baseBudget = table['/api/budget'] as { providers: Record<string, unknown>[]; [k: string]: unknown }
    const claude = baseBudget.providers[0]
    const google = {
      ...claude,
      provider: 'google-ai-pro',
      kind: 'google-ai-pro',
      label: 'Google AI Pro',
      period: 'day',
      allowance: 80,
      left: 65,
      pts_per_usd: 10,
      caps: { five_hour: 0.3, day: 0.8, week: null },
      model_options: ['google-ai-pro/flash', 'google-ai-pro/pro'],
      limits: { ...(claude.limits as object), allowance: 80, tiers: ['google-ai-pro/flash', 'google-ai-pro/pro'] },
    }
    overrides['/api/budget'] = { ...baseBudget, providers: [claude, google] }

    renderAt('/settings/budgets')
    const trigger = await screen.findByRole('button', { name: /Choose provider to configure/ })
    fireEvent.click(trigger)
    const googleOpt = await screen.findByRole('option', { name: /Google AI Pro/ })
    fireEvent.click(googleOpt)

    expect(await screen.findByText('Level · Google AI Pro')).toBeInTheDocument()
    expect(screen.getByText('Points per $1')).toBeInTheDocument()
    expect(screen.getByText('Cap · any 24 hours')).toBeInTheDocument()
  })

  it('offers Google AI Pro in Settings → Providers (+ Add provider)', async () => {
    renderAt('/settings/providers')
    fireEvent.click(await screen.findByRole('button', { name: '+ Add provider' }))
    expect(screen.getByText('Google AI Pro')).toBeInTheDocument()
  })
})
