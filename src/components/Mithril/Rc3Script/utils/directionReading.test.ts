import { describe, expect, it } from 'vitest';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3Direction, Rc3Run } from '../../services/firestore/types';
import {
  adviceLabel,
  adviceRefLabel,
  approvalRefusalText,
  editorProblemLabel,
  isShotRuleCode,
  isV4Direction,
  onlyShotRuleErrors,
  readingShot,
  shotAdvice,
  shotIdTest,
  shotRuleLabel,
  shotsOfScene,
  takePathLabel,
  tensionPercent,
  withoutIds,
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
      version: 3,
      shots: [{ shot_id: 'S02_SH02', take: { path: 'push_in', reason: 'r', faces_seen: ['C_NARIN'] } }],
    },
    ...extra,
  }) as unknown as Rc3Direction;

describe('direction reading labels', () => {
  it('names the camera path and the editor problem in plain words, and spells out what it does not know', () => {
    expect(takePathLabel(t, 'push_in')).toBe(t('rc3_take_path_push_in'));
    expect(takePathLabel(t, 'sky_hook')).toBe(spellId('sky_hook'));
    expect(editorProblemLabel(t, 'unseen_acting')).toBe(t('rc3_editor_problem_unseen_acting'));
    expect(editorProblemLabel(t, 'new_one')).toBe(spellId('new_one'));
  });

  it("takes the ids out of the editor's sentence and leaves the words", () => {
    expect(withoutIds('손가락 접촉(S02_B03)과 핵심 대사 및 소멸(S02_B04, S02_B05)을 나눈다.')).toBe('손가락 접촉과 핵심 대사 및 소멸을 나눈다.');
    expect(withoutIds('문틈 샷 (S04_SH02)을 낮춘다.')).toBe('문틈 샷을 낮춘다.');
    expect(withoutIds('(짧은 정적) 뒤에 고개를 든다.')).toBe('(짧은 정적) 뒤에 고개를 든다.');
  });

  it('turns the two shot rules into sentences and leaves every other code alone', () => {
    expect(isShotRuleCode('SHOT_BUDGET')).toBe(true);
    expect(isShotRuleCode('SHOT_TEXT_POLICY:S03_SH05')).toBe(true);
    expect(isShotRuleCode('SHOT_TEXT_POLICY')).toBe(false);
    expect(isShotRuleCode('SHOT_MULTI_FRAMING:S03_SH05')).toBe(false); // no longer a check (STEP4_FINAL_QUALITY_REPORT)
    expect(isShotRuleCode('BEAT_COVERAGE_OR_ORDER')).toBe(false);
    expect(shotRuleLabel(t, 'SHOT_BUDGET')).toBe(t('rc3_check_shot_budget'));
    expect(shotRuleLabel(t, 'SHOT_TEXT_POLICY:S03_SH05')).toBe(
      interpolate(t('rc3_check_shot_text_policy'), { shot: shotLabel(t, 'S03_SH05') })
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
    expect(
      adviceLabel(t, { code: 'SHOT_LINES_TOO_LONG', ref: 'S02_SH01', detail: { lines: 2, seconds: 11.6, limit: 10 } }, beatText, nameOf)
    ).toBe(interpolate(t('rc3_advice_lines_too_long'), { ref: shotLabel(t, 'S02_SH01'), lines: '2', seconds: '11.6', limit: '10' }));
    expect(
      adviceLabel(t, { code: 'REACTION_UNSEEN', ref: 'S02_SH01/S02_B04', detail: { actor: 'C_NARIN' } }, beatText, nameOf)
    ).toContain('Narin');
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
    expect(readingShot(d, 'S02_SH02')?.take.path).toBe('push_in');
    // A shot note of an earlier reading format has no take and is not drawn.
    expect(readingShot(direction({ reading: { version: 1, shots: [{ shot_id: 'S02_SH02', framing: {} }] } } as never), 'S02_SH02')).toBeNull();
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
    expect(onlyShotRuleErrors(['SHOT_BUDGET', 'SHOT_TEXT_POLICY:S01_SH01'])).toBe(true);
    expect(onlyShotRuleErrors(['SHOT_BUDGET', 'UNKNOWN_ASSET'])).toBe(false);
    expect(isRc3DirectionEditable(direction({ checkErrors: ['SHOT_TEXT_POLICY:S01_SH01'] }), run, [])).toBe(true);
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
    const code = 'SHOT_TEXT_POLICY:S04_SH03';
    expect(shotRuleLabel(t, code, 'editable')).toBe(interpolate(t('rc3_check_shot_text_policy'), { shot }));
    expect(shotRuleLabel(t, code, 'locked')).toBe(interpolate(t('rc3_check_shot_text_policy_locked'), { shot }));
    expect(shotRuleLabel(t, code, 'edit')).toBe(interpolate(t('rc3_check_shot_text_policy_edit'), { shot }));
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
    // CC-3: the server refuses a direction made before an approved Step 3 record changed.
    expect(approvalRefusalText(t, 'step3_changed', 0)).toBe(t('rc3_direction_approve_step3_changed'));
    expect(approvalRefusalText(t, 'something_new', 0)).toBe(t('rc3_direction_approve_failed'));
    expect(approvalRefusalText(t, undefined, 0)).toBe(t('rc3_direction_approve_failed'));
  });

  it('B3: a v4 direction is never editable, whatever its errors', () => {
    expect(isV4Direction(direction(v4))).toBe(true);
    expect(isV4Direction(direction())).toBe(false);
    expect(isV4Direction(direction({ stateValidationSummary: null } as unknown as Partial<Rc3Direction>))).toBe(false);
    expect(isRc3DirectionEditable(direction(), run, [])).toBe(true);
    expect(isRc3DirectionEditable(direction(v4), run, [])).toBe(false);
    expect(isRc3DirectionEditable(direction({ ...v4, checkErrors: ['SHOT_TEXT_POLICY:S01_SH01'] }), run, [])).toBe(false);
  });

  it('F1/F4: the new advice reads as plain sentences with shots, fields and counts', () => {
    const cut = adviceLabel(t, { code: 'TEXT_CUT_OFF', ref: 'S04_SH12', detail: ['audio_intent', 'acting'] }, beatText, nameOf);
    expect(cut).toBe(
      interpolate(t('rc3_advice_text_cut_off'), {
        ref: shotLabel(t, 'S04_SH12'),
        fields: `${t('rc3_direction_shot_audio')}, ${t('rc3_direction_shot_acting')}`,
      })
    );
    for (const code of ['KEY_MOMENT_CROWDED', 'FRAMING_MAY_BREAK']) {
      const text = adviceLabel(t, { code, ref: 'S02_SH01/S02_B04' }, beatText, nameOf);
      expect(text).not.toContain(code);
      expect(text).toContain(shotLabel(t, 'S02_SH01'));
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
        { code: 'REACTION_UNSEEN', ref: 'S02_SH02/S02_B04', detail: { actor: 'C_NARIN' } },
      ],
    } as Partial<Rc3Direction>);
    expect(shotAdvice(d, 'S02_SH02').map((a) => a.code)).toEqual(['TEXT_CUT_OFF', 'REACTION_UNSEEN']);
    expect(shotAdvice(d, 'S02_SH0')).toEqual([]);
    expect(shotAdvice(direction(), 'S02_SH02')).toEqual([]);
  });
});
