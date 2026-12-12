import { describe, expect, it } from 'vitest';
import { cropActionBackend, cropStatus, picturePinBackendBody, picturePinsBackendQuery, pinStatus, type PicturePin } from './picturePins';

const pin = (over: Partial<PicturePin> = {}): PicturePin => ({
  recordKey: 'chr_narin', stateKey: 'adult', version: 3, cardId: 'prop_narin', imageRef: 'https://cdn/n.png', ...over,
});

describe('CC-1 picture pins: the proxy passes only what a pin needs', () => {
  it('the list query is the project only', () => {
    expect(picturePinsBackendQuery(new URLSearchParams('projectId=p1&evil=1'))).toBe('project_id=p1');
    expect(picturePinsBackendQuery(new URLSearchParams(''))).toBeNull();
  });

  it('the pin body is the project, the record, the state, and what the owner saw (picture and version), nothing else', () => {
    const ok = { projectId: 'p1', recordKey: 'chr_narin', stateKey: 'adult', imageRef: 'https://cdn/n.png', version: 3 };
    expect(picturePinBackendBody({ ...ok, by: 'someone', sha256: 'x' })).toEqual({
      project_id: 'p1', record_key: 'chr_narin', state_key: 'adult', image_ref: 'https://cdn/n.png', version: 3,
    });
    for (const bad of [{}, { projectId: 'p1' }, { ...ok, recordKey: 'a/b' }, { ...ok, stateKey: '' }, { ...ok, projectId: '' },
      { ...ok, imageRef: '' }, { ...ok, imageRef: 'x'.repeat(2049) }, { ...ok, version: 0 }, { ...ok, version: 1.5 },
      { ...ok, version: '3' }, null]) {
      expect(picturePinBackendBody(bad)).toBeNull();
    }
  });

  it('a pin stands for the approved version it was made under and the picture the sheet shows', () => {
    expect(pinStatus([pin()], 'chr_narin', 'adult', 3, 'https://cdn/n.png')).toBe('pinned');
    expect(pinStatus([pin()], 'chr_narin', 'adult', 3, 'https://cdn/redrawn.png')).toBe('changed');
    expect(pinStatus([pin()], 'chr_narin', 'adult', 3)).toBe('changed');
    expect(pinStatus([pin()], 'chr_narin', 'adult', 4)).toBe('old');
    expect(pinStatus([pin()], 'chr_narin', 'adult', null)).toBe('old');
    expect(pinStatus([pin()], 'chr_narin', 'child', 3)).toBe('none');
    expect(pinStatus([], 'chr_narin', 'adult', 3)).toBe('none');
  });
});

