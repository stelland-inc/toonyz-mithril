import { describe, expect, it, vi, beforeEach } from 'vitest';

const mockAddDoc = vi.fn();
const mockGetDoc = vi.fn();
const mockGetDocs = vi.fn();
const mockUpdateDoc = vi.fn();

vi.mock('firebase/firestore', () => ({
  collection: vi.fn(() => ({})),
  doc: vi.fn((_db: unknown, ...path: string[]) => ({ path: path.join('/') })),
  addDoc: (...args: unknown[]) => mockAddDoc(...args),
  getDoc: (...args: unknown[]) => mockGetDoc(...args),
  getDocs: (...args: unknown[]) => mockGetDocs(...args),
  setDoc: vi.fn(),
  updateDoc: (...args: unknown[]) => mockUpdateDoc(...args),
  deleteDoc: vi.fn(),
  query: vi.fn(() => ({})),
  orderBy: vi.fn(() => ({})),
  where: vi.fn(() => ({})),
  arrayUnion: vi.fn(),
  runTransaction: vi.fn(),
  writeBatch: vi.fn(),
  Timestamp: { now: () => ({ seconds: 0, nanoseconds: 0 }) },
}));

vi.mock('@/lib/firestore', () => ({ db: {} }));
vi.mock('../../s3/types', () => ({ getProjectPrefix: vi.fn() }));

import { createProject, listProjectsBySeries, setProjectSeries } from '../projects';

type Docs = Record<string, Record<string, unknown> | undefined>;

/** Route getDoc by path: `projects/<id>` and `series/<id>`. */
function mockDocs(docs: Docs) {
  mockGetDoc.mockImplementation(async (ref: { path: string }) => {
    const data = docs[ref.path];
    return {
      exists: () => data !== undefined,
      id: ref.path.split('/').pop(),
      data: () => data,
    };
  });
}

const owner = { id: 'user-1', role: 'user' as const };
const admin = { id: 'admin-1', role: 'admin' as const };

const project = { name: 'P', projectType: 'text-to-video' as const, ownerId: 'user-1' };
const series = { name: 'S', projectType: 'text-to-video', ownerId: 'user-1' };

beforeEach(() => {
  vi.clearAllMocks();
  mockAddDoc.mockResolvedValue({ id: 'new-project-id' });
});

