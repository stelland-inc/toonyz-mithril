import { describe, expect, it, vi, beforeEach } from 'vitest';

const mockGetDocs = vi.fn();

vi.mock('firebase/firestore', () => ({
  collection: vi.fn(() => ({})),
  query: vi.fn(() => ({})),
  where: vi.fn(() => ({})),
  getDocs: (...args: unknown[]) => mockGetDocs(...args),
}));

vi.mock('@/lib/firestore', () => ({ db: {} }));

const mockGetProject = vi.fn();
vi.mock('../projects', () => ({
  getProject: (...args: unknown[]) => mockGetProject(...args),
}));

const mockGetImageGenFrames = vi.fn();
vi.mock('../imageGen', () => ({
  getImageGenFrames: (...args: unknown[]) => mockGetImageGenFrames(...args),
}));

const mockGetVideoClips = vi.fn();
vi.mock('../video', () => ({
  getVideoClips: (...args: unknown[]) => mockGetVideoClips(...args),
}));

import {
  resolvePredecessor,
  resolvePredecessorTerminalFrame,
  resolvePredecessorFinalClip,
} from '../episodeContinuity';
import type { ProjectMetadata, ImageGenFrameDocument, VideoClipDocument } from '../types';

function makeProject(overrides: Partial<ProjectMetadata> = {}): ProjectMetadata {
  return {
    id: 'proj-2',
    name: 'Episode 2',
    projectType: 'text-to-video',
    createdAt: {} as never,
    updatedAt: {} as never,
    currentStage: 1,
    ownerId: 'user-1',
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('resolvePredecessor', () => {
  it('uses explicit predecessorId when set', async () => {
    const meta = makeProject({ predecessorId: 'proj-1', seriesId: 'series-a' });
    mockGetProject.mockResolvedValue(makeProject({ id: 'proj-1', seriesId: 'series-a' }));

    const result = await resolvePredecessor(meta);

    expect(mockGetProject).toHaveBeenCalledWith('proj-1');
    expect(result?.id).toBe('proj-1');
  });

  it('rejects a predecessorId pointing outside the current series', async () => {
    const meta = makeProject({ predecessorId: 'proj-1', seriesId: 'series-a' });
    mockGetProject.mockResolvedValue(makeProject({ id: 'proj-1', seriesId: 'series-b' }));

    const result = await resolvePredecessor(meta);

    expect(result).toBeNull();
  });

  it('falls back to episodeNumber - 1 within the same series', async () => {
    const meta = makeProject({ seriesId: 'series-a', episodeNumber: 2 });
    mockGetDocs.mockResolvedValue({
      empty: false,
      docs: [
        {
          id: 'proj-1',
          data: () => ({
            name: 'Episode 1',
            projectType: 'text-to-video',
            ownerId: 'user-1',
            seriesId: 'series-a',
            episodeNumber: 1,
          }),
        },
      ],
    });

    const result = await resolvePredecessor(meta);

    expect(result?.id).toBe('proj-1');
  });

  it('returns null when no predecessorId, seriesId, or episodeNumber is set', async () => {
    const meta = makeProject();

    const result = await resolvePredecessor(meta);

    expect(result).toBeNull();
    expect(mockGetProject).not.toHaveBeenCalled();
    expect(mockGetDocs).not.toHaveBeenCalled();
  });
});

describe('resolvePredecessorTerminalFrame', () => {
  it('returns the last completed frame url, preferring edited > remix > raw', async () => {
    const meta = makeProject({ predecessorId: 'proj-terminal-1', seriesId: 'series-a' });
    mockGetProject.mockResolvedValue(makeProject({ id: 'proj-terminal-1', seriesId: 'series-a' }));
    mockGetImageGenFrames.mockResolvedValue([
      {
        id: 'f1',
        sceneIndex: 0,
        clipIndex: 0,
        status: 'completed',
        imageRef: 'raw-0-0',
        remixImageRef: null,
        editedImageRef: null,
      },
      {
        id: 'f2',
        sceneIndex: 1,
        clipIndex: 0,
        status: 'completed',
        imageRef: 'raw-1-0',
        remixImageRef: 'remix-1-0',
        editedImageRef: 'edited-1-0',
      },
      {
        id: 'f3',
        sceneIndex: 1,
        clipIndex: 1,
        status: 'pending',
        imageRef: 'raw-1-1',
        remixImageRef: null,
        editedImageRef: null,
      },
    ] as ImageGenFrameDocument[]);

    const url = await resolvePredecessorTerminalFrame(meta);

    expect(url).toBe('edited-1-0');
  });

  it('returns null when no predecessor frame is completed', async () => {
    const meta = makeProject({ predecessorId: 'proj-terminal-2', seriesId: 'series-a' });
    mockGetProject.mockResolvedValue(makeProject({ id: 'proj-terminal-2', seriesId: 'series-a' }));
    mockGetImageGenFrames.mockResolvedValue([
      {
        id: 'f1',
        sceneIndex: 0,
        clipIndex: 0,
        status: 'pending',
        imageRef: 'raw-0-0',
        remixImageRef: null,
        editedImageRef: null,
      },
    ] as ImageGenFrameDocument[]);

    const url = await resolvePredecessorTerminalFrame(meta);

    expect(url).toBeNull();
  });

  it('returns null when there is no predecessor', async () => {
    const meta = makeProject();

    const url = await resolvePredecessorTerminalFrame(meta);

    expect(url).toBeNull();
    expect(mockGetImageGenFrames).not.toHaveBeenCalled();
  });
});

describe('resolvePredecessorFinalClip', () => {
  it('returns the last clip that has a videoRef', async () => {
    const meta = makeProject({ predecessorId: 'proj-1', seriesId: 'series-a' });
    mockGetProject.mockResolvedValue(makeProject({ id: 'proj-1', seriesId: 'series-a' }));
    mockGetVideoClips.mockResolvedValue([
      { sceneIndex: 0, clipIndex: 0, videoRef: 's3://clip-0-0' },
      { sceneIndex: 1, clipIndex: 0, videoRef: 's3://clip-1-0' },
      { sceneIndex: 1, clipIndex: 1, videoRef: null },
    ] as VideoClipDocument[]);

    const clip = await resolvePredecessorFinalClip(meta);

    expect(clip?.videoRef).toBe('s3://clip-1-0');
  });

  it('returns null when there is no predecessor', async () => {
    const meta = makeProject();

    const clip = await resolvePredecessorFinalClip(meta);

    expect(clip).toBeNull();
    expect(mockGetVideoClips).not.toHaveBeenCalled();
  });
});
