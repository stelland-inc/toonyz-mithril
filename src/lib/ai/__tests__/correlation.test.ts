import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { generateCorrelationId } from '@/lib/ai/logger'
import { invokeRoute, mockFetch, fakeSession } from '../../../test/route-helpers'

// ---------------------------------------------------------------------------
// Auth mock (required by all three routes)
// ---------------------------------------------------------------------------
vi.mock('@/lib/mithrilAuth', () => ({
  getCurrentSession: vi.fn(),
}))

// S3 mock required by the video route (data-URL upload logic)
vi.mock('@/utils/s3', () => ({
  s3Client: { send: vi.fn() },
}))

import { getCurrentSession } from '@/lib/mithrilAuth'

// ---------------------------------------------------------------------------
// Route handlers (imported after mocks are registered)
// ---------------------------------------------------------------------------
import { POST as storyboardPost } from '@/app/api/storyboard/orchestrator/submit/route'
import { POST as imagePost } from '@/app/api/image/orchestrator/submit/route'
import { POST as videoPost } from '@/app/api/video/orchestrator/submit/route'

// ---------------------------------------------------------------------------
// Shared setup / teardown
// ---------------------------------------------------------------------------
beforeEach(() => {
  vi.mocked(getCurrentSession).mockResolvedValue(fakeSession)
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

// ---------------------------------------------------------------------------
// generateCorrelationId
// ---------------------------------------------------------------------------
describe('generateCorrelationId', () => {
  it('returns a non-empty string', () => {
    const id = generateCorrelationId()
    expect(typeof id).toBe('string')
    expect(id.length).toBeGreaterThan(0)
  })

  it('returns unique values on successive calls', () => {
    const a = generateCorrelationId()
    const b = generateCorrelationId()
    expect(a).not.toBe(b)
  })
})

// ---------------------------------------------------------------------------
// Storyboard route: forwards correlationId
// ---------------------------------------------------------------------------
describe('storyboard/orchestrator/submit — correlationId forwarding', () => {
  it('forwards correlationId in the backend request body and header', async () => {
    const correlationId = 'corr-storyboard-test-id'
    let capturedBody: Record<string, unknown> | null = null
    let capturedHeaders: Record<string, string> | null = null

    vi.stubGlobal('fetch', vi.fn().mockImplementation((_url: string, init: RequestInit) => {
      capturedBody = JSON.parse(init.body as string) as Record<string, unknown>
      capturedHeaders = Object.fromEntries(
        Object.entries(init.headers as Record<string, string>)
      )
      return Promise.resolve(
        new Response(
          JSON.stringify({ job_id: 'job-sb', status: 'pending', created_at: '2026-01-01T00:00:00Z' }),
          { status: 200 }
        )
      )
    }))

    const result = await invokeRoute(storyboardPost, 'POST', {
      projectId: 'proj-1',
      sourceText: 'Once upon a time...',
      correlationId,
    })

    expect(result.status).toBe(200)
    expect(capturedBody).not.toBeNull()
    expect(capturedBody!['correlation_id']).toBe(correlationId)
    expect(capturedHeaders).not.toBeNull()
    expect(capturedHeaders!['X-Correlation-ID']).toBe(correlationId)
  })

  it('works without correlationId (backward compatible — defaults to empty string)', async () => {
    mockFetch([{
      status: 200,
      body: { job_id: 'job-sb2', status: 'pending', created_at: '2026-01-01T00:00:00Z' },
    }])

    const result = await invokeRoute(storyboardPost, 'POST', {
      projectId: 'proj-1',
      sourceText: 'Once upon a time...',
    })

    expect(result.status).toBe(200)
  })
})

// ---------------------------------------------------------------------------
// Image route: forwards correlationId
// ---------------------------------------------------------------------------
describe('image/orchestrator/submit — correlationId forwarding', () => {
  it('forwards correlationId in the backend request body and header', async () => {
    const correlationId = 'corr-image-test-id'
    let capturedBody: Record<string, unknown> | null = null
    let capturedHeaders: Record<string, string> | null = null

    vi.stubGlobal('fetch', vi.fn().mockImplementation((_url: string, init: RequestInit) => {
      capturedBody = JSON.parse(init.body as string) as Record<string, unknown>
      capturedHeaders = Object.fromEntries(
        Object.entries(init.headers as Record<string, string>)
      )
      return Promise.resolve(
        new Response(
          JSON.stringify({ job_id: 'job-img', status: 'pending', created_at: '2026-01-01T00:00:00Z' }),
          { status: 200 }
        )
      )
    }))

    const result = await invokeRoute(imagePost, 'POST', {
      projectId: 'proj-1',
      frameId: 'frame-1',
      sceneIndex: 0,
      clipIndex: 0,
      frameLabel: 'start',
      prompt: 'A castle at sunset',
      aspectRatio: '16:9',
      correlationId,
    })

    expect(result.status).toBe(200)
    expect(capturedBody).not.toBeNull()
    expect(capturedBody!['correlation_id']).toBe(correlationId)
    expect(capturedHeaders).not.toBeNull()
    expect(capturedHeaders!['X-Correlation-ID']).toBe(correlationId)
  })

  it('works without correlationId (backward compatible — defaults to empty string)', async () => {
    mockFetch([{
      status: 200,
      body: { job_id: 'job-img2', status: 'pending', created_at: '2026-01-01T00:00:00Z' },
    }])

    const result = await invokeRoute(imagePost, 'POST', {
      projectId: 'proj-1',
      frameId: 'frame-1',
      sceneIndex: 0,
      clipIndex: 0,
      frameLabel: 'start',
      prompt: 'A castle at sunset',
      aspectRatio: '16:9',
    })

    expect(result.status).toBe(200)
  })
})

// ---------------------------------------------------------------------------
// Video route: forwards correlationId
// ---------------------------------------------------------------------------
describe('video/orchestrator/submit — correlationId forwarding', () => {
  it('forwards correlationId in the backend request body and header', async () => {
    const correlationId = 'corr-video-test-id'
    let capturedBody: Record<string, unknown> | null = null
    let capturedHeaders: Record<string, string> | null = null

    vi.stubGlobal('fetch', vi.fn().mockImplementation((_url: string, init: RequestInit) => {
      capturedBody = JSON.parse(init.body as string) as Record<string, unknown>
      capturedHeaders = Object.fromEntries(
        Object.entries(init.headers as Record<string, string>)
      )
      return Promise.resolve(
        new Response(
          JSON.stringify({ job_id: 'job-vid', status: 'pending', created_at: '2026-01-01T00:00:00Z' }),
          { status: 200 }
        )
      )
    }))

    const result = await invokeRoute(videoPost, 'POST', {
      projectId: 'proj-1',
      sceneIndex: 0,
      clipIndex: 0,
      providerId: 'sora',
      prompt: 'A knight riding into battle',
      imageUrl: 'https://cdn.example.com/frames/start.jpg',
      duration: 4,
      aspectRatio: '16:9',
      correlationId,
    })

    expect(result.status).toBe(200)
    expect(capturedBody).not.toBeNull()
    expect(capturedBody!['correlation_id']).toBe(correlationId)
    expect(capturedHeaders).not.toBeNull()
    expect(capturedHeaders!['X-Correlation-ID']).toBe(correlationId)
  })

  it('works without correlationId (backward compatible — defaults to empty string)', async () => {
    mockFetch([{
      status: 200,
      body: { job_id: 'job-vid2', status: 'pending', created_at: '2026-01-01T00:00:00Z' },
    }])

    const result = await invokeRoute(videoPost, 'POST', {
      projectId: 'proj-1',
      sceneIndex: 0,
      clipIndex: 0,
      providerId: 'sora',
      prompt: 'A knight riding into battle',
      imageUrl: 'https://cdn.example.com/frames/start.jpg',
      duration: 4,
      aspectRatio: '16:9',
    })

    expect(result.status).toBe(200)
  })
})
