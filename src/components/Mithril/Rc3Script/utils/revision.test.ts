import { describe, expect, it } from 'vitest';
import type { Timestamp } from 'firebase/firestore';
import {
  approvalLabels,
  docVersions,
  drawOfKey,
  frameApprovalLabels,
  frameImages,
  versionOfDigest,
} from './revision';

// The shape the component fixtures use: `toDate` only.
const ts = (ms: number | null): Timestamp | null =>
  ms === null ? null : ({ toDate: () => new Date(ms) } as unknown as Timestamp);
const rec = (base: string, next: string, at: number | null) => ({
  baseDigest: base,
  newDigest: next,
  at: ts(at),
});

describe('docVersions', () => {
  it('R1: no log is v1 with the current digest', () => {
    expect(docVersions('a', undefined)).toEqual([{ n: 1, digest: 'a', at: null }]);
    expect(docVersions('a', [])).toEqual([{ n: 1, digest: 'a', at: null }]);
  });

  it('no current digest is null', () => {
    expect(docVersions(null, [])).toBeNull();
  });

  it('R2: one save of two records is one version', () => {
    const v = docVersions('b', [rec('a', 'b', 10), rec('a', 'b', 10)]);
    expect(v?.map((x) => x.n)).toEqual([1, 2]);
  });

  it('R3: a keep-only save adds no version', () => {
    const v = docVersions('a', [rec('a', 'a', 10)]);
    expect(v?.map((x) => x.n)).toEqual([1]);
  });

  it('R4: edit, edit, reset to the start is v4 with v1 digest', () => {
    const v = docVersions('a', [rec('a', 'b', 1), rec('b', 'c', 2), rec('c', 'a', 3)]);
    expect(v?.map((x) => x.n)).toEqual([1, 2, 3, 4]);
    expect(v?.[3]?.digest).toBe('a');
  });

  it('R5: a broken chain or a different last digest is null', () => {
    expect(docVersions('c', [rec('a', 'b', 1), rec('x', 'c', 2)])).toBeNull();
    expect(docVersions('z', [rec('a', 'b', 1)])).toBeNull();
  });

  it('two saves with different times are two versions', () => {
    const v = docVersions('c', [rec('a', 'b', 1), rec('b', 'c', 2)]);
    expect(v?.map((x) => x.n)).toEqual([1, 2, 3]);
  });
});

describe('versionOfDigest', () => {
  const chain = docVersions('c', [rec('a', 'b', 100), rec('b', 'c', 200)]) ?? [];

  it('R6: approval at v2 time, then an edit: v2', () => {
    expect(versionOfDigest(chain, 'b', ts(150), false)?.n).toBe(2);
  });

  it('a counting approval is the current version', () => {
    expect(versionOfDigest(chain, 'c', ts(250), true)?.n).toBe(3);
  });

  it('approval at v1 then edit, reset to v1 text, edit: v1 not v3', () => {
    const v = docVersions('d', [rec('a', 'b', 100), rec('b', 'a', 200), rec('a', 'd', 300)]) ?? [];
    expect(v.map((x) => x.digest)).toEqual(['a', 'b', 'a', 'd']);
    expect(versionOfDigest(v, 'a', ts(50), false)?.n).toBe(1);
  });

  it('at equal to approvedAt is included', () => {
    expect(versionOfDigest(chain, 'b', ts(100), false)?.n).toBe(2);
  });

  it('null for a digest not in the chain, a null at, or no approvedAt', () => {
    expect(versionOfDigest(chain, 'zzz', ts(500), false)).toBeNull();
    expect(versionOfDigest(chain, 'b', null, false)).toBeNull();
    const nullAt = docVersions('b', [rec('a', 'b', null)]) ?? [];
    expect(versionOfDigest(nullAt, 'b', ts(500), false)).toBeNull();
  });

  it('a time without toDate is no time, not a crash', () => {
    const noToDate = { seconds: 150 } as unknown as Timestamp;
    expect(versionOfDigest(chain, 'b', noToDate, false)).toBeNull();
    expect(docVersions('b', [{ baseDigest: 'a', newDigest: 'b', at: noToDate }])?.[1]?.at).toBeNull();
  });
});