describe('CC-2 approved crops: the page and the proxy', () => {
  const base = { recordKey: 'chr_1', stateKey: 'st_1', version: 2, cardId: 'card', imageRef: 'https://cdn/a.png' };
  const cut = (cutId: string) => ({ cutId, imageRef: 'https://cdn/a.png', refs: { face: 'f', body: 'b' } });
  const decision = (status: 'approved' | 'rejected', cutId: string) => ({ status, cutId, imageRef: 'https://cdn/a.png', refs: {} });

  it('says approved only for crops a draw would use', () => {
    expect(cropStatus(undefined)).toBe('none');
    expect(cropStatus({ ...base })).toBe('none');
    expect(cropStatus({ ...base, crops: { cut: null, decision: null, usable: false } })).toBe('none');
    expect(cropStatus({ ...base, crops: { cut: cut('c1'), decision: null, usable: false } })).toBe('waiting');
    expect(cropStatus({ ...base, crops: { cut: cut('c1'), decision: decision('approved', 'c1'), usable: true } })).toBe('approved');
    expect(cropStatus({ ...base, crops: { cut: cut('c1'), decision: decision('approved', 'c1'), usable: false } })).toBe('waiting');
    expect(cropStatus({ ...base, crops: { cut: cut('c1'), decision: decision('rejected', 'c1'), usable: false } })).toBe('rejected');
    // a cut made after an approval: the approved crops are still used while it waits (review L-1)
    expect(cropStatus({ ...base, crops: { cut: cut('c2'), decision: decision('approved', 'c1'), usable: true } })).toBe('approvedNewCut');
    expect(cropStatus({ ...base, crops: { cut: cut('c2'), decision: decision('rejected', 'c1'), usable: false } })).toBe('waiting');
    expect(cropStatus({ ...base, crops: { cut: null, decision: decision('approved', 'c1'), usable: true } })).toBe('approved');
  });

  it('a cut passes the project, the record, the state, the picture the owner saw and whether to cut again; nothing else', () => {
    expect(
      cropActionBackend({ action: 'cut', projectId: 'p1', recordKey: 'chr_1', stateKey: 'st_1', imageRef: 'https://cdn/a.png', force: true, by: 'x' })
    ).toEqual({ path: 'crops', body: { project_id: 'p1', record_key: 'chr_1', state_key: 'st_1', image_ref: 'https://cdn/a.png', force: true } });
    expect(cropActionBackend({ action: 'cut', projectId: 'p1', recordKey: 'chr_1', stateKey: 'st_1', imageRef: 'x', force: 'yes' })?.body.force).toBe(false);
  });

  it('a decision passes exactly the cut the owner saw and approved or rejected; nothing else', () => {
    expect(
      cropActionBackend({ action: 'decide', projectId: 'p1', recordKey: 'chr_1', stateKey: 'st_1', cutId: 'c-1_x', decision: 'approved', sha256: 'x' })
    ).toEqual({ path: 'crops/decision', body: { project_id: 'p1', record_key: 'chr_1', state_key: 'st_1', cut_id: 'c-1_x', decision: 'approved' } });
  });

  it.each([
    [{ action: 'cut', projectId: '', recordKey: 'chr_1', stateKey: 'st_1', imageRef: 'x' }],
    [{ action: 'cut', projectId: 'p1', recordKey: 'chr 1', stateKey: 'st_1', imageRef: 'x' }],
    [{ action: 'cut', projectId: 'p1', recordKey: 'chr_1', stateKey: '../x', imageRef: 'x' }],
    [{ action: 'cut', projectId: 'p1', recordKey: 'chr_1', stateKey: 'st_1', imageRef: '' }],
    [{ action: 'cut', projectId: 'p1', recordKey: 'chr_1', stateKey: 'st_1', imageRef: 'x'.repeat(2049) }],
    [{ action: 'decide', projectId: 'p1', recordKey: 'chr_1', stateKey: 'st_1', cutId: 'c/1', decision: 'approved' }],
    [{ action: 'decide', projectId: 'p1', recordKey: 'chr_1', stateKey: 'st_1', cutId: 'c1', decision: 'maybe' }],
    [{ action: 'decide', projectId: 'p1', recordKey: 'chr_1', stateKey: 'st_1', decision: 'approved' }],
    [{ action: 'pin', projectId: 'p1', recordKey: 'chr_1', stateKey: 'st_1' }],
    [null],
  ])('refuses a malformed action %#', (body) => {
    expect(cropActionBackend(body)).toBeNull();
  });
});

describe('CC-2 phase review M-2: the whole picture', () => {
  const base = { recordKey: 'chr_1', stateKey: 'st_1', version: 2, cardId: 'card', imageRef: 'https://cdn/a.png' };
  const whole = { status: 'whole' as const, cutId: null, imageRef: 'https://cdn/a.png', refs: {} };

  it('says the whole picture is used while it is the owner\'s choice, even with a newer cut waiting', () => {
    expect(cropStatus({ ...base, crops: { cut: null, decision: whole, usable: true } })).toBe('whole');
    expect(cropStatus({ ...base, crops: { cut: { cutId: 'c2', imageRef: 'x', refs: {} }, decision: whole, usable: true } })).toBe('whole');
    expect(cropStatus({ ...base, crops: { cut: null, decision: whole, usable: false } })).toBe('none');
  });

  it('a whole-picture choice passes the picture the owner saw and nothing else', () => {
    expect(cropActionBackend({ action: 'whole', projectId: 'p1', recordKey: 'chr_1', stateKey: 'st_1', imageRef: 'https://cdn/a.png', cutId: 'x' })).toEqual({
      path: 'crops/decision',
      body: { project_id: 'p1', record_key: 'chr_1', state_key: 'st_1', decision: 'whole', image_ref: 'https://cdn/a.png' },
    });
    expect(cropActionBackend({ action: 'whole', projectId: 'p1', recordKey: 'chr_1', stateKey: 'st_1' })).toBeNull();
  });
});
