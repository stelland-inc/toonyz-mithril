import { describe, expect, it } from 'vitest';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3Direction, Rc3Run } from '../../services/firestore/types';
import {
  adviceLabel,
  adviceRefLabel,
  framingLabel,
  isShotRuleCode,
  onlyShotRuleErrors,
  readingShot,
  shotRuleLabel,
  shotsOfScene,
  storyRoleLabel,
  tensionPercent,
} from './directionReading';
import { isRc3DirectionEditable } from './direction';
import { sceneLabel, shotLabel } from './shotLabels';
import { spellId } from './entityLabels';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'en');
const beatTexts: Record<string, string> = { S02_B04: 'He blocks the door with his foot before it can close.' };
const beatText = (id: string) => beatTexts[id];
const nameOf = (id: string) => ({ C_NARIN: 'Narin' } as Record<string, string>)[id] ?? id;

const shot = (shot_id: string, scene_id: string) => ({
  shot_id,
  scene_id,
  primary_beat_ids: [],
  purpose: 'p',
  entry_state: 'a',
  exit_state: 'b',
  camera_movement: 'c',
  focus: 'f',
  composition: 'k',
  acting: [],
  audio_intent: 'x',
  asset_ids: [],
});

const direction = (extra: Partial<Rc3Direction> = {}) =>
  ({
    id: 'd1',
    status: 'ready',
    direction: { shots: [shot('S01_SH01', 'S01_HOME'), shot('S02_SH01', 'S02_DOOR'), shot('S02_SH02', 'S02_DOOR')] },
    directionDigest: 'dd',
    scriptDigest: 'sd',
    checkErrors: [],
    reading: {
      version: 1,
      shots: [
        { shot_id: 'S02_SH02', framing: { size: 'close_up', angle: 'low' }, camera_reason: 'r', reactions: [] },
      ],
    },
    ...extra,
  }) as unknown as Rc3Direction;

describe('direction reading labels', () => {
  it('names story roles and framings in plain words, and spells out what it does not know', () => {
    expect(storyRoleLabel(t, 'climax')).toBe(t('rc3_story_role_climax'));
    expect(storyRoleLabel(t, 'act_two')).toBe(spellId('act_two'));
    expect(framingLabel(t, { size: 'close_up', angle: 'low' })).toBe(
      `${t('rc3_framing_size_close_up')} · ${t('rc3_framing_angle_low')}`
    );
    expect(framingLabel(t, { size: 'giant', angle: 'pov' })).toBe(`${spellId('giant')} · ${t('rc3_framing_angle_pov')}`);
  });

  it('turns the two shot rules into sentences and leaves every other code alone', () => {
    expect(isShotRuleCode('SHOT_BUDGET')).toBe(true);
    expect(isShotRuleCode('SHOT_MULTI_FRAMING:S03_SH05')).toBe(true);
    expect(isShotRuleCode('SHOT_MULTI_FRAMING')).toBe(false);
    expect(isShotRuleCode('BEAT_COVERAGE_OR_ORDER')).toBe(false);
    expect(shotRuleLabel(t, 'SHOT_BUDGET')).toBe(t('rc3_check_shot_budget'));
    expect(shotRuleLabel(t, 'SHOT_MULTI_FRAMING:S03_SH05')).toBe(
      interpolate(t('rc3_check_shot_multi_framing'), { shot: shotLabel(t, 'S03_SH05') })
    );
    expect(shotRuleLabel(t, 'UNKNOWN_ASSET')).toBeNull();
  });

  it('names advice refs: shots, scenes, beats by their text, actors by their name', () => {
    expect(adviceRefLabel(t, 'S03_SH05', beatText, nameOf)).toBe(shotLabel(t, 'S03_SH05'));
    expect(adviceRefLabel(t, 'S02_DOOR', beatText, nameOf)).toBe(sceneLabel(t, 'S02_DOOR'));
    expect(adviceRefLabel(t, 'S02_DOOR/C_NARIN', beatText, nameOf)).toBe(`${sceneLabel(t, 'S02_DOOR')} · Narin`);
    expect(adviceRefLabel(t, 'S02_SH01/S02_B04', beatText, nameOf)).toBe(
      `${shotLabel(t, 'S02_SH01')} · “He blocks the door with his foot before …”`
    );
    expect(adviceRefLabel(t, null, beatText, nameOf)).toBe('');
  });

  it('writes every advice item as a sentence, with its numbers', () => {
    expect(adviceLabel(t, { code: 'TENSION_FLAT', ref: null }, beatText, nameOf)).toBe(t('rc3_advice_tension_flat'));
    expect(
      adviceLabel(t, { code: 'SCENE_SHOTS_OVER_TIME', ref: 'S02_DOOR', detail: { shots: 5, estimatedSec: 15 } }, beatText, nameOf)
    ).toBe(interpolate(t('rc3_advice_scene_over_time'), { ref: sceneLabel(t, 'S02_DOOR'), shots: '5', seconds: '15' }));
    expect(adviceLabel(t, { code: 'FRAMING_REPEATED', ref: 'S02_SH01', detail: { shots: 4 } }, beatText, nameOf)).toBe(
      interpolate(t('rc3_advice_framing_repeated'), { ref: shotLabel(t, 'S02_SH01'), count: '4' })
    );
    expect(adviceLabel(t, { code: 'SOMETHING_NEW', ref: null }, beatText, nameOf)).toBe(
      interpolate(t('rc3_advice_unknown'), { code: 'SOMETHING_NEW' })
    );
  });

  it('gives tension as a bar width and only for 1-5', () => {
    expect([1, 3, 5].map(tensionPercent)).toEqual([20, 60, 100]);
    expect([0, 6, '3', null, undefined].map(tensionPercent)).toEqual([0, 0, 0, 0, 0]);
  });
});

describe('direction reading lookups', () => {
  it('finds a shot note and the shots of a scene', () => {
    const d = direction();
    expect(readingShot(d, 'S02_SH02')?.framing).toEqual({ size: 'close_up', angle: 'low' });
    expect(readingShot(d, 'S01_SH01')).toBeNull();
    expect(readingShot(direction({ reading: null }), 'S02_SH02')).toBeNull();
    expect(shotsOfScene(d, 'S02_DOOR')).toEqual(['S02_SH01', 'S02_SH02']);
    expect(shotsOfScene(direction({ direction: null }), 'S02_DOOR')).toEqual([]);
  });
});

describe('editing a direction with only shot-rule errors', () => {
  const run = { id: 'r', views: { scriptDigest: 'sd' } } as unknown as Rc3Run;

  it('stays editable for the two shot rules and for none, and not for any other error', () => {
    expect(onlyShotRuleErrors([])).toBe(true);
    expect(onlyShotRuleErrors(['SHOT_BUDGET', 'SHOT_MULTI_FRAMING:S01_SH01'])).toBe(true);
    expect(onlyShotRuleErrors(['SHOT_BUDGET', 'UNKNOWN_ASSET'])).toBe(false);
    expect(isRc3DirectionEditable(direction({ checkErrors: ['SHOT_MULTI_FRAMING:S01_SH01'] }), run, [])).toBe(true);
    expect(isRc3DirectionEditable(direction({ checkErrors: ['BEAT_COVERAGE_OR_ORDER'] }), run, [])).toBe(false);
  });
});
