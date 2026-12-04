import { describe, expect, it } from 'vitest';
import type { Rc3Direction, Rc3Shot } from '../../services/firestore/types';
import { compareDraft, draftShots, editorCall } from './draftDiff';

const shot = (id: string, beats: string[], extra: Partial<Rc3Shot> = {}) =>
  ({ shot_id: id, scene_id: 'S', primary_beat_ids: beats, purpose: 'p', entry_state: 'a', exit_state: 'b', camera_movement: 'c', focus: 'f', composition: 'x', acting: [], audio_intent: 'z', asset_ids: [], ...extra }) as Rc3Shot;

describe('draftDiff', () => {
  it('compares by the beats a shot shows, so a split, a join and a renumbering read as such', () => {
    const draft = [shot('SH1', ['B1']), shot('SH2', ['B2', 'B3']), shot('SH3', ['B4']), shot('SH4', ['B5'])];
    const edited = [shot('A', ['B1']), shot('B', ['B2']), shot('C', ['B3']), shot('D', ['B4', 'B5'], { composition: 'new' })];
    const result = compareDraft(draft, edited);
    expect(result.shots.A).toEqual({ kind: 'same' });
    expect(result.shots.B).toMatchObject({ kind: 'changed', draftShotId: 'SH2', fields: [{ field: 'beats', before: 'B2|B3', after: 'B2' }] });
    expect(result.shots.C).toEqual({ kind: 'added', from: ['SH2'] });
    expect(result.shots.D).toMatchObject({ kind: 'changed', draftShotId: 'SH3' });
    expect(result.counts).toEqual({ same: 1, changed: 2, added: 1, removed: 0 });
  });

  it('lists each changed field and acting note, and shots nothing continues', () => {
    const draft = [shot('SH1', ['B1'], { acting: [{ actor_ref: 'P', beat_id: 'B1', instruction: 'old' }] }), shot('SH9', ['B9'], { purpose: 'GONE' })];
    const edited = [shot('SH1', ['B1'], { focus: 'new', acting: [{ actor_ref: 'P', beat_id: 'B1', instruction: 'new' }] })];
    const result = compareDraft(draft, edited);
    expect(result.shots.SH1).toMatchObject({ fields: [{ field: 'focus', before: 'f', after: 'new' }, { field: 'acting', actor: 'P', before: 'old', after: 'new' }] });
    expect(result.removed).toEqual([{ shotId: 'SH9', purpose: 'GONE' }]);
  });

  it('reads the first version only out of a record of the editor call', () => {
    expect(draftShots({ request: { user: { draft_direction: { shots: [shot('SH1', ['B1'])] } } } })).toHaveLength(1);
    for (const value of [null, {}, { request: { user: { draft_direction: { shots: [] } } } }, { request: { user: { draft_direction: { shots: [{ nonsense: 1 }] } } } }]) expect(draftShots(value)).toBeNull();
  });

  it('finds the editor call only when its edit was kept', () => {
    const calls = [{ stage: 'rc3_direction', s3Key: 'a', status: 'ok' }, { stage: 'rc3_direction_editor', s3Key: 'b', status: 'ok' }];
    const make = (outcome: string | null) => ({ calls, editorPass: outcome ? { outcome } : null }) as unknown as Rc3Direction;
    expect(editorCall(make('edited'))?.s3Key).toBe('b');
    expect(editorCall(make('kept_draft'))).toBeNull();
    expect(editorCall(make(null))).toBeNull();
  });
});
