/**
 * job-queue.test.ts
 *
 * Pure unit tests for the mapping / utility logic exported from
 * src/components/Mithril/services/firestore/jobQueue.ts.
 *
 * No real Firebase connections — firebase/firestore is mocked so that
 * the module can be imported without initialising the SDK.
 */

import { describe, it, expect, vi, beforeEach } from 'vitest'

// ---------------------------------------------------------------------------
// Mock firebase/firestore before importing the module under test
// ---------------------------------------------------------------------------
vi.mock('firebase/firestore', () => ({
  doc: vi.fn(),
  collection: vi.fn(),
  query: vi.fn(),
  where: vi.fn(),
  onSnapshot: vi.fn(() => vi.fn()),   // returns unsubscribe function
  getDocs: vi.fn(),
}))

vi.mock('@/lib/firestore', () => ({ db: {} }))

import {
  mapJobToClipUpdate,
  mapImageJobToFrameUpdate,
  mapBgJobToAngleUpdate,
  mapPropJobToPropUpdate,
  mapStoryboardJobToUpdate,
  mapStoryboardEditorJobToUpdate,
  subscribeToProjectJobs,
  subscribeToProjectImageJobs,
  subscribeToActiveProjectJobs,
  getActiveProjectJobs,
  JobQueueDocument,
} from '@/components/Mithril/services/firestore/jobQueue'

import { onSnapshot, getDocs } from 'firebase/firestore'

// ---------------------------------------------------------------------------
// Fixture factories
// ---------------------------------------------------------------------------

function makeJob(overrides: Partial<JobQueueDocument> = {}): JobQueueDocument {
  return {
    id: 'job-001',
    type: 'video',
    project_id: 'proj-1',
    scene_index: 0,
    clip_index: 2,
    provider_id: 'sora',
    prompt: 'A dragon flies',
    aspect_ratio: '16:9',
    status: 'pending',
    progress: 0,
    retry_count: 0,
    max_retries: 3,
    cancellation_requested: false,
    cost_usd: 0,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    user_id: 'user-1',
    ...overrides,
  }
}

// ---------------------------------------------------------------------------
// mapJobToClipUpdate — video job mapping
// ---------------------------------------------------------------------------

describe('mapJobToClipUpdate', () => {
  it('maps a fresh pending job to clip status "pending"', () => {
    const job = makeJob({ status: 'pending', retry_count: 0 })
    const update = mapJobToClipUpdate(job)
    expect(update.status).toBe('pending')
    expect(update.sceneIndex).toBe(0)
    expect(update.clipIndex).toBe(2)
    expect(update.jobId).toBe('job-001')
    expect(update.videoUrl).toBeNull()
    expect(update.s3FileName).toBeNull()
  })

  it('maps pending with retry_count > 0 to "retrying"', () => {
    const job = makeJob({ status: 'pending', retry_count: 2 })
    const update = mapJobToClipUpdate(job)
    expect(update.status).toBe('retrying')
  })

  it('maps submitted / polling / uploading to "generating"', () => {
    for (const s of ['submitted', 'polling', 'uploading'] as const) {
      const update = mapJobToClipUpdate(makeJob({ status: s }))
      expect(update.status).toBe('generating')
    }
  })

  it('maps completed status and includes videoUrl', () => {
    const job = makeJob({
      status: 'completed',
      video_url: 'https://cdn.example.com/videos/output.mp4',
      s3_file_name: 'output.mp4',
    })
    const update = mapJobToClipUpdate(job)
    expect(update.status).toBe('completed')
    expect(update.videoUrl).toBe('https://cdn.example.com/videos/output.mp4')
    expect(update.s3FileName).toBe('output.mp4')
  })

  it('maps failed and cancelled both to "failed"', () => {
    expect(mapJobToClipUpdate(makeJob({ status: 'failed' })).status).toBe('failed')
    expect(mapJobToClipUpdate(makeJob({ status: 'cancelled' })).status).toBe('failed')
  })

  it('surfaces error_message in the error field', () => {
    const job = makeJob({ status: 'failed', error_message: 'timeout' })
    expect(mapJobToClipUpdate(job).error).toBe('timeout')
  })
})

// ---------------------------------------------------------------------------
// mapImageJobToFrameUpdate — image job mapping
// ---------------------------------------------------------------------------

