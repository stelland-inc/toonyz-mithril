import { describe, expect, it } from 'vitest';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3Direction, Rc3Run } from '../../services/firestore/types';
import {
  adviceLabel,
  adviceRefLabel,
  approvalRefusalText,
  framingLabel,
  isShotRuleCode,
  isV4Direction,
  onlyShotRuleErrors,
  readingShot,
  shotAdvice,
  shotIdTest,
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

describe('Step 4 fixes after Option A', () => {
  const run = { id: 'r', views: { scriptDigest: 'sd' } } as unknown as Rc3Run;
  const v4 = { stateValidationSummary: { reviewScenes: [] } } as unknown as Partial<Rc3Direction>;

  it('F3: the text-policy code is a shot rule with a plain sentence', () => {
    expect(isShotRuleCode('SHOT_TEXT_POLICY:S01_SH01')).toBe(true);
    expect(onlyShotRuleErrors(['SHOT_TEXT_POLICY:S01_SH01', 'SHOT_BUDGET'])).toBe(true);
    expect(shotRuleLabel(t, 'SHOT_TEXT_POLICY:S01_SH01')).toBe(
      interpolate(t('rc3_check_shot_text_policy'), { shot: shotLabel(t, 'S01_SH01') })
    );
    expect(shotRuleLabel(t, 'SHOT_TEXT_POLICY:S01_SH01')).not.toContain('SHOT_TEXT_POLICY');
  });

  it('B1/B3: the shot-rule sentence offers the way out the direction has', () => {
    const shot = shotLabel(t, 'S04_SH03');
    for (const [rule, base] of [
      ['SHOT_MULTI_FRAMING', 'rc3_check_shot_multi_framing'],
      ['SHOT_TEXT_POLICY', 'rc3_check_shot_text_policy'],
    ] as const) {
      const code = `${rule}:S04_SH03`;
      expect(shotRuleLabel(t, code, 'editable')).toBe(interpolate(t(base), { shot }));
      expect(shotRuleLabel(t, code, 'locked')).toBe(interpolate(t(`${base}_locked`), { shot }));
      expect(shotRuleLabel(t, code, 'edit')).toBe(interpolate(t(`${base}_edit`), { shot }));
    }
    expect(shotRuleLabel(t, 'SHOT_BUDGET', 'locked')).toBe(t('rc3_check_shot_budget'));
    expect(shotRuleLabel(t, 'UNKNOWN_ASSET', 'edit')).toBeNull();
    expect(shotRuleLabel(t, 'SHOT_OTHER:S01_SH01')).toBeNull();
  });

  it('B2: an approval refusal is a sentence with the count, never the codes', () => {
    const text = approvalRefusalText(t, 'override_reason_required', 8);
    expect(text).toBe(interpolate(t('rc3_direction_approve_needs_reason'), { count: '8' }));
    expect(text).not.toMatch(/SHOT_|check error/);
    expect(approvalRefusalText(t, 'check_errors', 2)).toBe(interpolate(t('rc3_direction_approve_blocked'), { count: '2' }));
    expect(approvalRefusalText(t, 'direction_not_ready', 0)).toBe(t('rc3_direction_approve_not_ready'));
    expect(approvalRefusalText(t, 'direction_changed', 0)).toBe(t('rc3_direction_approve_direction_changed'));
    expect(approvalRefusalText(t, 'script_changed', 0)).toBe(t('rc3_direction_approve_script_changed'));
    expect(approvalRefusalText(t, 'something_new', 0)).toBe(t('rc3_direction_approve_failed'));
    expect(approvalRefusalText(t, undefined, 0)).toBe(t('rc3_direction_approve_failed'));
  });

  it('B3: a v4 direction is never editable, whatever its errors', () => {
    expect(isV4Direction(direction(v4))).toBe(true);
    expect(isV4Direction(direction())).toBe(false);
    expect(isV4Direction(direction({ stateValidationSummary: null } as unknown as Partial<Rc3Direction>))).toBe(false);
    expect(isRc3DirectionEditable(direction(), run, [])).toBe(true);
    expect(isRc3DirectionEditable(direction(v4), run, [])).toBe(false);
    expect(isRc3DirectionEditable(direction({ ...v4, checkErrors: ['SHOT_MULTI_FRAMING:S01_SH01'] }), run, [])).toBe(false);
  });

  it('F1/F4: the new advice reads as plain sentences with shots, fields and counts', () => {
    const cut = adviceLabel(t, { code: 'TEXT_CUT_OFF', ref: 'S04_SH12', detail: ['audio_intent', 'acting'] }, beatText, nameOf);
    expect(cut).toBe(
      interpolate(t('rc3_advice_text_cut_off'), {
        ref: shotLabel(t, 'S04_SH12'),
        fields: `${t('rc3_direction_shot_audio')}, ${t('rc3_direction_shot_acting')}`,
      })
    );
    const split = adviceLabel(t, { code: 'KEY_MOMENT_NOT_SPLIT', ref: 'S03_SH03/S02_B04', detail: { planned: 2 } }, beatText, nameOf);
    expect(split).toContain('2');
    expect(split).toContain(shotLabel(t, 'S03_SH03'));
    expect(split).not.toContain('KEY_MOMENT');
    for (const code of ['READING_TREATMENT_SEQUENCE', 'KEY_MOMENT_PLAN_MULTI_FRAMING']) {
      const text = adviceLabel(t, { code, ref: 'S02_DOOR/S02_B04' }, beatText, nameOf);
      expect(text).not.toContain(code);
      expect(text).toContain('He blocks the door');
    }
  });

  it("names a shot by the direction's own ids, whatever their form, never as a scene", () => {
    const d = direction({ direction: { shots: [shot('s03_03', 'S03_ENCOUNTER')] } } as unknown as Partial<Rc3Direction>);
    const label = adviceLabel(t, { code: 'TEXT_CUT_OFF', ref: 's03_03', detail: ['focus'] }, beatText, nameOf, shotIdTest(d));
    expect(label.startsWith('s03_03:')).toBe(true);
    expect(adviceRefLabel(t, 's03_03', beatText, nameOf)).toBe(sceneLabel(t, 's03_03')); // without the test: as before
  });

  it('lists the advice that belongs to one shot', () => {
    const d = direction({
      directionAdvice: [
        { code: 'TEXT_CUT_OFF', ref: 'S02_SH02', detail: ['focus'] },
        { code: 'TENSION_FLAT', ref: null },
        { code: 'KEY_MOMENT_NOT_SPLIT', ref: 'S02_SH02/S02_B04', detail: { planned: 2 } },
      ],
    } as Partial<Rc3Direction>);
    expect(shotAdvice(d, 'S02_SH02').map((a) => a.code)).toEqual(['TEXT_CUT_OFF']);
    expect(shotAdvice(direction(), 'S02_SH02')).toEqual([]);
  });
});