describe('frameImages', () => {
  const entry = (key: string, at: string | null, url: string | null = 'u') => ({
    imageKey: key,
    imageUrl: url,
    drawnAt: at,
  });

  it('R7: numbers by drawnAt, unchanged by a restore', () => {
    const before = frameImages({
      imageKey: 'c',
      drawnAt: '2026-01-03',
      history: [entry('a', '2026-01-01'), entry('b', '2026-01-02')],
    });
    // After restoring "a": it is current, "c" sits in history; drawnAt stays with the image.
    const after = frameImages({
      imageKey: 'a',
      drawnAt: '2026-01-01',
      history: [entry('c', '2026-01-03'), entry('b', '2026-01-02')],
    });
    expect(before).toEqual(after);
    expect(drawOfKey(before, 'a')).toBe(1);
    expect(drawOfKey(before, 'c')).toBe(3);
  });

  it('a history entry without a URL keeps its number', () => {
    const imgs = frameImages({
      imageKey: 'b',
      drawnAt: '2026-01-02',
      history: [entry('a', '2026-01-01', null)],
    });
    expect(drawOfKey(imgs, 'a')).toBe(1);
    expect(drawOfKey(imgs, 'b')).toBe(2);
  });

  it('equal draw times are ordered by key, so a restore does not swap them', () => {
    const before = frameImages({ imageKey: 'y', drawnAt: '2026-01-01', history: [entry('x', '2026-01-01')] });
    const after = frameImages({ imageKey: 'x', drawnAt: '2026-01-01', history: [entry('y', '2026-01-01')] });
    expect(before).toEqual(after);
    expect(drawOfKey(before, 'x')).toBe(1);
  });

  it('an empty history is Image 1 only', () => {
    expect(drawOfKey(frameImages({ imageKey: 'a', drawnAt: '2026-01-01', history: [] }), 'a')).toBe(1);
  });

  it('a null drawnAt or a repeated key is null', () => {
    expect(frameImages({ imageKey: 'a', drawnAt: '2026-01-01', history: [entry('b', null)] })).toBeNull();
    expect(
      frameImages({ imageKey: 'a', drawnAt: '2026-01-02', history: [entry('a', '2026-01-01')] })
    ).toBeNull();
  });

  it('drawOfKey is null without images or a key', () => {
    expect(drawOfKey(null, 'a')).toBeNull();
    expect(drawOfKey([{ n: 1, imageKey: 'a' }], null)).toBeNull();
    expect(drawOfKey([{ n: 1, imageKey: 'a' }], 'x')).toBeNull();
  });
});

describe('view helpers', () => {
  it('approvalLabels gives approved and current', () => {
    const v = docVersions('c', [rec('a', 'b', 100), rec('b', 'c', 200)]);
    expect(approvalLabels(v, 'a', ts(50), false)).toEqual({ approved: 1, current: 3 });
    expect(approvalLabels(v, 'c', ts(250), true)).toEqual({ approved: 3, current: 3 });
    expect(approvalLabels(null, 'a', ts(50), false)).toEqual({ approved: null, current: null });
  });

  it('frameApprovalLabels tells a redraw from older text', () => {
    const history = [{ imageKey: 'a', imageUrl: 'u', drawnAt: '2026-01-01' }];
    const approval = { imageKey: 'a' } as Rc3ApprovalLike;
    expect(
      frameApprovalLabels({ imageKey: 'b', drawnAt: '2026-01-02', history, approval }, false)
    ).toEqual({ approved: 1, current: 2, sameImage: false });
    expect(
      frameApprovalLabels({ imageKey: 'a', drawnAt: '2026-01-01', history: [], approval }, false)
    ).toEqual({ approved: 1, current: 1, sameImage: true });
  });
});

type Rc3ApprovalLike = NonNullable<Parameters<typeof frameApprovalLabels>[0]['approval']>;
