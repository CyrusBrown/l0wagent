import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { routes } from '../app/routes'
import responses from './mock-responses.json'

const table = responses as Record<string, unknown>
let overrides: Record<string, unknown> = {}
let calls: Array<{ method: string; url: string }> = []

beforeEach(() => {
  localStorage.clear()
  calls = []
  overrides = {}
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const req = input instanceof Request ? input : null
    const url = new URL(req ? req.url : String(input), 'http://localhost')
    const method = (init?.method ?? req?.method ?? 'GET').toUpperCase()
    calls.push({ method, url: url.pathname + url.search })
    const key = `${method} ${url.pathname}`
    if (key in overrides) {
      const val = overrides[key]
      return Response.json(typeof val === 'function' ? (val as (u: URL) => unknown)(url) : val)
    }
    if (url.pathname in overrides) return Response.json(overrides[url.pathname])
    if (url.pathname === '/api/events') return new Response(new ReadableStream())
    const loose = Object.entries(table).find(([k]) => k.split('?')[0] === url.pathname)?.[1]
    return loose === undefined ? new Response('{"error":"not_found"}', { status: 404 }) : Response.json(loose)
  }))
  window.matchMedia ??= (() => ({ matches: false, addEventListener() {}, removeEventListener() {} })) as never
})
afterEach(() => { vi.unstubAllGlobals(); overrides = {}; calls = [] })

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><RouterProvider router={createMemoryRouter(routes, { initialEntries: [path] })} /></QueryClientProvider>)
}

describe('run stop -> force stop button', () => {
  it('switches from Stop to Force stop on the Run page and sends ?force=true on the second click', async () => {
    const baseRun = (table['/api/runs/123'] as { run: Record<string, unknown> }).run
    let stopRequestedAt: string | null = null
    overrides['/api/runs/123'] = () => ({ ...(table['/api/runs/123'] as object), run: { ...baseRun, status: 'running', stop_requested_at: stopRequestedAt } })
    overrides['GET /api/runs/123'] = () => ({ ...(table['/api/runs/123'] as object), run: { ...baseRun, status: 'running', stop_requested_at: stopRequestedAt } })
    overrides['GET /api/status'] = () => ({ ...(table['/api/status'] as object), state: 'working', run_id: 123, run_stopping: Boolean(stopRequestedAt) })
    overrides['POST /api/runs/123/stop'] = () => {
      stopRequestedAt = '2026-12-08T03:20:00Z'
      return { ...baseRun, status: 'running', stop_requested_at: stopRequestedAt }
    }

    renderAt('/runs/123')
    const stopButtons = await screen.findAllByRole('button', { name: 'Stop' })
    // Click the Stop button on the Run page (the second button; the first is in the topbar StatusChip)
    fireEvent.click(stopButtons[stopButtons.length - 1])

    await vi.waitFor(() => {
      expect(calls.some((c) => c.method === 'POST' && c.url === '/api/runs/123/stop')).toBe(true)
    })

    const forceButtons = await screen.findAllByRole('button', { name: 'Force stop' })
    expect(forceButtons.length).toBeGreaterThanOrEqual(1)
    fireEvent.click(forceButtons[forceButtons.length - 1])

    await vi.waitFor(() => {
      expect(calls.some((c) => c.method === 'POST' && c.url === '/api/runs/123/stop?force=true')).toBe(true)
    })
  })

  it('shows Force stop immediately when the server reports stop_requested_at and run_stopping', async () => {
    const baseRun = (table['/api/runs/123'] as { run: Record<string, unknown> }).run
    overrides['GET /api/runs/123'] = { ...(table['/api/runs/123'] as object), run: { ...baseRun, status: 'running', stop_requested_at: '2026-12-08T03:20:00Z' } }
    overrides['GET /api/status'] = { ...(table['/api/status'] as object), state: 'working', run_id: 123, run_stopping: true }

    renderAt('/runs/123')
    // Both topbar StatusChip and Run header should render Force stop once both queries resolve
    await vi.waitFor(() => {
      expect(screen.getAllByRole('button', { name: 'Force stop' }).length).toBe(2)
    })
    expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
  })
})
