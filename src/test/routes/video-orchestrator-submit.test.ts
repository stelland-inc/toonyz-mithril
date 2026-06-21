import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { invokeRoute, mockFetch, fakeSession } from '../route-helpers'

vi.mock('@/lib/mithrilAuth', () => ({
  getCurrentSession: vi.fn(),
}))

// Mock S3 client so the module can be imported without real AWS credentials.
// When imageUrl is a regular https:// URL, resolveImageUrl returns it unchanged
// and never calls s3Client.send — but the module-level import still needs to resolve.
vi.mock('@/utils/s3', () => ({
  s3Client: { send: vi.fn() },
}))

import { getCurrentSession } from '@/lib/mithrilAuth'
import { POST } from '@/app/api/video/orchestrator/submit/route'

const VALID_BODY = {
  projectId: 'proj-1',
  sceneIndex: 0,
  clipIndex: 2,
  providerId: 'sora',
  prompt: 'A knight riding into battle',
  imageUrl: 'https://cdn.example.com/frames/start.jpg',
  duration: 4,
  aspectRatio: '16:9',
}

beforeEach(() => {
  vi.mocked(getCurrentSession).mockResolvedValue(fakeSession)
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('POST /api/video/orchestrator/submit', () => {
  it('returns 401 when no session', async () => {
    vi.mocked(getCurrentSession).mockResolvedValue(null)
    const result = await invokeRoute(POST, 'POST', VALID_BODY)
    expect(result.status).toBe(401)
    const body = await result.json() as { error: string }
    expect(body.error).toMatch(/authentication required/i)
  })

  it('returns 400 when projectId is missing', async () => {
    // Without projectId the body is missing required context; backend rejects.
    // The route itself does not validate projectId client-side, but will forward to backend
    // which returns a non-2xx. We test that the proxy surfaces that error correctly.
    mockFetch([{
      status: 400,
      body: { detail: 'project_id is required' },
    }])

    const result = await invokeRoute(POST, 'POST', { ...VALID_BODY, projectId: undefined })
    expect(result.status).toBe(400)
    const body = await result.json() as { error: string }
    expect(body.error).toBe('project_id is required')
  })

  it('passes through S3 imageUrl unchanged and returns { jobId, status, createdAt, resolvedImageUrl }', async () => {
    mockFetch([{
      status: 200,
      body: { job_id: 'job-vid', status: 'pending', created_at: '2026-01-03T00:00:00Z' },
    }])

    const result = await invokeRoute(POST, 'POST', VALID_BODY)
    expect(result.status).toBe(200)
    const body = await result.json() as {
      jobId: string
      status: string
      createdAt: string
      resolvedImageUrl: string
    }
    expect(body.jobId).toBe('job-vid')
    expect(body.status).toBe('pending')
    expect(body.createdAt).toBe('2026-01-03T00:00:00Z')
    // imageUrl was not a data URL so it passes through unchanged
    expect(body.resolvedImageUrl).toBe(VALID_BODY.imageUrl)
  })

  it('handles backend error response', async () => {
    mockFetch([{
      status: 503,
      body: { detail: 'Service unavailable' },
    }])

    const result = await invokeRoute(POST, 'POST', VALID_BODY)
    expect(result.status).toBe(503)
    const body = await result.json() as { error: string }
    expect(body.error).toBe('Service unavailable')
  })

  it('returns 502 when backend returns invalid JSON', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response('bad gateway', { status: 200 })
    ))

    const result = await invokeRoute(POST, 'POST', VALID_BODY)
    expect(result.status).toBe(502)
    const body = await result.json() as { error: string }
    expect(body.error).toMatch(/invalid json/i)
  })
})
