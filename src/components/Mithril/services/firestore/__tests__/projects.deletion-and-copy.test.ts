/**
 * D-4 (owner decision 2026-11-27, src/lib/projectDeletion.ts): the Sandbox rules refuse a client delete of a project
 * document. So `deleteProject` stops before touching anything, and a copy that cannot be finished is kept, marked
 * failed and hidden instead of being deleted. Copies start unfinished (hidden, no series) until `finalizeProjectCopy`.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mockAddDoc = vi.fn();
const mockGetDoc = vi.fn();
const mockGetDocs = vi.fn();
const mockSetDoc = vi.fn();
const mockUpdateDoc = vi.fn();
const mockDeleteDoc = vi.fn();

vi.mock('firebase/firestore', () => ({
  collection: vi.fn((_db: unknown, ...segments: string[]) => ({ path: segments.join('/') })),
  doc: vi.fn((_db: unknown, ...segments: string[]) => ({ path: segments.join('/') })),
  addDoc: (...args: unknown[]) => mockAddDoc(...args),
  getDoc: (...args: unknown[]) => mockGetDoc(...args),
  getDocs: (...args: unknown[]) => mockGetDocs(...args),
  setDoc: (...args: unknown[]) => mockSetDoc(...args),
  updateDoc: (...args: unknown[]) => mockUpdateDoc(...args),
  deleteDoc: (...args: unknown[]) => mockDeleteDoc(...args),
  arrayUnion: vi.fn(),
  serverTimestamp: () => 'SERVER_TIMESTAMP',
  deleteField: () => 'DELETE_FIELD',
  query: vi.fn((ref: { path: string }) => ref),
  orderBy: vi.fn(() => ({})),
  where: vi.fn(() => ({})),
  Timestamp: { now: () => ({ seconds: 0, nanoseconds: 0 }) },
}));

vi.mock('@/lib/firestore', () => ({ db: {} }));
vi.mock('../../s3/types', () => ({ getProjectPrefix: (id: string) => `projects/${id}/` }));

import {
  copyProject,
  deleteProject,
  finalizeProjectCopy,
  getProject,
  isUnfinishedOrArchivedProject,
  listProjects,
  listProjectsBySeries,
  markProjectCopyFailed,
  ProjectCopyIncompleteError,
} from '../projects';
import { ProjectDeletionUnavailableError } from '@/lib/projectDeletion';

const SOURCE = 'src-proj';
const DEST = 'dest-proj';
const ADMIN = { id: 'u1', role: 'admin' } as const;
const OWNER = { id: 'u1', role: 'user' } as const;

type Doc = Record<string, unknown>;
let docs: Record<string, Doc>;

const snap = (path: string) => {
  const data = docs[path];
  return { id: path.split('/').pop(), exists: () => data !== undefined, data: () => data };
};

function updatesTo(path: string) {
  return mockUpdateDoc.mock.calls.filter(([ref]) => ref.path === path).map(([, data]) => data);
}

beforeEach(() => {
  vi.clearAllMocks();
  docs = {
    [`projects/${SOURCE}`]: { name: 'Source', projectType: 'text-to-video', ownerId: 'u1', seriesId: 'S1', currentStage: 3 },
  };
  mockGetDoc.mockImplementation(async (ref: { path: string }) => snap(ref.path));
  mockGetDocs.mockResolvedValue({ docs: [] });
  mockAddDoc.mockImplementation(async (_ref: unknown, data: Doc) => {
    docs[`projects/${DEST}`] = data;
    return { id: DEST };
  });
  mockUpdateDoc.mockImplementation(async (ref: { path: string }, data: Doc) => {
    docs[ref.path] = { ...docs[ref.path], ...data };
  });
  mockSetDoc.mockResolvedValue(undefined);
  mockDeleteDoc.mockResolvedValue(undefined);
});

describe('deleteProject while project deletion is unavailable', () => {
  it.each([[undefined], [OWNER], [ADMIN]])('throws before any read or delete (user %o)', async (user) => {
    await expect(deleteProject(SOURCE, user)).rejects.toBeInstanceOf(ProjectDeletionUnavailableError);
    expect(mockGetDoc).not.toHaveBeenCalled();
    expect(mockGetDocs).not.toHaveBeenCalled();
    expect(mockDeleteDoc).not.toHaveBeenCalled();
    expect(docs[`projects/${SOURCE}`]).toBeDefined();
  });
});

describe('copyProject', () => {
  it('creates the copy unfinished and without a series, and returns it', async () => {
    const copy = await copyProject(SOURCE, ' Copy ', ADMIN);
    const created = mockAddDoc.mock.calls[0][1] as Doc;
    expect(created).toMatchObject({ name: 'Copy', ownerId: 'u1', copiedFromProjectId: SOURCE, copyStatus: 'copying' });
    expect(created).not.toHaveProperty('seriesId');
    expect(copy.id).toBe(DEST);
    expect(copy.copyStatus).toBe('copying');
    expect(updatesTo(`projects/${DEST}`)).toEqual([{ updatedAt: { seconds: 0, nanoseconds: 0 } }]);
  });

  it('never writes the source project', async () => {
    await copyProject(SOURCE, 'Copy', ADMIN);
    expect(updatesTo(`projects/${SOURCE}`)).toEqual([]);
    expect(mockSetDoc.mock.calls.filter(([ref]) => ref.path === `projects/${SOURCE}`)).toEqual([]);
    expect(mockDeleteDoc).not.toHaveBeenCalled();
  });

  it('keeps a copy whose documents failed: marks it failed and archived, deletes nothing', async () => {
    const boom = new Error('quota');
    mockGetDoc.mockImplementation(async (ref: { path: string }) => {
      if (ref.path === `projects/${SOURCE}/chapter/data`) throw boom;
      return snap(ref.path);
    });
    const error = await copyProject(SOURCE, 'Copy', ADMIN).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ProjectCopyIncompleteError);
    expect((error as ProjectCopyIncompleteError).copyProjectId).toBe(DEST);
    expect((error as { cause?: unknown }).cause).toBe(boom);
    expect(updatesTo(`projects/${DEST}`)).toEqual([
      {
        copyStatus: 'failed',
        archivedAt: 'SERVER_TIMESTAMP',
        copyError: 'Error: quota',
        seriesId: 'DELETE_FIELD',
        updatedAt: { seconds: 0, nanoseconds: 0 },
      },
    ]);
    expect(mockDeleteDoc).not.toHaveBeenCalled();
    expect(updatesTo(`projects/${SOURCE}`)).toEqual([]);
  });

  it('still reports the kept copy when marking it failed fails too', async () => {
    mockGetDoc.mockImplementation(async (ref: { path: string }) => {
      if (ref.path === `projects/${SOURCE}/chapter/data`) throw new Error('quota');
      return snap(ref.path);
    });
    mockUpdateDoc.mockRejectedValue(new Error('offline'));
    await expect(copyProject(SOURCE, 'Copy', ADMIN)).rejects.toBeInstanceOf(ProjectCopyIncompleteError);
    expect(mockDeleteDoc).not.toHaveBeenCalled();
  });

  it('creates nothing and marks nothing when the source cannot be read', async () => {
    await expect(copyProject('missing', 'Copy', ADMIN)).rejects.toThrow('Project not found');
    expect(mockAddDoc).not.toHaveBeenCalled();
    expect(mockUpdateDoc).not.toHaveBeenCalled();
  });
});

describe('finalizeProjectCopy', () => {
  beforeEach(() => {
    docs[`projects/${DEST}`] = { name: 'Copy', projectType: 'text-to-video', ownerId: 'u1', copyStatus: 'copying' };
  });

  it("marks the copy ready, gives it the source's series and returns it as a valid project", async () => {
    const copy = await finalizeProjectCopy(DEST, { seriesId: 'S1' }, OWNER);
    expect(updatesTo(`projects/${DEST}`)).toEqual([
      { copyStatus: 'ready', seriesId: 'S1', updatedAt: { seconds: 0, nanoseconds: 0 } },
    ]);
    expect(copy).toMatchObject({ id: DEST, copyStatus: 'ready', seriesId: 'S1' });
  });

  it('writes no series for a source without one', async () => {
    await finalizeProjectCopy(DEST, {}, OWNER);
    expect(updatesTo(`projects/${DEST}`)).toEqual([{ copyStatus: 'ready', updatedAt: { seconds: 0, nanoseconds: 0 } }]);
  });

  it('throws when the finished copy cannot be read back', async () => {
    await expect(finalizeProjectCopy(DEST, {}, { id: 'someone-else', role: 'user' })).rejects.toThrow(
      'Failed to fetch the finished copy',
    );
  });
});

describe('markProjectCopyFailed', () => {
  it('writes the failure, server time and a short reason, and deletes nothing', async () => {
    await markProjectCopyFailed(DEST, new Error('x'.repeat(500)));
    const [update] = updatesTo(`projects/${DEST}`);
    expect(update).toMatchObject({ copyStatus: 'failed', archivedAt: 'SERVER_TIMESTAMP', seriesId: 'DELETE_FIELD' });
    expect((update.copyError as string).length).toBe(300);
    expect(mockDeleteDoc).not.toHaveBeenCalled();
  });

  it('removes a series that finishing had already set (review M-1)', async () => {
    docs[`projects/${DEST}`] = { name: 'Copy', ownerId: 'u1', copyStatus: 'ready', seriesId: 'S1' };
    await markProjectCopyFailed(DEST, new Error('read-back failed'));
    expect(updatesTo(`projects/${DEST}`)[0]).toMatchObject({ seriesId: 'DELETE_FIELD', copyStatus: 'failed' });
  });

  it('records a non-Error reason as text', async () => {
    await markProjectCopyFailed(DEST, 'network down');
    expect(updatesTo(`projects/${DEST}`)[0].copyError).toBe('network down');
  });
});

describe('unfinished, failed and archived projects are not valid projects', () => {
  const at = { seconds: 1, nanoseconds: 0 };

  it.each([
    [{}, false],
    [{ copyStatus: 'ready' }, false],
    [{ copyStatus: 'copying' }, true],
    [{ copyStatus: 'failed' }, true],
    [{ archivedAt: at }, true],
    [{ copyStatus: 'ready', archivedAt: at }, true],
  ] as const)('%o → %s', (project, hidden) => {
    expect(isUnfinishedOrArchivedProject(project as never)).toBe(hidden);
  });

  it('getProject returns them only when asked to include unfinished ones', async () => {
    docs['projects/C'] = { name: 'C', ownerId: 'u1', copyStatus: 'copying' };
    docs['projects/F'] = { name: 'F', ownerId: 'u1', copyStatus: 'failed', archivedAt: at };
    docs['projects/R'] = { name: 'R', ownerId: 'u1', copyStatus: 'ready' };
    expect(await getProject('C', OWNER)).toBeNull();
    expect(await getProject('F')).toBeNull();
    expect(await getProject('R', OWNER)).toMatchObject({ id: 'R' });
    expect(await getProject(SOURCE, OWNER)).toMatchObject({ id: SOURCE });
    expect(await getProject('C', OWNER, { includeUnfinished: true })).toMatchObject({ id: 'C' });
    expect(await getProject('F', undefined, { includeUnfinished: true })).toMatchObject({ id: 'F' });
    // Access is still checked when unfinished ones are included.
    expect(await getProject('C', { id: 'other', role: 'user' }, { includeUnfinished: true })).toBeNull();
  });

  it('listProjects and listProjectsBySeries leave them out', async () => {
    const row = (id: string, data: Doc) => ({ id, data: () => data });
    mockGetDocs.mockResolvedValue({
      docs: [
        row('A', { name: 'A', ownerId: 'u1' }),
        row('C', { name: 'C', ownerId: 'u1', copyStatus: 'copying' }),
        row('F', { name: 'F', ownerId: 'u1', copyStatus: 'failed', archivedAt: at }),
        row('R', { name: 'R', ownerId: 'u1', copyStatus: 'ready' }),
        row('X', { name: 'X', ownerId: 'u1', archivedAt: at }),
      ],
    });
    expect((await listProjects(OWNER)).map((p) => p.id)).toEqual(['A', 'R']);
    expect((await listProjects(ADMIN)).map((p) => p.id)).toEqual(['A', 'R']);
    expect((await listProjectsBySeries('S1', OWNER)).map((p) => p.id)).toEqual(['A', 'R']);
  });
});
