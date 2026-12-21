import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { invokeRoute, mockFetch, fakeSession } from '../route-helpers'

vi.mock('@/lib/mithrilAuth', () => ({
  getCurrentSession: vi.fn(),
}))

import { getCurrentSession } from '@/lib/mithrilAuth'
import { POST } from '@/app/api/image/orchestrator/submit/route'

const VALID_BODY = {
  projectId: 'proj-1',
  frameId: 'frame-42',
  sceneIndex: 0,
  clipIndex: 1,
  frameLabel: 'start',
  prompt: 'A castle at sunset',
  aspectRatio: '16:9',
}

beforeEach(() => {
  vi.mocked(getCurrentSession).mockResolvedValue(fakeSession)
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('POST /api/image/orchestrator/submit', () => {
  it('returns 401 when no session', async () => {
    vi.mocked(getCurrentSession).mockResolvedValue(null)
    const result = await invokeRoute(POST, 'POST', VALID_BODY)
    expect(result.status).toBe(401)
    const body = await result.json() as { error: string }
    expect(body.error).toMatch(/authentication required/i)
  })

  it('returns success even without optional fields (only required fields needed)', async () => {
    mockFetch([{
      status: 200,
      body: { job_id: 'job-img', status: 'pending', created_at: '2026-01-01T00:00:00Z' },
    }])

    const result = await invokeRoute(POST, 'POST', VALID_BODY)
    expect(result.status).toBe(200)
  })

  it('forwards reference roles, and sends an empty list when a client omits them', async () => {
    const sent: Record<string, unknown>[] = []
    vi.stubGlobal('fetch', vi.fn().mockImplementation((_url: string, init: RequestInit) => {
      sent.push(JSON.parse(init.body as string) as Record<string, unknown>)
      return Promise.resolve(new Response(
        JSON.stringify({ job_id: 'job-img', status: 'pending', created_at: '2026-01-01T00:00:00Z' }),
        { status: 200 },
      ))
    }))

    await invokeRoute(POST, 'POST', {
      ...VALID_BODY,
      referenceUrls: ['https://cdn/a.png', 'https://cdn/b.png'],
      referenceLabels: ['C_A (A)', 'Background: Hall'],
      referenceRoles: ['sheet', 'background'],
    })
    await invokeRoute(POST, 'POST', VALID_BODY)

    expect(sent[0]['reference_roles']).toEqual(['sheet', 'background'])
    expect(sent[0]['reference_labels']).toEqual(['C_A (A)', 'Background: Hall'])
    expect(sent[1]['reference_roles']).toEqual([])
  })

  it('forwards body to backend with snake_case keys', async () => {
    let capturedBody: Record<string, unknown> | null = null
    vi.stubGlobal('fetch', vi.fn().mockImplementation((_url: string, init: RequestInit) => {
      capturedBody = JSON.parse(init.body as string) as Record<string, unknown>
      return Promise.resolve(
        new Response(
          JSON.stringify({ job_id: 'job-img', status: 'pending', created_at: '2026-01-01T00:00:00Z' }),
          { status: 200 }
        )
      )
    }))

    await invokeRoute(POST, 'POST', VALID_BODY)

    expect(capturedBody).not.toBeNull()
    expect(capturedBody!['project_id']).toBe('proj-1')
    expect(capturedBody!['frame_id']).toBe('frame-42')
    expect(capturedBody!['scene_index']).toBe(0)
    expect(capturedBody!['clip_index']).toBe(1)
    expect(capturedBody!['frame_label']).toBe('start')
    expect(capturedBody!['aspect_ratio']).toBe('16:9')
  })

  it('returns { jobId, status, createdAt } on success', async () => {
    mockFetch([{
      status: 200,
      body: { job_id: 'job-img', status: 'pending', created_at: '2026-01-02T00:00:00Z' },
    }])

    const result = await invokeRoute(POST, 'POST', VALID_BODY)
    expect(result.status).toBe(200)
    const body = await result.json() as { jobId: string; status: string; createdAt: string }
    expect(body.jobId).toBe('job-img')
    expect(body.status).toBe('pending')
    expect(body.createdAt).toBe('2026-01-02T00:00:00Z')
  })

  it('handles non-JSON backend response with 502', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response('Internal Server Error', { status: 200 })
    ))

    const result = await invokeRoute(POST, 'POST', VALID_BODY)
    expect(result.status).toBe(502)
    const body = await result.json() as { error: string }
    expect(body.error).toBe('The server had a problem. Please try again in a moment.')
  })

  it('returns backend error status on non-2xx response', async () => {
    mockFetch([{
      status: 500,
      body: { detail: 'Internal backend error' },
    }])

    const result = await invokeRoute(POST, 'POST', VALID_BODY)
    expect(result.status).toBe(500)
    const body = await result.json() as { error: string }
    expect(body.error).toBe('Internal backend error')
  })
})
