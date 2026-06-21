// @vitest-environment jsdom
/**
 * video-orchestrator.test.ts
 *
 * State-transition tests for useVideoOrchestrator.
 * Covers the orchestrator hook pattern: initial snapshot replay, deduplication,
 * pending updates queuing, project switch reset, and terminal-state handling.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { renderHook, act } from '@testing-library/react'

// ---------------------------------------------------------------------------
// Mock Firestore and app dependencies before importing hook
// ---------------------------------------------------------------------------

// Capture the latest snapshot handler so tests can trigger Firestore updates
let _snapshotHandler: ((jobs: unknown[]) => void) | null = null
const mockUnsubscribe = vi.fn()

vi.mock('@/components/Mithril/services/firestore/jobQueue', () => ({
  subscribeToProjectJobs: vi.fn((_projectId: string, handler: (jobs: unknown[]) => void) => {
    _snapshotHandler = handler
    return mockUnsubscribe
  }),
  mapJobToClipUpdate: vi.fn((job: Record<string, unknown>) => ({
    sceneIndex: job.scene_index,
    clipIndex: job.clip_index,
    jobId: job.id,
    status: job._mappedStatus ?? job.status,
    videoUrl: (job.video_url as string) ?? null,
    s3FileName: (job.s3_file_name as string) ?? null,
    error: job.error_message,
    providerId: job.provider_id,
    progress: job.progress,
  })),
}))

import { subscribeToProjectJobs } from '@/components/Mithril/services/firestore/jobQueue'
import { useVideoOrchestrator } from '@/components/Mithril/VideoGenerator/useVideoOrchestrator'

// ---------------------------------------------------------------------------
// Fixture factory
// ---------------------------------------------------------------------------

function makeJob(overrides: Record<string, unknown> = {}) {
  return {
    id: 'job-001',
    type: 'video',
    project_id: 'proj-1',
    scene_index: 0,
    clip_index: 0,
    provider_id: 'sora',
    prompt: 'test',
    status: 'pending',
    _mappedStatus: 'pending',
    progress: 0,
    retry_count: 0,
    ...overrides,
  }
}

/** Fire a fake Firestore snapshot with the given jobs list. */
function fireSnapshot(jobs: ReturnType<typeof makeJob>[]) {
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
  vi.mocked(subscribeToProjectJobs).mockImplementation(
    ((_projectId: string, handler: (jobs: unknown[]) => void) => {
      _snapshotHandler = handler
      return mockUnsubscribe
    }) as never
  )
})

afterEach(() => {
  vi.clearAllMocks()
})

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe('useVideoOrchestrator — initial snapshot replay', () => {
  it('queues completed jobs as pendingUpdates on the initial snapshot', () => {
    const onClipUpdate = vi.fn()
    const { result } = renderHook(() =>
      useVideoOrchestrator({
        projectId: 'proj-1',
        onClipUpdate,
        enabled: true,
      })
    )

    // First snapshot arrives immediately — should queue, not call onClipUpdate
    fireSnapshot([makeJob({ id: 'j1', status: 'completed', _mappedStatus: 'completed' })])

    expect(onClipUpdate).not.toHaveBeenCalled()
    expect(result.current.pendingUpdates).toHaveLength(1)
    expect(result.current.pendingUpdates[0].status).toBe('completed')
  })

  it('queues in-flight jobs (pending/generating) on initial snapshot without calling callback', () => {
    const onClipUpdate = vi.fn()
    const { result } = renderHook(() =>
      useVideoOrchestrator({ projectId: 'proj-1', onClipUpdate })
    )

    fireSnapshot([
      makeJob({ id: 'j1', _mappedStatus: 'generating' }),
      makeJob({ id: 'j2', _mappedStatus: 'pending' }),
    ])

    expect(onClipUpdate).not.toHaveBeenCalled()
    expect(result.current.pendingUpdates).toHaveLength(1) // deduplicated by clip position
  })

  it('clearPendingUpdates empties the queue', () => {
    const { result } = renderHook(() =>
      useVideoOrchestrator({ projectId: 'proj-1' })
    )

    fireSnapshot([makeJob({ id: 'j1', _mappedStatus: 'completed' })])
    expect(result.current.pendingUpdates).toHaveLength(1)

    act(() => {
      result.current.clearPendingUpdates()
    })
    expect(result.current.pendingUpdates).toHaveLength(0)
  })
})

describe('useVideoOrchestrator — subsequent snapshot forwarding', () => {
  it('calls onClipUpdate on second snapshot after initial', () => {
    const onClipUpdate = vi.fn()
    renderHook(() =>
      useVideoOrchestrator({ projectId: 'proj-1', onClipUpdate })
    )

    // First snapshot (initial) — queued, callback not called
    fireSnapshot([makeJob({ id: 'j1', _mappedStatus: 'pending' })])
    expect(onClipUpdate).not.toHaveBeenCalled()

    // Second snapshot — forwarded to callback
    fireSnapshot([makeJob({ id: 'j1', _mappedStatus: 'generating' })])
    expect(onClipUpdate).toHaveBeenCalledOnce()
    expect(onClipUpdate.mock.calls[0][0].status).toBe('generating')
  })

  it('deduplicates: does not forward same terminal job ID twice', () => {
    const onClipUpdate = vi.fn()
    renderHook(() =>
      useVideoOrchestrator({ projectId: 'proj-1', onClipUpdate })
    )

    // Initial snapshot with completed job — adds to processedJobIds
    fireSnapshot([makeJob({ id: 'j1', _mappedStatus: 'completed' })])

    // Second snapshot: same job ID still in completed state — must be skipped
    fireSnapshot([makeJob({ id: 'j1', _mappedStatus: 'completed' })])
    expect(onClipUpdate).not.toHaveBeenCalled()
  })

  it('forwards terminal completed job once, then deduplicates on repeat', () => {
    const onClipUpdate = vi.fn()
    renderHook(() =>
      useVideoOrchestrator({ projectId: 'proj-1', onClipUpdate })
    )

    // Initial snapshot — pending job in-flight, not marked processed
    fireSnapshot([makeJob({ id: 'j1', _mappedStatus: 'pending' })])

    // Second snapshot — job completed, should forward
    fireSnapshot([makeJob({ id: 'j1', _mappedStatus: 'completed' })])
    expect(onClipUpdate).toHaveBeenCalledOnce()
    expect(onClipUpdate.mock.calls[0][0].status).toBe('completed')

    // Third snapshot — same job still completed, should skip
    fireSnapshot([makeJob({ id: 'j1', _mappedStatus: 'completed' })])
    expect(onClipUpdate).toHaveBeenCalledOnce() // still only 1 call
  })
})

