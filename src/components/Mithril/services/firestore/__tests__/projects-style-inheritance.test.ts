import { describe, expect, it, vi, beforeEach } from 'vitest';

const mockAddDoc = vi.fn();
const mockGetDoc = vi.fn();
const mockGetDocs = vi.fn();

vi.mock('firebase/firestore', () => ({
  collection: vi.fn(() => ({})),
  doc: vi.fn(() => ({})),
  addDoc: (...args: unknown[]) => mockAddDoc(...args),
  getDoc: (...args: unknown[]) => mockGetDoc(...args),
  getDocs: (...args: unknown[]) => mockGetDocs(...args),
  setDoc: vi.fn(),
  updateDoc: vi.fn(),
  deleteDoc: vi.fn(),
  query: vi.fn(() => ({})),
  orderBy: vi.fn(() => ({})),
  where: vi.fn(() => ({})),
  Timestamp: { now: () => ({ seconds: 0, nanoseconds: 0 }) },
}));

vi.mock('@/lib/firestore', () => ({ db: {} }));
vi.mock('../s3/types', () => ({ getProjectPrefix: vi.fn() }));

import { createProject } from '../projects';

beforeEach(() => {
  vi.clearAllMocks();
  mockAddDoc.mockResolvedValue({ id: 'new-project-id' });
});

describe('createProject style continuity (#560)', () => {
  it('inherits predecessor styleId via explicit predecessorId', async () => {
    mockGetDoc.mockResolvedValue({
      exists: () => true,
      id: 'proj-1',
      data: () => ({ name: 'Episode 1', projectType: 'text-to-video', ownerId: 'user-1', styleId: 'wkw-itmfl' }),
    });

    await createProject({
      name: 'Episode 2',
      projectType: 'text-to-video',
      ownerId: 'user-1',
      predecessorId: 'proj-1',
    });

    const [, projectData] = mockAddDoc.mock.calls[0];
    expect(projectData.styleId).toBe('wkw-itmfl');
  });

  it('inherits predecessor styleId via seriesId + episodeNumber - 1 fallback', async () => {
    // #986: createProject validates the series before anything else.
    mockGetDoc.mockResolvedValue({
      exists: () => true,
      id: 'series-a',
      data: () => ({ name: 'A', projectType: 'text-to-video', ownerId: 'user-1' }),
    });
    mockGetDocs.mockResolvedValue({
      empty: false,
      docs: [
        {
          id: 'proj-1',
          data: () => ({ name: 'Episode 1', projectType: 'text-to-video', ownerId: 'user-1', seriesId: 'series-a', episodeNumber: 1, styleId: 'anime-2d' }),
        },
      ],
    });

    await createProject({
      name: 'Episode 2',
      projectType: 'text-to-video',
      ownerId: 'user-1',
      seriesId: 'series-a',
      episodeNumber: 2,
    });

    const [, projectData] = mockAddDoc.mock.calls[0];
    expect(projectData.styleId).toBe('anime-2d');
  });

  it('leaves unlinked episode unaffected (no styleId set)', async () => {
    await createProject({
      name: 'Standalone',
      projectType: 'text-to-video',
      ownerId: 'user-1',
    });

    expect(mockGetDoc).not.toHaveBeenCalled();
    expect(mockGetDocs).not.toHaveBeenCalled();
    const [, projectData] = mockAddDoc.mock.calls[0];
    expect(projectData.styleId).toBeUndefined();
  });

  it('respects an explicit styleId override over predecessor inheritance', async () => {
    mockGetDoc.mockResolvedValue({
      exists: () => true,
      id: 'proj-1',
      data: () => ({ name: 'Episode 1', projectType: 'text-to-video', ownerId: 'user-1', styleId: 'wkw-itmfl' }),
    });

    await createProject({
      name: 'Episode 2',
      projectType: 'text-to-video',
      ownerId: 'user-1',
      predecessorId: 'proj-1',
      styleId: 'custom-override',
    });

    expect(mockGetDoc).not.toHaveBeenCalled();
    const [, projectData] = mockAddDoc.mock.calls[0];
    expect(projectData.styleId).toBe('custom-override');
  });
});
