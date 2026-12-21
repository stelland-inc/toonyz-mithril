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

  it('forwards render provenance, uids included, and nulls what the caller omits', async () => {
    // #867. The uid half is the durable one: a stage-05 re-run reshuffles scene/clip
    // indices but never rewrites a clipUid, so a job stamped with only indices joins to
    // whatever clip later occupies its old slot. This test exists because the uids were
    // plumbed through every layer — hook type, this route, the backend model — and then
    // never sent by the only caller, which is invisible until a join silently mis-pairs.
    mockFetch([{
      status: 200,
      body: { job_id: 'job-vid', status: 'pending', created_at: '2026-01-03T00:00:00Z' },
    }])

    await invokeRoute(POST, 'POST', {
      ...VALID_BODY,
      originPartIndex: 1,
      originSceneIndex: 0,
      originClipIndex: 3,
      originClipUid: 'clip-uid-abc',
      originSceneUid: 'scene-uid-xyz',
      originVariant: 'b',
      hardSceneTextHash: 'abc123',
    })

    const [, init] = vi.mocked(fetch).mock.calls[0] as [string, RequestInit]
    const forwarded = JSON.parse(String(init.body)) as Record<string, unknown>
    expect(forwarded.origin_clip_uid).toBe('clip-uid-abc')
    expect(forwarded.origin_scene_uid).toBe('scene-uid-xyz')
    expect(forwarded.origin_part_index).toBe(1)
    expect(forwarded.origin_clip_index).toBe(3)
    expect(forwarded.origin_variant).toBe('b')
    expect(forwarded.hard_scene_text_hash).toBe('abc123')
  })

  it('nulls provenance a CSV-imported frame cannot supply rather than omitting it', async () => {
    mockFetch([{
      status: 200,
      body: { job_id: 'job-vid', status: 'pending', created_at: '2026-01-03T00:00:00Z' },
    }])

    await invokeRoute(POST, 'POST', VALID_BODY)

    const [, init] = vi.mocked(fetch).mock.calls[0] as [string, RequestInit]
    const forwarded = JSON.parse(String(init.body)) as Record<string, unknown>
    // Explicit null, not absent: the backend writes the field unconditionally, and a
    // missing key is what made pre-#867 job docs unjoinable in the first place.
    expect(forwarded).toHaveProperty('origin_clip_uid', null)
    expect(forwarded).toHaveProperty('origin_scene_uid', null)
    expect(forwarded).toHaveProperty('hard_scene_text_hash', null)
  })

  it('forwards the character reference format of the clip and nulls it when absent (#978)', async () => {
    mockFetch([{
      status: 200,
      body: { job_id: 'job-vid', status: 'pending', created_at: '2026-01-03T00:00:00Z' },
    }, {
      status: 200,
      body: { job_id: 'job-vid-2', status: 'pending', created_at: '2026-01-03T00:00:00Z' },
    }])

    await invokeRoute(POST, 'POST', { ...VALID_BODY, characterRefFormat: 'id_only' })
    await invokeRoute(POST, 'POST', VALID_BODY)

    const bodies = vi.mocked(fetch).mock.calls.map(
      ([, init]) => JSON.parse(String((init as RequestInit).body)) as Record<string, unknown>,
    )
    expect(bodies[0].character_ref_format).toBe('id_only')
    expect(bodies[1]).toHaveProperty('character_ref_format', null)
  })

  it('maps promptSource to prompt_source, and sends null when absent (#987)', async () => {
    mockFetch([{
      status: 200,
      body: { job_id: 'job-vid', status: 'pending', created_at: '2026-01-03T00:00:00Z' },
    }, {
      status: 200,
      body: { job_id: 'job-vid-2', status: 'pending', created_at: '2026-01-03T00:00:00Z' },
    }])

    await invokeRoute(POST, 'POST', {
      ...VALID_BODY,
      promptSource: { kind: 'direction_analysis', format: 'beat', daPromptVersion: 'v7', daJobId: 'da-1', movementStyleId: 'dolly' },
    })
    await invokeRoute(POST, 'POST', VALID_BODY)

    const bodies = vi.mocked(fetch).mock.calls.map(
      ([, init]) => JSON.parse(String((init as RequestInit).body)) as Record<string, unknown>,
    )
    expect(bodies[0].prompt_source).toEqual({
      kind: 'direction_analysis',
      format: 'beat',
      da_prompt_version: 'v7',
      da_job_id: 'da-1',
      translated_from_ko: false,
      visual_style_id: null,
      project_style: false,
      movement_style_id: 'dolly',
    })
    expect(bodies[1]).toHaveProperty('prompt_source', null)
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
    expect(body.error).toBe('The server had a problem. Please try again in a moment.')
  })
})