describe('useVideoOrchestrator — project switch reset', () => {
  it('resets pendingUpdates and replay state when projectId changes', () => {
    const onClipUpdate = vi.fn()
    const { result, rerender } = renderHook(
      ({ projectId }: { projectId: string }) =>
        useVideoOrchestrator({ projectId, onClipUpdate }),
      { initialProps: { projectId: 'proj-1' } }
    )

    // Initial snapshot on proj-1 — queued
    fireSnapshot([makeJob({ id: 'j1', _mappedStatus: 'completed' })])
    expect(result.current.pendingUpdates).toHaveLength(1)

    // Switch to proj-2
    rerender({ projectId: 'proj-2' })

    expect(result.current.pendingUpdates).toHaveLength(0)

    // Initial snapshot on proj-2 arrives — must queue again (not call callback)
    fireSnapshot([makeJob({ id: 'j2', project_id: 'proj-2', _mappedStatus: 'completed' })])
    expect(onClipUpdate).not.toHaveBeenCalled()
    expect(result.current.pendingUpdates).toHaveLength(1)
  })

  it('calls unsubscribe from previous project on switch', () => {
    const { rerender } = renderHook(
      ({ projectId }: { projectId: string }) =>
        useVideoOrchestrator({ projectId }),
      { initialProps: { projectId: 'proj-1' } }
    )

    rerender({ projectId: 'proj-2' })

    // The previous subscription (proj-1) should be unsubscribed
    expect(mockUnsubscribe).toHaveBeenCalledOnce()
  })
})

describe('useVideoOrchestrator — disabled / null projectId', () => {
  it('does not subscribe when enabled is false', () => {
    renderHook(() =>
      useVideoOrchestrator({ projectId: 'proj-1', enabled: false })
    )
    expect(subscribeToProjectJobs).not.toHaveBeenCalled()
  })

  it('does not subscribe when projectId is null', () => {
    renderHook(() =>
      useVideoOrchestrator({ projectId: null })
    )
    expect(subscribeToProjectJobs).not.toHaveBeenCalled()
  })
})

describe('useVideoOrchestrator — per-clip deduplication (latest by clip position)', () => {
  it('keeps only the latest job per scene/clip position in the initial snapshot', () => {
    const onClipUpdate = vi.fn()
    const { result } = renderHook(() =>
      useVideoOrchestrator({ projectId: 'proj-1', onClipUpdate })
    )

    // Two jobs for the same clip position — hook should pick the one with the later created_at
    const olderJob = makeJob({
      id: 'j-old',
      scene_index: 0,
      clip_index: 0,
      _mappedStatus: 'failed',
      created_at: '2026-01-01T00:00:00Z',
    })
    const newerJob = makeJob({
      id: 'j-new',
      scene_index: 0,
      clip_index: 0,
      _mappedStatus: 'pending',
      created_at: '2026-01-02T00:00:00Z',
    })

    fireSnapshot([olderJob, newerJob])

    // Only one update per clip position
    expect(result.current.pendingUpdates).toHaveLength(1)
  })
})

describe('useVideoOrchestrator — terminal state handling', () => {
  it('maps failed job status through to callback', () => {
    const onClipUpdate = vi.fn()
    renderHook(() =>
      useVideoOrchestrator({ projectId: 'proj-1', onClipUpdate })
    )

    // Initial snapshot (pending)
    fireSnapshot([makeJob({ id: 'j1', _mappedStatus: 'pending' })])

    // Second snapshot — job failed
    fireSnapshot([makeJob({ id: 'j1', _mappedStatus: 'failed', error_message: 'provider error' })])
    expect(onClipUpdate).toHaveBeenCalledOnce()
    const update = onClipUpdate.mock.calls[0][0]
    expect(update.status).toBe('failed')
    expect(update.error).toBe('provider error')
  })

  it('non-video type jobs are filtered out', () => {
    const onClipUpdate = vi.fn()
    const { result } = renderHook(() =>
      useVideoOrchestrator({ projectId: 'proj-1', onClipUpdate })
    )

    // Initial snapshot with a mix — image job should be filtered
    fireSnapshot([
      makeJob({ id: 'j1', type: 'video', _mappedStatus: 'completed' }),
      makeJob({ id: 'j2', type: 'image', _mappedStatus: 'completed' }),
    ])

    // Only the video job should appear
    expect(result.current.pendingUpdates).toHaveLength(1)
    expect(result.current.pendingUpdates[0].jobId).toBe('j1')
  })
})
