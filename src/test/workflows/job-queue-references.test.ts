/**
 * job-queue-references.test.ts
 *
 * #967: the reference snapshot an image job hands to the frame card.
 * firebase/firestore is mocked so jobQueue.ts imports without the SDK.
 */

import { describe, it, expect, vi } from 'vitest'

vi.mock('firebase/firestore', () => ({
  doc: vi.fn(),
  collection: vi.fn(),
  query: vi.fn(),
  where: vi.fn(),
  onSnapshot: vi.fn(() => vi.fn()),
  getDocs: vi.fn(),
}))

vi.mock('@/lib/firestore', () => ({ db: {} }))

import {
  mapImageJobToFrameUpdate,
  snapshotJobReferences,
  type JobQueueDocument,
} from '@/components/Mithril/services/firestore/jobQueue'

describe('snapshotJobReferences', () => {
  it('reads labels, roles and loaded by index', () => {
    expect(
      snapshotJobReferences({
        reference_urls: ['a', 'b', 'c'],
        reference_labels: ['C_TAEUK_PRESENT (Taeuk)', 'Throne room', 'Frame 2A'],
        reference_roles: ['sheet', 'background', 'prior_frame'],
        reference_loaded: [true, false, true],
      })
    ).toEqual([
      { url: 'a', label: 'C_TAEUK_PRESENT (Taeuk)', role: 'sheet', loaded: true },
      { url: 'b', label: 'Throne room', role: 'background', loaded: false },
      { url: 'c', label: 'Frame 2A', role: 'prior_frame', loaded: true },
    ])
  })

  it('leaves role and loaded out on a job from before roles, keeping the labels', () => {
    const snapshot = snapshotJobReferences({ reference_urls: ['a'], reference_labels: ['Taeuk'] })
    expect(snapshot).toEqual([{ url: 'a', label: 'Taeuk' }])
    expect(snapshot?.[0]).not.toHaveProperty('role')
    expect(snapshot?.[0]).not.toHaveProperty('loaded')
  })

  it('uses an empty label when the job has none', () => {
    expect(snapshotJobReferences({ reference_urls: ['a'] })).toEqual([{ url: 'a', label: '' }])
  })

  it('gives an empty list for a job that sent no references, undefined for a doc with no list at all', () => {
    expect(snapshotJobReferences({ reference_urls: [] })).toEqual([])
    expect(snapshotJobReferences({})).toBeUndefined()
  })

  it('never emits an undefined field, which Firestore rejects', () => {
    const [ref] = snapshotJobReferences({ reference_urls: ['a'], reference_roles: [''], reference_loaded: [] }) ?? []
    expect(Object.values(ref).every((v) => v !== undefined)).toBe(true)
  })
})

describe('mapImageJobToFrameUpdate references', () => {
  it('carries the snapshot on the frame update', () => {
    const job = {
      id: 'job-1',
      status: 'completed',
      progress: 1,
      scene_index: 0,
      clip_index: 0,
      reference_urls: ['a'],
      reference_labels: ['Taeuk'],
      reference_roles: ['sheet'],
      reference_loaded: [true],
    } as unknown as JobQueueDocument

    expect(mapImageJobToFrameUpdate(job).references).toEqual([
      { url: 'a', label: 'Taeuk', role: 'sheet', loaded: true },
    ])
  })
})
