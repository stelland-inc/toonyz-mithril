import { describe, expect, it, vi, beforeEach } from 'vitest';

const mockAddDoc = vi.fn();
const mockGetDoc = vi.fn();
const mockGetDocs = vi.fn();
const mockSetDoc = vi.fn();

vi.mock('firebase/firestore', () => ({
  collection: vi.fn((_db: unknown, ...segments: string[]) => ({ path: segments.join('/') })),
  doc: vi.fn((_db: unknown, ...segments: string[]) => ({ path: segments.join('/') })),
  addDoc: (...args: unknown[]) => mockAddDoc(...args),
  getDoc: (...args: unknown[]) => mockGetDoc(...args),
  getDocs: (...args: unknown[]) => mockGetDocs(...args),
  setDoc: (...args: unknown[]) => mockSetDoc(...args),
  updateDoc: vi.fn(),
  deleteDoc: vi.fn(),
  arrayUnion: vi.fn(),
  query: vi.fn(() => ({})),
  orderBy: vi.fn(() => ({})),
  where: vi.fn(() => ({})),
  Timestamp: { now: () => ({ seconds: 0, nanoseconds: 0 }) },
}));

vi.mock('@/lib/firestore', () => ({ db: {} }));
vi.mock('../../s3/types', () => ({ getProjectPrefix: (id: string) => `projects/${id}/` }));

import { copyProject } from '../projects';

const SOURCE = 'src-proj';
const DEST = 'dest-proj';
const ADAPTATION_ROOT = `projects/${SOURCE}/storyAdaptation/data`;
const ADAPTATION_PARTS = `${ADAPTATION_ROOT}/parts`;
const ADMIN = { id: 'u1', role: 'admin' } as const;

const reviewedAt = { seconds: 10, nanoseconds: 0, toDate: () => new Date(10_000) };

const partData = {
  projectId: SOURCE,
  partIndex: 0,
  jobId: 'job-1',
  reviewedJobId: 'job-1',
  originalJobId: 'job-1',
  reviewedAt,
  reviewedBy: { id: 'u1', name: 'PD' },
  adaptedScenes: [{ imageUrl: `https://cdn/projects/${SOURCE}/a.png` }],
};

function writtenTo(path: string) {
  return mockSetDoc.mock.calls.find(([ref]) => ref.path === path)?.[1];
}

beforeEach(() => {
  vi.clearAllMocks();
  mockAddDoc.mockResolvedValue({ id: DEST });
  mockGetDocs.mockImplementation(async (ref: { path: string }) => ({
    docs: ref.path === ADAPTATION_PARTS ? [{ id: 'part_0', data: () => partData }] : [],
  }));
  mockGetDoc.mockImplementation(async (ref: { path: string }) => {
    if (ref.path === `projects/${SOURCE}`) {
      return {
        exists: () => true,
        id: SOURCE,
        data: () => ({ name: 'Source', projectType: 'text-to-video', ownerId: 'u1' }),
      };
    }
    if (ref.path === `projects/${DEST}`) {
      return { exists: () => true, id: DEST, data: () => ({ name: 'Copy', ownerId: 'u1' }) };
    }
    if (ref.path === ADAPTATION_ROOT) {
      return { exists: () => true, data: () => ({ projectId: SOURCE, jobId: 'job-0' }) };
    }
    return { exists: () => false, data: () => ({}) };
  });
});

