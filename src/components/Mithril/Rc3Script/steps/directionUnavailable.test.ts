import { describe, expect, it } from 'vitest';

import { interpolate, translate } from '@/lib/i18n';
import type { Rc3Direction, Rc3Run } from '../../services/firestore/types';
import { directionUnavailableNotice } from './directionUnavailable';

// S3-007 R-M3: the lines a direction picker shows for approved directions it leaves out.
const t = (key: Parameters<typeof translate>[0]) => translate(key, 'en');
const run = {
  id: 'r1',
  storyPack: {
    entities: [
      { entity_id: 'C_MINA_CHILD', display_name: 'Mina' },
      { entity_id: 'C_MINA_PRESENT', display_name: 'Mina' },
    ],
    locations: [{ location_id: 'L_CAFE', display_name: 'Corner cafe' }],
  },
} as unknown as Rc3Run;
const d = (id: string) => ({ id }) as Rc3Direction;
const base = { run, direction: d('d2'), directionSeq: { d2: 2, d3: 3, d4: 4 }, droppedDirectionId: null };
const options = [{ id: 'd2', label: '#2' }];

describe('directionUnavailableNotice', () => {
  it('says nothing when nothing is left out (and while the sheet docs load, the hook leaves nothing out)', () => {
    expect(directionUnavailableNotice({ ...base, unavailableDirections: [] }, options, t)).toBeUndefined();
    expect(directionUnavailableNotice({ ...base }, options, t)).toBeUndefined();
  });

  it('says nothing while a current direction is in use as picked, though older approved ones are left out', () => {
    // Stage 44: #3 approved and in use; #1 (script changed) and #2 (sheets changed) still approved but left out.
    const left = [
      { direction: d('d3'), scriptChanged: false, changedSheets: ['BG:L_CAFE'] },
      { direction: d('d4'), scriptChanged: true, changedSheets: [] },
    ];
    expect(directionUnavailableNotice({ ...base, unavailableDirections: left }, options, t)).toBeUndefined();
    expect(directionUnavailableNotice({ ...base, droppedDirectionId: undefined, unavailableDirections: left }, options, t)).toBeUndefined();
  });

  it('names the sheets by the story, child and adult apart, and ends with the paid way back', () => {
    const notice = directionUnavailableNotice(
      { ...base, direction: null, unavailableDirections: [{ direction: d('d3'), scriptChanged: false, changedSheets: ['CHAR:C_MINA_CHILD', 'BG:L_CAFE'] }] },
      [],
      t
    );
    expect(notice?.lines).toEqual([
      t('rc3_direction_unavailable_none'),
      interpolate(t('rc3_direction_unavailable_sheets'), { label: '#3', sheets: `Mina (${t('rc3_label_variant_child')}), Corner cafe` }),
      t('rc3_direction_unavailable_remedy'),
    ]);
    expect(notice?.actionKey).toBe('rc3_step_go_direction');
    expect(t('rc3_direction_unavailable_remedy')).toMatch(/paid/);
  });

  it('gives the script reason first, as the Direction step marks it, when both hold', () => {
    const notice = directionUnavailableNotice(
      { ...base, direction: null, unavailableDirections: [{ direction: d('d4'), scriptChanged: true, changedSheets: ['CHAR:C_MINA_CHILD'] }] },
      [],
      t
    );
    expect(notice?.lines).toEqual([
      t('rc3_direction_unavailable_none'),
      interpolate(t('rc3_direction_unavailable_script'), { label: '#4' }),
      t('rc3_direction_unavailable_remedy'),
    ]);
  });

  it('says which direction is shown instead of a left-out pick, by the picker label', () => {
    const notice = directionUnavailableNotice(
      {
        ...base,
        droppedDirectionId: 'd3',
        unavailableDirections: [{ direction: d('d3'), scriptChanged: true, changedSheets: [] }],
      },
      [{ id: 'd2', label: 'second' }],
      t
    );
    expect(notice?.lines).toContain(interpolate(t('rc3_direction_unavailable_shown'), { from: '#3', to: 'second' }));
  });

  it('with nothing left to pick, says so first, and names no direction shown instead', () => {
    const notice = directionUnavailableNotice(
      {
        ...base,
        direction: null,
        droppedDirectionId: 'd3',
        unavailableDirections: [{ direction: d('d3'), scriptChanged: true, changedSheets: [] }],
      },
      [],
      t
    );
    expect(notice?.lines).toEqual([
      t('rc3_direction_unavailable_none'),
      interpolate(t('rc3_direction_unavailable_script'), { label: '#3' }),
      t('rc3_direction_unavailable_remedy'),
    ]);
  });
});