describe('setProjectSeries (#986)', () => {
  it('writes series, predecessor and continuity, and never episodeNumber', async () => {
    mockDocs({ 'projects/p1': project, 'series/s1': series, 'projects/p0': { ...project, seriesId: 's1' } });

    await setProjectSeries('p1', { seriesId: 's1', predecessorId: 'p0', continuity: 'continues' }, owner);

    const [, update] = mockUpdateDoc.mock.calls[0];
    expect(update).toMatchObject({ seriesId: 's1', predecessorId: 'p0', continuity: 'continues' });
    expect(update).not.toHaveProperty('episodeNumber');
  });

  it('keeps predecessor and continuity when the series is unchanged and they are absent', async () => {
    mockDocs({
      'projects/p1': { ...project, seriesId: 's1', predecessorId: 'p0', continuity: 'recap' },
      'series/s1': series,
    });

    await setProjectSeries('p1', { seriesId: 's1' }, owner);

    const [, update] = mockUpdateDoc.mock.calls[0];
    expect(update).toMatchObject({ seriesId: 's1', predecessorId: 'p0', continuity: 'recap' });
  });

  it('clears predecessor and continuity when the series changes', async () => {
    mockDocs({
      'projects/p1': { ...project, seriesId: 's1', predecessorId: 'p0', continuity: 'recap' },
      'series/s2': series,
    });

    await setProjectSeries('p1', { seriesId: 's2' }, owner);

    const [, update] = mockUpdateDoc.mock.calls[0];
    expect(update).toMatchObject({ seriesId: 's2', predecessorId: null, continuity: null });
  });

  it('lets the same call set a predecessor while changing the series', async () => {
    mockDocs({
      'projects/p1': { ...project, seriesId: 's1' },
      'series/s2': series,
      'projects/p0': { ...project, seriesId: 's2' },
    });

    await setProjectSeries('p1', { seriesId: 's2', predecessorId: 'p0' }, owner);

    expect(mockUpdateDoc.mock.calls[0][1]).toMatchObject({ seriesId: 's2', predecessorId: 'p0' });
  });

  it('refuses continuity without a predecessor', async () => {
    mockDocs({ 'projects/p1': project, 'series/s1': series });

    await expect(
      setProjectSeries('p1', { seriesId: 's1', continuity: 'continues' }, owner)
    ).rejects.toThrow('Continuity needs a predecessor');
    expect(mockUpdateDoc).not.toHaveBeenCalled();
  });

  it('denies a user who cannot open the project', async () => {
    mockDocs({ 'projects/p1': { ...project, ownerId: 'someone-else' }, 'series/s1': series });

    await expect(setProjectSeries('p1', { seriesId: 's1' }, owner)).rejects.toThrow(
      'Project not found or access denied'
    );
    expect(mockUpdateDoc).not.toHaveBeenCalled();
  });

  it('rejects a series that does not exist', async () => {
    mockDocs({ 'projects/p1': project });

    await expect(setProjectSeries('p1', { seriesId: 'missing' }, owner)).rejects.toThrow(
      'Series not found'
    );
    expect(mockUpdateDoc).not.toHaveBeenCalled();
  });

  it('rejects a series of another project type', async () => {
    mockDocs({
      'projects/p1': project,
      'series/s1': { ...series, projectType: 'text-to-video-nsfw' },
    });

    await expect(setProjectSeries('p1', { seriesId: 's1' }, owner)).rejects.toThrow(
      'Series project type does not match the project'
    );
  });

  it('rejects a legacy series with no projectType', async () => {
    mockDocs({ 'projects/p1': project, 'series/s1': { name: 'Legacy' } });

    await expect(setProjectSeries('p1', { seriesId: 's1' }, owner)).rejects.toThrow(
      'Series project type does not match the project'
    );
  });

  it('rejects a foreign-owner series for a non-admin', async () => {
    mockDocs({ 'projects/p1': project, 'series/s1': { ...series, ownerId: 'user-2' } });

    await expect(setProjectSeries('p1', { seriesId: 's1' }, owner)).rejects.toThrow(
      'Access denied to series'
    );
  });

  it('lets an admin use a foreign-owner series', async () => {
    mockDocs({ 'projects/p1': project, 'series/s1': { ...series, ownerId: 'user-2' } });

    await setProjectSeries('p1', { seriesId: 's1' }, admin);

    expect(mockUpdateDoc).toHaveBeenCalledTimes(1);
  });

  it('rejects a predecessor outside the series', async () => {
    mockDocs({
      'projects/p1': project,
      'series/s1': series,
      'projects/p0': { ...project, seriesId: 'other-series' },
    });

    await expect(
      setProjectSeries('p1', { seriesId: 's1', predecessorId: 'p0' }, owner)
    ).rejects.toThrow('Predecessor is not in the series');
  });

  it('rejects a predecessor the user cannot open', async () => {
    mockDocs({
      'projects/p1': project,
      'series/s1': series,
      'projects/p0': { ...project, ownerId: 'user-2', seriesId: 's1' },
    });

    await expect(
      setProjectSeries('p1', { seriesId: 's1', predecessorId: 'p0' }, owner)
    ).rejects.toThrow('Predecessor is not in the series');
  });

  it('clears the series, predecessor and continuity with a null series', async () => {
    mockDocs({
      'projects/p1': { ...project, seriesId: 's1', episodeNumber: 3, predecessorId: 'p0', continuity: 'recap' },
    });

    await setProjectSeries('p1', { seriesId: null }, owner);

    const [, update] = mockUpdateDoc.mock.calls[0];
    expect(update).toMatchObject({ seriesId: null, predecessorId: null, continuity: null });
    expect(update).not.toHaveProperty('episodeNumber');
  });
});

describe('createProject series validation (#986)', () => {
  it('creates with a valid own series', async () => {
    mockDocs({ 'series/s1': series });

    await createProject({ ...project, seriesId: 's1' });

    const [, data] = mockAddDoc.mock.calls[0];
    expect(data.seriesId).toBe('s1');
  });

  it('creates a standalone project with no series lookup', async () => {
    await createProject(project as Parameters<typeof createProject>[0]);

    expect(mockGetDoc).not.toHaveBeenCalled();
    const [, data] = mockAddDoc.mock.calls[0];
    expect(data).not.toHaveProperty('seriesId');
  });

  it('refuses a series of another type and writes nothing', async () => {
    mockDocs({ 'series/s1': { ...series, projectType: 'text-to-video-nsfw' } });

    await expect(createProject({ ...project, seriesId: 's1' })).rejects.toThrow(
      'Series project type does not match the project'
    );
    expect(mockAddDoc).not.toHaveBeenCalled();
  });

  it('refuses a foreign-owner series unless the caller is an admin', async () => {
    mockDocs({ 'series/s1': { ...series, ownerId: 'user-2' } });

    await expect(createProject({ ...project, seriesId: 's1' })).rejects.toThrow(
      'Access denied to series'
    );
    await expect(createProject({ ...project, seriesId: 's1' }, admin)).resolves.toBe('new-project-id');
  });
});

describe('listProjectsBySeries (#986)', () => {
  beforeEach(() => {
    mockGetDocs.mockResolvedValue({
      docs: [
        { id: 'a', data: () => ({ ...project, seriesId: 's1' }) },
        { id: 'b', data: () => ({ ...project, ownerId: 'user-2', seriesId: 's1' }) },
        { id: 'self', data: () => ({ ...project, seriesId: 's1' }) },
      ],
    });
  });

  it('hides projects the user cannot open and the excluded one', async () => {
    const list = await listProjectsBySeries('s1', owner, 'self');
    expect(list.map((p) => p.id)).toEqual(['a']);
  });

  it('shows every owner to an admin', async () => {
    const list = await listProjectsBySeries('s1', admin, 'self');
    expect(list.map((p) => p.id)).toEqual(['a', 'b']);
  });
});
