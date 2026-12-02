import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Chat } from '../screens/Chat'

// The 1:1 chat while it's replying: what you type is kept if you leave, and sending queues it.

let calls: { method: string; path: string; body: unknown }[] = []
const chat = { id: 1, title: 'Tomatoes', provider: 'claude-subscription', tier: 'sonnet/medium', status: 'open', busy: true, available: true,
  context_threads: [], created_at: '2026-12-01T10:00:00Z', updated_at: '2026-12-01T10:00:00Z' }
const messages = [
  { id: 1, chat_id: 1, role: 'owner', body: 'How often should I water?', data: {}, created_at: '2026-12-01T10:00:00Z' },
  { id: 2, chat_id: 1, role: 'owner', body: 'And the basil?', data: { queued: true }, created_at: '2026-12-01T10:00:05Z' },
]

beforeEach(() => {
  calls = []
  localStorage.clear()
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const req = input instanceof Request ? input : null
    const url = new URL(req ? req.url : String(input), 'http://localhost')
    const method = (req?.method ?? init?.method ?? 'GET').toUpperCase()
    const text = method !== 'GET' && req ? await req.clone().text() : ''
    calls.push({ method, path: url.pathname, body: text ? JSON.parse(text) : null })
    if (url.pathname === '/api/chats/1') return Response.json(chat)
    if (url.pathname === '/api/chats/1/messages' && method === 'GET') return Response.json(messages)
    if (url.pathname === '/api/chats/1/messages') return Response.json({ ...messages[1], id: 3 }, { status: 201 })
    if (url.pathname === '/api/providers') return Response.json([])
    return Response.json({})
  }))
})
afterEach(() => vi.unstubAllGlobals())

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/chat/1']}><Routes><Route path="/chat/:id" element={<Chat />} /></Routes></MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('the 1:1 chat while it replies', () => {
  it('keeps an unsent message when you leave and come back', async () => {
    const a = show()
    fireEvent.change(await screen.findByLabelText('Message'), { target: { value: 'half a thought' } })
    a.unmount()
    show()
    expect(await screen.findByLabelText('Message')).toHaveValue('half a thought')
  })

  it('shows queued messages after the reply and queues new ones', async () => {
    show()
    expect(await screen.findByText(/Queued · sends when this reply ends/)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'One more thing' } })
    fireEvent.click(screen.getByRole('button', { name: 'Queue message' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.path === '/api/chats/1/messages')).toBe(true))
    await waitFor(() => expect(screen.getByLabelText('Message')).toHaveValue(''))
    fireEvent.click(screen.getByRole('button', { name: 'Remove' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'DELETE' && c.path === '/api/chats/1/messages/2')).toBe(true))
  })
})
