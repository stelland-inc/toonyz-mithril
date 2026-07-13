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

const mockGetWebnovelTrailerClips = vi.fn();
vi.mock('../webnovelTrailer', () => ({
  getWebnovelTrailerClips: (...args: unknown[]) => mockGetWebnovelTrailerClips(...args),
}));

const mockGetCsvVideoClips = vi.fn();
vi.mock('../csvVideo', () => ({
  getCsvVideoClips: (...args: unknown[]) => mockGetCsvVideoClips(...args),
}));

const mockGetI2VVideoClips = vi.fn();
vi.mock('../i2vVideo', () => ({
  getI2VVideoClips: (...args: unknown[]) => mockGetI2VVideoClips(...args),
}));

import {
  resolvePredecessor,
  resolvePredecessorTerminalFrame,
  resolvePredecessorFinalClip,
} from '../episodeContinuity';
import type { ProjectMetadata, ImageGenFrameDocument, VideoClipDocument } from '../types';
import type { WebnovelTrailerClipDocument } from '../webnovelTrailer';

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
  // Default: no clips in any collection unless a test provides them.
  mockGetVideoClips.mockResolvedValue([]);
  mockGetWebnovelTrailerClips.mockResolvedValue([]);
  mockGetCsvVideoClips.mockResolvedValue([]);
  mockGetI2VVideoClips.mockResolvedValue([]);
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

  it('picks the last part even when an earlier part has a higher sceneIndex', async () => {
    const meta = makeProject({ predecessorId: 'proj-terminal-parts', seriesId: 'series-a' });
    mockGetProject.mockResolvedValue(makeProject({ id: 'proj-terminal-parts', seriesId: 'series-a' }));
    mockGetImageGenFrames.mockResolvedValue([
      // Part 0 has more scenes; its max sceneIndex must NOT win.
      {
        id: 'p0-s5',
        partIndex: 0,
        sceneIndex: 5,
        clipIndex: 0,
        status: 'completed',
        imageRef: 'part0-scene5',
        remixImageRef: null,
        editedImageRef: null,
      },
      // Part 1 is the real end of the episode.
      {
        id: 'p1-s0',
        partIndex: 1,
        sceneIndex: 0,
        clipIndex: 1,
        status: 'completed',
        imageRef: 'part1-scene0-clip1',
        remixImageRef: null,
        editedImageRef: null,
      },
    ] as ImageGenFrameDocument[]);

    const url = await resolvePredecessorTerminalFrame(meta);

    expect(url).toBe('part1-scene0-clip1');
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
    // text-to-video-anime-bg is the type whose video stage is VideoGenerator.
    mockGetProject.mockResolvedValue(
      makeProject({ id: 'proj-1', seriesId: 'series-a', projectType: 'text-to-video-anime-bg' })
    );
    mockGetVideoClips.mockResolvedValue([
      { sceneIndex: 0, clipIndex: 0, videoRef: 's3://clip-0-0' },
      { sceneIndex: 1, clipIndex: 0, videoRef: 's3://clip-1-0' },
      { sceneIndex: 1, clipIndex: 1, videoRef: null },
    ] as VideoClipDocument[]);

    const clip = await resolvePredecessorFinalClip(meta);

    expect(clip?.videoRef).toBe('s3://clip-1-0');
  });

  it('picks the last part even when an earlier part has a higher sceneIndex', async () => {
    const meta = makeProject({ predecessorId: 'proj-clip-parts', seriesId: 'series-a' });
    mockGetProject.mockResolvedValue(
      makeProject({ id: 'proj-clip-parts', seriesId: 'series-a', projectType: 'text-to-video-anime-bg' })
    );
    mockGetVideoClips.mockResolvedValue([
      { partIndex: 0, sceneIndex: 9, clipIndex: 0, videoRef: 's3://part0-scene9' },
      { partIndex: 2, sceneIndex: 0, clipIndex: 0, videoRef: 's3://part2-scene0' },
    ] as VideoClipDocument[]);

    const clip = await resolvePredecessorFinalClip(meta);

    expect(clip?.videoRef).toBe('s3://part2-scene0');
  });

  it('reads the trailer collection for a webnovel-trailer predecessor and resolves the selected variant', async () => {
    const meta = makeProject({ predecessorId: 'proj-trailer', seriesId: 'series-a' });
    mockGetProject.mockResolvedValue(
      makeProject({ id: 'proj-trailer', seriesId: 'series-a', projectType: 'webnovel-trailer' })
    );
    mockGetWebnovelTrailerClips.mockResolvedValue([
      {
        partIndex: 0,
        sceneIndex: 0,
        clipIndex: 0,
        videoRef: null,
        s3FileName: null,
        selectedVariant: 'B',
        videoRefA: 's3://variant-a',
        videoRefB: 's3://variant-b',
        s3FileNameB: 'file-b.mp4',
        providerId: 'veo3',
      },
    ] as WebnovelTrailerClipDocument[]);

    const clip = await resolvePredecessorFinalClip(meta);

    expect(clip?.videoRef).toBe('s3://variant-b');
    expect(clip?.s3FileName).toBe('file-b.mp4');
    expect(clip?.providerId).toBe('veo3');
    // Standard video collection must not be consulted for a trailer project.
    expect(mockGetVideoClips).not.toHaveBeenCalled();
  });

  it('reads the VideoGenerator collection for a text-to-video predecessor', async () => {
    const meta = makeProject({ predecessorId: 'proj-std', seriesId: 'series-a' });
    mockGetProject.mockResolvedValue(
      makeProject({ id: 'proj-std', seriesId: 'series-a', projectType: 'text-to-video-anime-bg' })
    );
    mockGetVideoClips.mockResolvedValue([
      { partIndex: 0, sceneIndex: 0, clipIndex: 0, videoRef: 's3://video-clip', s3FileName: null },
    ] as VideoClipDocument[]);

    const clip = await resolvePredecessorFinalClip(meta);

    expect(clip?.videoRef).toBe('s3://video-clip');
    expect(mockGetWebnovelTrailerClips).not.toHaveBeenCalled();
  });

  it('reads the CsvVideoGenerator collection for a manga-to-video predecessor', async () => {
    const meta = makeProject({ predecessorId: 'proj-csv', seriesId: 'series-a' });
    mockGetProject.mockResolvedValue(
      makeProject({ id: 'proj-csv', seriesId: 'series-a', projectType: 'manga-to-video' })
    );
    mockGetCsvVideoClips.mockResolvedValue([
      { sceneIndex: 0, clipIndex: 0, videoRef: 's3://csv-0-0', s3FileName: null },
      { sceneIndex: 2, clipIndex: 0, videoRef: 's3://csv-2-0', s3FileName: null },
    ]);

    const clip = await resolvePredecessorFinalClip(meta);

    expect(clip?.videoRef).toBe('s3://csv-2-0');
    expect(mockGetVideoClips).not.toHaveBeenCalled();
    expect(mockGetWebnovelTrailerClips).not.toHaveBeenCalled();
  });

  it('reads the I2VVideoGenerator collection for a legacy image-to-video predecessor', async () => {
    const meta = makeProject({ predecessorId: 'proj-i2v', seriesId: 'series-a' });
    mockGetProject.mockResolvedValue(
      makeProject({ id: 'proj-i2v', seriesId: 'series-a', projectType: 'image-to-video' })
    );
    mockGetI2VVideoClips.mockResolvedValue([
      { sceneIndex: 0, clipIndex: 0, videoRef: 's3://i2v-0-0', s3FileName: null },
    ]);

    const clip = await resolvePredecessorFinalClip(meta);

    expect(clip?.videoRef).toBe('s3://i2v-0-0');
  });

  it('returns null for a project type with no video stage', async () => {
    const meta = makeProject({ predecessorId: 'proj-v2v', seriesId: 'series-a' });
    mockGetProject.mockResolvedValue(
      makeProject({ id: 'proj-v2v', seriesId: 'series-a', projectType: 'video-to-video' })
    );

    const clip = await resolvePredecessorFinalClip(meta);

    expect(clip).toBeNull();
  });

  it('returns null when there is no predecessor', async () => {
    const meta = makeProject();

    const clip = await resolvePredecessorFinalClip(meta);

    expect(clip).toBeNull();
    expect(mockGetVideoClips).not.toHaveBeenCalled();
    expect(mockGetWebnovelTrailerClips).not.toHaveBeenCalled();
  });
});
