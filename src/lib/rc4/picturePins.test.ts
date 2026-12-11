import { describe, expect, it } from 'vitest';
import { picturePinBackendBody, picturePinsBackendQuery, pinStatus, type PicturePin } from './picturePins';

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
