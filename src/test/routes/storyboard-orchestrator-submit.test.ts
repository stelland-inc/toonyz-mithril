import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { invokeRoute, mockFetch, fakeSession } from '../route-helpers'

vi.mock('@/lib/mithrilAuth', () => ({
  getCurrentSession: vi.fn(),
}))

import { getCurrentSession } from '@/lib/mithrilAuth'
import { POST } from '@/app/api/storyboard/orchestrator/submit/route'

const VALID_BODY = {
  projectId: 'proj-1',
  sourceText: 'Once upon a time...',
}

beforeEach(() => {
  vi.mocked(getCurrentSession).mockResolvedValue(fakeSession)
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('POST /api/storyboard/orchestrator/submit', () => {
  it('returns 401 when no session', async () => {
    vi.mocked(getCurrentSession).mockResolvedValue(null)
    const result = await invokeRoute(POST, 'POST', VALID_BODY)
    expect(result.status).toBe(401)
    const body = await result.json() as { error: string }
    expect(body.error).toMatch(/authentication required/i)
  })

  it('returns 400 when sourceText is missing', async () => {
    const result = await invokeRoute(POST, 'POST', { projectId: 'proj-1' })
    expect(result.status).toBe(400)
    const body = await result.json() as { error: string }
    expect(body.error).toMatch(/sourceText/i)
  })

  it('forwards to backend and returns { jobId, status, createdAt } on success', async () => {
    mockFetch([{
      status: 200,
      body: { job_id: 'job-abc', status: 'pending', created_at: '2026-01-01T00:00:00Z' },
    }])

    const result = await invokeRoute(POST, 'POST', VALID_BODY)
    expect(result.status).toBe(200)
    const body = await result.json() as { jobId: string; status: string; createdAt: string }
    expect(body.jobId).toBe('job-abc')
    expect(body.status).toBe('pending')
    expect(body.createdAt).toBe('2026-01-01T00:00:00Z')
  })

  it('normalizes backend non-2xx error to JSON error response', async () => {
    mockFetch([{
      status: 422,
      body: { detail: 'Validation failed' },
    }])

    const result = await invokeRoute(POST, 'POST', VALID_BODY)
    expect(result.status).toBe(422)
    const body = await result.json() as { error: string }
    expect(body.error).toBe('Validation failed')
  })

  it('returns 502 when backend returns invalid JSON', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response('not-json', { status: 200 })
    )
    vi.stubGlobal('fetch', fetchMock)

    const result = await invokeRoute(POST, 'POST', VALID_BODY)
    expect(result.status).toBe(502)
    const body = await result.json() as { error: string }
    expect(body.error).toBe('The server had a problem. Please try again in a moment.')
  })
})