describe('mapImageJobToFrameUpdate', () => {
  function makeImageJob(overrides: Partial<JobQueueDocument> = {}): JobQueueDocument {
    return makeJob({
      type: 'image',
      frame_id: 'frame-A',
      frame_label: 'start',
      ...overrides,
    })
  }

  it('uses frame_id when present, falls back to job id', () => {
    expect(mapImageJobToFrameUpdate(makeImageJob()).frameId).toBe('frame-A')
    const noFrameId = makeImageJob({ frame_id: undefined })
    expect(mapImageJobToFrameUpdate(noFrameId).frameId).toBe('job-001')
  })

  it('maps preparing → "preparing" and generating → "generating"', () => {
    expect(mapImageJobToFrameUpdate(makeImageJob({ status: 'preparing' })).status).toBe('preparing')
    expect(mapImageJobToFrameUpdate(makeImageJob({ status: 'generating' })).status).toBe('generating')
  })

  it('maps uploading → "uploading"', () => {
    expect(mapImageJobToFrameUpdate(makeImageJob({ status: 'uploading' })).status).toBe('uploading')
  })

  it('reads imageUrl from image_url field on completed job', () => {
    const job = makeImageJob({
      status: 'completed',
      image_url: 'https://cdn.example.com/images/frame.png',
    })
    const update = mapImageJobToFrameUpdate(job)
    expect(update.status).toBe('completed')
    expect(update.imageUrl).toBe('https://cdn.example.com/images/frame.png')
  })

  it('maps pending with retry_count > 0 to "retrying"', () => {
    const job = makeImageJob({ status: 'pending', retry_count: 1 })
    expect(mapImageJobToFrameUpdate(job).status).toBe('retrying')
  })
})

// ---------------------------------------------------------------------------
// mapBgJobToAngleUpdate — background job mapping
// ---------------------------------------------------------------------------

describe('mapBgJobToAngleUpdate', () => {
  function makeBgJob(overrides: Partial<JobQueueDocument> = {}): JobQueueDocument {
    return makeJob({
      type: 'background',
      bg_id: 'bg-001',
      bg_angle: 'Front View',
      bg_name: 'Castle Hall',
      ...overrides,
    })
  }

  it('populates bgId, angle, bgName from job fields', () => {
    const update = mapBgJobToAngleUpdate(makeBgJob())
    expect(update.bgId).toBe('bg-001')
    expect(update.angle).toBe('Front View')
    expect(update.bgName).toBe('Castle Hall')
  })

  it('maps completed with image_url', () => {
    const job = makeBgJob({ status: 'completed', image_url: 'https://cdn.example.com/bg.jpg' })
    const update = mapBgJobToAngleUpdate(job)
    expect(update.status).toBe('completed')
    expect(update.imageUrl).toBe('https://cdn.example.com/bg.jpg')
  })

  it('maps failed to "failed"', () => {
    expect(mapBgJobToAngleUpdate(makeBgJob({ status: 'failed' })).status).toBe('failed')
  })
})

// ---------------------------------------------------------------------------
// mapPropJobToPropUpdate — prop design sheet mapping
// ---------------------------------------------------------------------------

describe('mapPropJobToPropUpdate', () => {
  function makePropJob(overrides: Partial<JobQueueDocument> = {}): JobQueueDocument {
    return makeJob({
      type: 'prop_design_sheet',
      prop_id: 'prop-1',
      prop_name: 'Magic Sword',
      prop_category: 'object',
      ...overrides,
    })
  }

  it('populates propId, propName, category', () => {
    const update = mapPropJobToPropUpdate(makePropJob())
    expect(update.propId).toBe('prop-1')
    expect(update.propName).toBe('Magic Sword')
    expect(update.category).toBe('object')
  })

  it('maps cancelled to "cancelled" (unlike video which maps it to "failed")', () => {
    const update = mapPropJobToPropUpdate(makePropJob({ status: 'cancelled' }))
    expect(update.status).toBe('cancelled')
  })

  it('maps completed with image_url', () => {
    const job = makePropJob({ status: 'completed', image_url: 'https://cdn.example.com/prop.png' })
    const update = mapPropJobToPropUpdate(job)
    expect(update.status).toBe('completed')
    expect(update.imageUrl).toBe('https://cdn.example.com/prop.png')
  })
})

// ---------------------------------------------------------------------------
// mapStoryboardJobToUpdate — storyboard mapping
// ---------------------------------------------------------------------------

describe('mapStoryboardJobToUpdate', () => {
  it('returns pending with no result when job is pending', () => {
    const job = makeJob({ type: 'storyboard', status: 'pending' })
    const update = mapStoryboardJobToUpdate(job)
    expect(update.status).toBe('pending')
    expect(update.scenes).toBeUndefined()
    expect(update.clipCount).toBe(0)
  })

  it('maps generating → "generating" and includes partIndex', () => {
    const job = makeJob({ type: 'storyboard', status: 'generating', part_index: 2 })
    const update = mapStoryboardJobToUpdate(job)
    expect(update.status).toBe('generating')
    expect(update.partIndex).toBe(2)
  })

  it('maps preparing → "generating" (storyboard has no preparing sub-state)', () => {
    const job = makeJob({ type: 'storyboard', status: 'preparing' })
    const update = mapStoryboardJobToUpdate(job)
    expect(update.status).toBe('generating')
  })

  it('extracts scenes and counts clips on completed job', () => {
    const scenes = [
      { sceneTitle: 'Scene 1', clips: [{ story: 'A' } as never, { story: 'B' } as never] },
      { sceneTitle: 'Scene 2', clips: [{ story: 'C' } as never] },
    ]
    const job = makeJob({
      type: 'storyboard',
      status: 'completed',
      storyboard_result: {
        scenes,
        voicePrompts: [],
      },
    })
    const update = mapStoryboardJobToUpdate(job)
    expect(update.status).toBe('completed')
    expect(update.sceneCount).toBe(2)
    expect(update.clipCount).toBe(3)
    expect(update.scenes).toHaveLength(2)
  })

  it('maps failed to "failed" and includes error', () => {
    const job = makeJob({ type: 'storyboard', status: 'failed', error_message: 'LLM timeout' })
    const update = mapStoryboardJobToUpdate(job)
    expect(update.status).toBe('failed')
    expect(update.error).toBe('LLM timeout')
  })
})

