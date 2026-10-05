/**
 * Route contract test helpers.
 *
 * How to create a new route contract test:
 *   1. Import the route handler: `import { POST } from '@/app/api/<path>/route'`
 *   2. Mock auth if needed: `vi.mock('@/lib/mithrilAuth', ...)` at the top of your file
 *   3. In each test call `invokeRoute(POST, 'POST', body)` and assert on `{ status, json }`
 *
 * How mocking works:
 *   - Session: `vi.mock('@/lib/mithrilAuth', ...)` + `vi.mocked(getCurrentSession).mockResolvedValue(...)`
 *   - Fetch:   `vi.stubGlobal('fetch', vi.fn())` in beforeEach, `vi.unstubAllGlobals()` in afterEach
 *   - Gemini:  `vi.mock('@google/genai', ...)` + mock `GoogleGenAI` constructor
 *   - `@/lib/ai/gemini`: `vi.mock('@/lib/ai/gemini', ...)` to override `callGeminiImage`
 */

import { vi } from 'vitest'
import type { MithrilSession } from '@/components/Mithril/services/firestore/types'

/** Creates a plain Request object ready to hand to a Next.js App Router handler. */
export function makeRequest(
  method: string,
  body?: unknown,
  headers: Record<string, string> = {}
): Request {
  const url = 'http://localhost/api/test'
  const init: RequestInit = {
    method,
    headers: {
      'Content-Type': 'application/json',
      ...headers,
    },
  }
  if (body !== undefined) {
    init.body = JSON.stringify(body)
  }
  return new Request(url, init)
}

export interface RouteResult {
  status: number
  json: () => Promise<unknown>
  text: () => Promise<string>
}

/** Calls a route handler function and wraps the Response so both `.json()` and `.text()` work. */
export async function invokeRoute<Req extends Request>(
  // App Router handlers take a NextRequest; the plain Request built here is cast to whatever the handler wants.
  handler: (req: Req) => Promise<Response>,
  method: string,
  body?: unknown,
  headers: Record<string, string> = {}
): Promise<RouteResult> {
  const req = makeRequest(method, body, headers)
  const res = await handler(req as Req)
  return {
    status: res.status,
    json: () => res.json() as Promise<unknown>,
    text: () => res.text(),
  }
}

/**
 * Replaces global fetch with a vi.fn() that returns the provided responses in order.
 * Each entry is `{ status, body }` where `body` is a string or object.
 */
export function mockFetch(
  responses: Array<{ status: number; body: string | Record<string, unknown> }>
): ReturnType<typeof vi.fn> {
  let callIndex = 0
  const mockFn = vi.fn().mockImplementation(() => {
    const entry = responses[callIndex++] ?? { status: 200, body: '{}' }
    const bodyStr = typeof entry.body === 'string' ? entry.body : JSON.stringify(entry.body)
    return Promise.resolve(
      new Response(bodyStr, {
        status: entry.status,
        headers: { 'Content-Type': 'application/json' },
      })
    )
  })
  vi.stubGlobal('fetch', mockFn)
  return mockFn
}

/** Fake session object for tests. */
export const fakeSession: MithrilSession = {
  id: 'session-id',
  userId: 'user-123',
  email: 'test@example.com',
  role: 'user',
  displayName: 'Test User',
  expiresAt: { toDate: () => new Date(Date.now() + 86400000) } as never,
  createdAt: { toDate: () => new Date() } as never,
}
