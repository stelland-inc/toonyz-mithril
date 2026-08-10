import { describe, expect, it } from 'vitest';
import { remapValidationAfterDelete, remapOpenSceneAfterDelete } from '../sceneDelete';
import type { DirectionValidationMessage } from '../../../services/firestore/types';

function msg(sceneIndex: number, message = 'm'): DirectionValidationMessage {
  return { sceneIndex, severity: 'WARNING', message } as DirectionValidationMessage;
}

describe('remapValidationAfterDelete', () => {
  it('drops the deleted scene messages and shifts the ones above down', () => {
    const result = remapValidationAfterDelete(
      [msg(0, 'a'), msg(1, 'deleted'), msg(1, 'also deleted'), msg(2, 'b'), msg(3, 'c')],
      1
    );

    expect(result?.map((m) => [m.sceneIndex, m.message])).toEqual([
      [0, 'a'],
      [1, 'b'],
      [2, 'c'],
    ]);
  });

  it('leaves messages below the deleted index untouched', () => {
    const result = remapValidationAfterDelete([msg(0), msg(1)], 2);
    expect(result?.map((m) => m.sceneIndex)).toEqual([0, 1]);
  });

  it('passes undefined through so the field stays absent on the write', () => {
    expect(remapValidationAfterDelete(undefined, 0)).toBeUndefined();
  });
});

describe('remapOpenSceneAfterDelete', () => {
  it('closes the panel when the open scene is the deleted one', () => {
    expect(remapOpenSceneAfterDelete(2, 2)).toBeNull();
  });

  it('shifts the open scene down when it sat above the deleted one', () => {
    expect(remapOpenSceneAfterDelete(3, 1)).toBe(2);
  });

  it('leaves the open scene alone when it sat below the deleted one', () => {
    expect(remapOpenSceneAfterDelete(1, 3)).toBe(1);
  });

  it('stays closed when nothing was open', () => {
    expect(remapOpenSceneAfterDelete(null, 0)).toBeNull();
  });
});