// ---------------------------------------------------------------------------
// mapStoryboardEditorJobToUpdate
// ---------------------------------------------------------------------------

describe('mapStoryboardEditorJobToUpdate', () => {
  it('maps frame_type and operation through', () => {
    const job = makeJob({
      type: 'storyboard_editor',
      status: 'completed',
      frame_type: 'end',
      operation: 'remix',
      image_url: 'https://cdn.example.com/remixed.png',
    })
    const update = mapStoryboardEditorJobToUpdate(job)
    expect(update.frameType).toBe('end')
    expect(update.operation).toBe('remix')
    expect(update.imageUrl).toBe('https://cdn.example.com/remixed.png')
  })

  it('defaults frame_type to "start" when missing', () => {
    const job = makeJob({ type: 'storyboard_editor', status: 'pending' })
    const update = mapStoryboardEditorJobToUpdate(job)
    expect(update.frameType).toBe('start')
    expect(update.operation).toBe('generate')
  })
})

// ---------------------------------------------------------------------------
// subscribeToProjectJobs — Firestore subscription wiring (mocked)
// ---------------------------------------------------------------------------

describe('subscribeToProjectJobs (subscription wiring)', () => {
  beforeEach(() => {
    vi.mocked(onSnapshot).mockReset()
  })

  it('calls onSnapshot and invokes callback with mapped docs', () => {
    const job = makeJob()
    const fakeUnsubscribe = vi.fn()

    vi.mocked(onSnapshot).mockImplementation((_query, handler) => {
      const snapshot = {
        docs: [
          {
            id: job.id,
            data: () => ({ ...job }),
          },
        ],
      }
      ;(handler as (snap: typeof snapshot) => void)(snapshot)
      return fakeUnsubscribe
    })

    const callback = vi.fn()
    const unsub = subscribeToProjectJobs('proj-1', callback)

    expect(callback).toHaveBeenCalledOnce()
    const [jobs] = callback.mock.calls[0]
    expect(jobs).toHaveLength(1)
    expect(jobs[0].id).toBe('job-001')

    // Unsubscribe should call the returned Firestore unsubscribe
    unsub()
    expect(fakeUnsubscribe).toHaveBeenCalledOnce()
  })
})

// ---------------------------------------------------------------------------
// subscribeToActiveProjectJobs — filters terminal-status jobs
// ---------------------------------------------------------------------------

describe('subscribeToActiveProjectJobs (filters terminal jobs)', () => {
  beforeEach(() => {
    vi.mocked(onSnapshot).mockReset()
  })

  it('excludes completed, failed, and cancelled jobs from the callback', () => {
    const jobs: JobQueueDocument[] = [
      makeJob({ id: 'j1', status: 'generating' }),
      makeJob({ id: 'j2', status: 'completed' }),
      makeJob({ id: 'j3', status: 'failed' }),
      makeJob({ id: 'j4', status: 'cancelled' }),
      makeJob({ id: 'j5', status: 'pending' }),
    ]

    vi.mocked(onSnapshot).mockImplementation((_query, handler) => {
      const snapshot = {
        docs: jobs.map((j) => ({ id: j.id, data: () => ({ ...j }) })),
      }
      ;(handler as (snap: typeof snapshot) => void)(snapshot)
      return vi.fn()
    })

    const callback = vi.fn()
    subscribeToActiveProjectJobs('proj-1', callback)

    const [active] = callback.mock.calls[0]
    const ids = active.map((j: JobQueueDocument) => j.id)
    expect(ids).toContain('j1')
    expect(ids).toContain('j5')
    expect(ids).not.toContain('j2')
    expect(ids).not.toContain('j3')
    expect(ids).not.toContain('j4')
  })
})

// ---------------------------------------------------------------------------
// getActiveProjectJobs — one-time fetch, filters terminal jobs
// ---------------------------------------------------------------------------

describe('getActiveProjectJobs (one-time fetch)', () => {
  beforeEach(() => {
    vi.mocked(getDocs).mockReset()
  })

  it('resolves with only non-terminal jobs', async () => {
    const jobs: JobQueueDocument[] = [
      makeJob({ id: 'j1', status: 'pending' }),
      makeJob({ id: 'j2', status: 'generating' }),
      makeJob({ id: 'j3', status: 'completed' }),
    ]

    vi.mocked(getDocs).mockResolvedValue({
      docs: jobs.map((j) => ({ id: j.id, data: () => ({ ...j }) })),
    } as never)

    const result = await getActiveProjectJobs('proj-1')
    const ids = result.map((j) => j.id)
    expect(ids).toContain('j1')
    expect(ids).toContain('j2')
    expect(ids).not.toContain('j3')
  })
})
