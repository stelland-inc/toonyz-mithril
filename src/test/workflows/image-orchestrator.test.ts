// @vitest-environment jsdom
/**
 * image-orchestrator.test.ts
 *
 * State-transition tests for useImageOrchestrator.
 * The image orchestrator is simpler than video — it does not implement
 * the initial-snapshot-replay pattern, so every snapshot update fires
 * the callback directly.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import { mockFetch } from '../route-helpers'

// ---------------------------------------------------------------------------
// Mock Firestore / jobQueue before importing hook
// ---------------------------------------------------------------------------

let _snapshotHandler: ((jobs: unknown[]) => void) | null = null
const mockUnsubscribe = vi.fn()

vi.mock('@/components/Mithril/services/firestore/jobQueue', () => ({
  subscribeToProjectImageJobs: vi.fn((_projectId: string, handler: (jobs: unknown[]) => void) => {
    _snapshotHandler = handler
    return mockUnsubscribe
  }),
  mapImageJobToFrameUpdate: vi.fn((job: Record<string, unknown>) => ({
    frameId: (job.frame_id as string) ?? (job.id as string),
    sceneIndex: job.scene_index,
    clipIndex: job.clip_index,
    frameLabel: (job.frame_label as string) ?? '',
    jobId: job.id,
    status: job._mappedStatus ?? job.status,
    imageUrl: (job.image_url as string) ?? null,
    s3FileName: (job.s3_file_name as string) ?? null,
    error: job.error_message,
    progress: job.progress,
  })),
}))

import { subscribeToProjectImageJobs } from '@/components/Mithril/services/firestore/jobQueue'
import { useImageOrchestrator } from '@/components/Mithril/ImageGenerator/useImageOrchestrator'

// ---------------------------------------------------------------------------
// Fixtures
// ---------------------------------------------------------------------------

function makeImageJob(overrides: Record<string, unknown> = {}) {
  return {
    id: 'job-img-001',
    type: 'image',
    project_id: 'proj-1',
    scene_index: 0,
    clip_index: 0,
    frame_id: 'frame-A',
    frame_label: 'start',
    provider_id: 'gemini',
    prompt: 'A knight at dusk',
    status: 'pending',
    _mappedStatus: 'pending',
    progress: 0,
    retry_count: 0,
    ...overrides,
  }
}

function fireSnapshot(jobs: ReturnType<typeof makeImageJob>[]) {
  act(() => {
    _snapshotHandler?.(jobs)
  })
}

// ---------------------------------------------------------------------------
// Setup / teardown
// ---------------------------------------------------------------------------

beforeEach(() => {
  _snapshotHandler = null
  mockUnsubscribe.mockReset()
  vi.mocked(subscribeToProjectImageJobs).mockImplementation(
    ((_projectId: string, handler: (jobs: unknown[]) => void) => {
      _snapshotHandler = handler
      return mockUnsubscribe
    }) as never
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe('useImageOrchestrator — subscription and immediate forwarding', () => {
  it('subscribes on mount and immediately forwards every snapshot update', () => {
    const onFrameUpdate = vi.fn()
    renderHook(() =>
      useImageOrchestrator({ projectId: 'proj-1', onFrameUpdate })
    )

    expect(subscribeToProjectImageJobs).toHaveBeenCalledWith('proj-1', expect.any(Function))

    fireSnapshot([makeImageJob({ _mappedStatus: 'pending' })])
    expect(onFrameUpdate).toHaveBeenCalledOnce()
    expect(onFrameUpdate.mock.calls[0][0].status).toBe('pending')
  })

  it('forwards each job in the snapshot as a separate callback call', () => {
    const onFrameUpdate = vi.fn()
    renderHook(() =>
      useImageOrchestrator({ projectId: 'proj-1', onFrameUpdate })
    )

    fireSnapshot([
      makeImageJob({ id: 'j1', frame_id: 'f1', _mappedStatus: 'preparing' }),
      makeImageJob({ id: 'j2', frame_id: 'f2', _mappedStatus: 'generating' }),
    ])

    expect(onFrameUpdate).toHaveBeenCalledTimes(2)
  })

  it('does not subscribe when projectId is null', () => {
    renderHook(() => useImageOrchestrator({ projectId: null }))
    expect(subscribeToProjectImageJobs).not.toHaveBeenCalled()
  })

  it('does not subscribe when enabled is false', () => {
    renderHook(() =>
      useImageOrchestrator({ projectId: 'proj-1', enabled: false })
    )
    expect(subscribeToProjectImageJobs).not.toHaveBeenCalled()
  })
})

describe('useImageOrchestrator — state transitions via snapshot', () => {
  it('transitions from pending → preparing → generating → uploading → completed', () => {
    const statuses: string[] = []
    renderHook(() =>
      useImageOrchestrator({
        projectId: 'proj-1',
        onFrameUpdate: (u) => statuses.push(u.status as string),
      })
    )

    for (const s of ['pending', 'preparing', 'generating', 'uploading', 'completed']) {
      fireSnapshot([makeImageJob({ id: 'j1', _mappedStatus: s })])
    }

    expect(statuses).toEqual(['pending', 'preparing', 'generating', 'uploading', 'completed'])
  })

  it('forwards failed status with error message', () => {
    const onFrameUpdate = vi.fn()
    renderHook(() =>
      useImageOrchestrator({ projectId: 'proj-1', onFrameUpdate })
    )

    fireSnapshot([
      makeImageJob({ id: 'j1', _mappedStatus: 'failed', error_message: 'API limit reached' }),
    ])

    expect(onFrameUpdate).toHaveBeenCalledOnce()
    const update = onFrameUpdate.mock.calls[0][0]
    expect(update.status).toBe('failed')
    expect(update.error).toBe('API limit reached')
  })

  it('forwards completed status with imageUrl', () => {
    const onFrameUpdate = vi.fn()
    renderHook(() =>
      useImageOrchestrator({ projectId: 'proj-1', onFrameUpdate })
    )

    fireSnapshot([
      makeImageJob({
        id: 'j1',
        _mappedStatus: 'completed',
        image_url: 'https://cdn.example.com/frame.png',
      }),
    ])

    const update = onFrameUpdate.mock.calls[0][0]
    expect(update.status).toBe('completed')
    expect(update.imageUrl).toBe('https://cdn.example.com/frame.png')
  })
})

describe('useImageOrchestrator — subscription lifecycle', () => {
  it('unsubscribes when component unmounts', () => {
    const { unmount } = renderHook(() =>
      useImageOrchestrator({ projectId: 'proj-1' })
    )
    unmount()
    expect(mockUnsubscribe).toHaveBeenCalledOnce()
  })

  it('re-subscribes when projectId changes', () => {
    const { rerender } = renderHook(
      ({ projectId }: { projectId: string | null }) =>
        useImageOrchestrator({ projectId }),
      { initialProps: { projectId: 'proj-1' } }
    )

    rerender({ projectId: 'proj-2' })

    // First subscription torn down, second created
    expect(mockUnsubscribe).toHaveBeenCalledOnce()
    expect(subscribeToProjectImageJobs).toHaveBeenCalledTimes(2)
    expect(vi.mocked(subscribeToProjectImageJobs).mock.calls[1][0]).toBe('proj-2')
  })
})

describe('useImageOrchestrator — submitJob', () => {
  it('posts to /api/image/orchestrator/submit and returns jobId', async () => {
    // The hook calls the Next.js route (/api/image/orchestrator/submit) which
    // translates snake_case to camelCase. In jsdom, stubbed fetch intercepts
    // the call to the route URL, so the mock must return the camelCase shape.
    mockFetch([{
      status: 200,
      body: { jobId: 'job-img-123', status: 'pending', createdAt: '2026-01-01T00:00:00Z' },
    }])

    const { result } = renderHook(() =>
      useImageOrchestrator({ projectId: 'proj-1' })
    )

    let response!: { jobId: string; status: string; createdAt: string }
    await act(async () => {
      response = await result.current.submitJob({
        projectId: 'proj-1',
        frameId: 'frame-A',
        sceneIndex: 0,
        clipIndex: 0,
        frameLabel: 'start',
        prompt: 'test prompt',
        aspectRatio: '16:9',
      })
    })

    expect(response.jobId).toBe('job-img-123')
    expect(response.status).toBe('pending')
  })

  it('throws when backend returns non-2xx', async () => {
    mockFetch([{ status: 503, body: { error: 'Service unavailable' } }])

    const { result } = renderHook(() =>
      useImageOrchestrator({ projectId: 'proj-1' })
    )

    await expect(
      act(async () => {
        await result.current.submitJob({
          projectId: 'proj-1',
          frameId: 'frame-A',
          sceneIndex: 0,
          clipIndex: 0,
          frameLabel: 'start',
          prompt: 'test',
          aspectRatio: '16:9',
        })
      })
    ).rejects.toThrow('Service unavailable')
  })
})

describe('useImageOrchestrator — cancelJob', () => {
  it('posts to /api/image/orchestrator/cancel', async () => {
    mockFetch([{ status: 200, body: { success: true } }])

    const { result } = renderHook(() =>
      useImageOrchestrator({ projectId: 'proj-1' })
    )

    await act(async () => {
      await result.current.cancelJob({ jobId: 'job-img-001' })
    })

    const fetchCalls = vi.mocked(fetch).mock.calls
    expect(fetchCalls.length).toBeGreaterThan(0)
    const [url, opts] = fetchCalls[0] as [string, RequestInit]
    expect(url).toContain('/api/image/orchestrator/cancel')
    const body = JSON.parse(opts.body as string)
    expect(body.jobId).toBe('job-img-001')
  })

  it('throws when cancel returns non-2xx', async () => {
    mockFetch([{ status: 404, body: { error: 'Job not found' } }])

    const { result } = renderHook(() =>
      useImageOrchestrator({ projectId: 'proj-1' })
    )

    await expect(
      act(async () => {
        await result.current.cancelJob({ jobId: 'missing-job' })
      })
    ).rejects.toThrow('Job not found')
  })
})
