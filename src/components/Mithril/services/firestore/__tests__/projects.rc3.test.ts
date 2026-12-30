import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mockAddDoc = vi.fn();
const mockGetDoc = vi.fn();

vi.mock('firebase/firestore', () => ({
  collection: vi.fn(() => ({})),
  doc: vi.fn((_db: unknown, ...path: string[]) => ({ path: path.join('/') })),
  addDoc: (...args: unknown[]) => mockAddDoc(...args),
  getDoc: (...args: unknown[]) => mockGetDoc(...args),
  getDocs: vi.fn(),
  setDoc: vi.fn(),
  updateDoc: vi.fn(),
  deleteDoc: vi.fn(),
  query: vi.fn(() => ({})),
  orderBy: vi.fn(() => ({})),
  where: vi.fn(() => ({})),
  arrayUnion: vi.fn(),
  Timestamp: { now: () => ({ seconds: 0, nanoseconds: 0 }) },
}));
vi.mock('@/lib/firestore', () => ({ db: {} }));
vi.mock('../../s3/types', () => ({ getProjectPrefix: vi.fn() }));

import { createProject } from '../projects';
import type { ProjectType } from '../../../config/projectTypes';

const create = async (projectType: ProjectType) => {
  await createProject({ name: 'P', projectType, ownerId: 'u1' });
  return mockAddDoc.mock.calls[0][1].projectType as ProjectType;
};

beforeEach(() => {
  vi.clearAllMocks();
  mockAddDoc.mockResolvedValue({ id: 'new' });
});
afterEach(() => {
  vi.unstubAllEnvs();
});

describe('createProject RC3 mapping (#991 D2)', () => {
  it.each([
    ['text-to-video', 'text-to-video-rc3'],
    ['webnovel-trailer', 'webnovel-trailer-rc3'],
    ['text-to-video-nsfw', 'text-to-video-nsfw'],
    ['webnovel-trailer-nsfw', 'webnovel-trailer-nsfw'],
    ['manga-to-video', 'manga-to-video'],
  ] as const)('flag ON: %s is stored as %s', async (input, stored) => {
    vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', 'true');
    expect(await create(input)).toBe(stored);
  });

  it.each(['text-to-video', 'webnovel-trailer', 'text-to-video-nsfw'] as const)(
    'flag OFF: %s is stored unchanged',
    async (input) => {
      vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', '');
      expect(await create(input)).toBe(input);
    },
  );

  it('both flags ON: a manga project is an RC3 comic that opens on Comic (#1209)', async () => {
    vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', 'true');
    vi.stubEnv('NEXT_PUBLIC_RC3_COMIC_ENABLED', 'true');
    expect(await create('manga-to-video')).toBe('manga-to-video-rc3');
    expect(mockAddDoc.mock.calls[0][1].currentStage).toBe(46);
  });

  it('flag ON: a text-to-video series still accepts the RC3 project', async () => {
    vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', 'true');
    mockGetDoc.mockResolvedValue({
      exists: () => true,
      id: 's1',
      data: () => ({ name: 'S', projectType: 'text-to-video', ownerId: 'u1' }),
    });
    await expect(
      createProject({ name: 'P', projectType: 'text-to-video', ownerId: 'u1', seriesId: 's1' }),
    ).resolves.toBe('new');
  });
});