describe('copyProject Story Adaptation (#978)', () => {
  it('stamps copiedFromProjectId on the project root', async () => {
    await copyProject(SOURCE, 'Copy', ADMIN);

    expect(mockAddDoc.mock.calls[0][1].copiedFromProjectId).toBe(SOURCE);
  });

  it('copies a part with approval kept and the copy stamped', async () => {
    await copyProject(SOURCE, 'Copy', ADMIN);

    const copied = writtenTo(`projects/${DEST}/storyAdaptation/data/parts/part_0`);
    expect(copied).toMatchObject({
      projectId: DEST,
      copiedFromProjectId: SOURCE,
      jobId: 'job-1',
      reviewedJobId: 'job-1',
      originalJobId: 'job-1',
      reviewedBy: { id: 'u1', name: 'PD' },
    });
    expect(copied.reviewedAt).toBe(reviewedAt);
  });

  it('rewrites the S3 prefix inside the copied part', async () => {
    await copyProject(SOURCE, 'Copy', ADMIN);

    const copied = writtenTo(`projects/${DEST}/storyAdaptation/data/parts/part_0`);
    expect(copied.adaptedScenes[0].imageUrl).toBe(`https://cdn/projects/${DEST}/a.png`);
  });

  it('copies and stamps the legacy single storyAdaptation/data doc', async () => {
    await copyProject(SOURCE, 'Copy', ADMIN);

    expect(writtenTo(`projects/${DEST}/storyAdaptation/data`)).toMatchObject({
      projectId: DEST,
      copiedFromProjectId: SOURCE,
      jobId: 'job-0',
    });
  });

  it('still resets job ids on other stages', async () => {
    mockGetDoc.mockImplementation(async (ref: { path: string }) =>
      ref.path === `projects/${SOURCE}` || ref.path === `projects/${DEST}`
        ? { exists: () => true, id: ref.path.split('/')[1], data: () => ({ ownerId: 'u1' }) }
        : ref.path === `projects/${SOURCE}/storyboard/data`
          ? { exists: () => true, data: () => ({ jobId: 'job-9', title: 't' }) }
          : { exists: () => false, data: () => ({}) }
    );

    await copyProject(SOURCE, 'Copy', ADMIN);

    expect(writtenTo(`projects/${DEST}/storyboard/data`)).toEqual({ title: 't' });
  });
});

describe('copyProject content language (#1122 R10)', () => {
  it('carries outputLanguage', async () => {
    const original = mockGetDoc.getMockImplementation()!;
    mockGetDoc.mockImplementation(async (ref: { path: string }) =>
      ref.path === `projects/${SOURCE}`
        ? {
            exists: () => true,
            id: SOURCE,
            data: () => ({ name: 'Source', projectType: 'text-to-video-rc3', ownerId: 'u1', outputLanguage: 'en', outputLanguageKept: 'en' }),
          }
        : original(ref)
    );

    await copyProject(SOURCE, 'Copy', ADMIN);

    expect(mockAddDoc.mock.calls[0][1].outputLanguage).toBe('en');
    // #1148 D8: a copy may get a new story, so it is checked again.
    expect(mockAddDoc.mock.calls[0][1]).not.toHaveProperty('outputLanguageKept');
  });

  it('adds no field when the source has none', async () => {
    await copyProject(SOURCE, 'Copy', ADMIN);

    expect(mockAddDoc.mock.calls[0][1]).not.toHaveProperty('outputLanguage');
  });
});

describe('copyProject comic pages (#1209)', () => {
  it.each([
    ['manga-to-video-rc3', { fileName: '1.png', originalPageId: 'page-x' }],
    ['manga-to-video', { fileName: '1.png' }],
  ])('%s', async (projectType, expected) => {
    const original = mockGetDoc.getMockImplementation()!;
    mockGetDoc.mockImplementation(async (ref: { path: string }) =>
      ref.path === `projects/${SOURCE}`
        ? { exists: () => true, id: SOURCE, data: () => ({ name: 'Source', projectType, ownerId: 'u1' }) }
        : original(ref)
    );
    mockGetDocs.mockImplementation(async (ref: { path: string }) => ({
      docs: ref.path === `projects/${SOURCE}/imageSplitter/data/pages`
        ? [{ id: 'page_0', data: () => ({ fileName: '1.png', originalPageId: 'page-x', jobId: 'j' }) }]
        : [],
    }));

    await copyProject(SOURCE, 'Copy', ADMIN);

    expect(writtenTo(`projects/${DEST}/imageSplitter/data/pages/page_0`)).toEqual(expected);
  });
});

describe('copyProject comic picks (#1209)', () => {
  it("points a character's picked panels at the copy's own files", async () => {
    const path = `projects/${SOURCE}/propDesigner/settings/props`;
    const comicPanels = [{ pageId: 'page-1', box: [0, 0, 10, 10], url: `https://cdn/projects/${SOURCE}/props/c/panel.webp` }];
    mockGetDocs.mockImplementation(async (ref: { path: string }) => ({
      docs: ref.path === path ? [{ id: 'c', data: () => ({ comicPanels, comicRosterId: 'R1' }) }] : [],
    }));

    await copyProject(SOURCE, 'Copy', ADMIN);

    expect(writtenTo(`projects/${DEST}/propDesigner/settings/props/c`)).toMatchObject({
      comicRosterId: 'R1',
      comicPanels: [{ pageId: 'page-1', box: [0, 0, 10, 10], url: `https://cdn/projects/${DEST}/props/c/panel.webp` }],
    });
  });
});
