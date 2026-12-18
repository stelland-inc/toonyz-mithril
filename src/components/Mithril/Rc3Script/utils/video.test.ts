import { describe, expect, it } from 'vitest';

import {
  toRc3Clip,
  toRc3Direction,
  toRc3Run,
  toRc3Storyboard,
  toRc3VideoPlan,
} from '../../services/firestore/rc3Runs';
import { translate, type TranslationKey } from '@/lib/i18n';
import { isRc3PlanPromptEditable, lipsyncBadge, modelPrompt, promptDiffersFromModel, rc3ClipErrorText } from './video';

const run = toRc3Run('r1', { views: { story: '', screenplay: '', scriptDigest: 'sc1' } });
const direction = toRc3Direction('d1', 'r1', { scriptDigest: 'sc1', directionDigest: 'dd1' });
const storyboard = toRc3Storyboard('s1', 'r1', 'd1', {
  status: 'ready',
  directionDigest: 'dd1',
  storyboardDigest: 'sd1',
});

const jobs = (prompts: Record<string, string>) => ({
  jobs: Object.entries(prompts).map(([s, p]) => ({ job_id: `J-${s}`, shot_ids: [s], provider_prompt: p })),
});

const plan = (extra: Parameters<typeof toRc3VideoPlan>[4] = {}) =>
  toRc3VideoPlan('p1', 'r1', 'd1', 's1', {
    status: 'ready',
    storyboardDigest: 'sd1',
    plan: {
      script_hash: 'h',
      direction_hash: 'h',
      jobs: ['SH1', 'SH2'].map((s) => ({
        job_id: `J-${s}`,
        shot_ids: [s],
        request_duration_sec: 5,
        reference_ids: [],
      })),
    },
    generation: jobs({ SH1: 'P1', SH2: 'P2' }),
    ...extra,
  });


// #1024: a sheet drawn after the direction ran, for something it listed as missing.
const newSheetDirection = {
  assetSources: {},
  sheetPin: {},
  missing: { characters: ['C_NEW'], locations: [], items: [] },
} as const;
const newSheetDocs = (loaded = true) => ({
  props: [{ id: 'p9', category: 'character', name: 'C_NEW', designSheetImageRef: 'https://cdn/c.png' }],
  backgrounds: [],
  loaded,
});

describe('isRc3PlanPromptEditable (#998 D1, D6)', () => {
  it('is false once a sheet the direction pinned changed (#1000)', () => {
    const pinned = {
      ...direction,
      assetSources: { 'CHAR:A': { sheetType: 'prop', docId: 'p1', name: 'A', imageRef: 'x' } },
      sheetPin: { 'CHAR:A': { description: 'tall', drawnAt: null } },
    } as typeof direction;
    const docs = (description: string, loaded = true) => ({
      props: [{ id: 'p1', description }],
      backgrounds: [],
      loaded,
    });
    expect(isRc3PlanPromptEditable(plan(), storyboard, pinned, run, [], docs('short') as never)).toBe(false);
    expect(isRc3PlanPromptEditable(plan(), storyboard, pinned, run, [], docs('tall') as never)).toBe(true);
    expect(isRc3PlanPromptEditable(plan(), storyboard, pinned, run, [], docs('short', false) as never)).toBe(true);
  });

  it('is false once a sheet appeared for a missing entity (#1024)', () => {
    const d = { ...direction, ...newSheetDirection } as unknown as typeof direction;
    expect(isRc3PlanPromptEditable(plan(), storyboard, d, run, [], newSheetDocs() as never)).toBe(false);
    expect(isRc3PlanPromptEditable(plan(), storyboard, d, run, [], newSheetDocs(false) as never)).toBe(true);
  });

  it('is true for a ready, current plan with no clip in flight', () => {
    expect(isRc3PlanPromptEditable(plan(), storyboard, direction, run, [])).toBe(true);
    const clips = [toRc3Clip('SH1', { status: 'done' }), toRc3Clip('SH2', { status: 'failed' })];
    expect(isRc3PlanPromptEditable(plan(), storyboard, direction, run, clips)).toBe(true);
  });

  it('stays true for a new plan after a frame text edit, and false for an old plan (#1026 R3, R8)', () => {
    const edited = toRc3Storyboard('s1', 'r1', 'd1', {
      status: 'ready',
      directionDigest: 'dd1',
      storyboardDigest: 'sd2', // the digest moved with the edit
      storyboard: {
        frames: ['SH1', 'SH2'].map((shot_id) => ({
          shot_id,
          asset_ids: [],
          start_state: shot_id === 'SH1' ? 'edited' : 's',
          visual_instruction: 'v',
        })),
      },
    });
    const pinned = plan({ framePrompts: { SH1: 'old', SH2: 'old' } });
    expect(isRc3PlanPromptEditable(pinned, edited, direction, run, [])).toBe(true);
    expect(isRc3PlanPromptEditable(plan(), edited, direction, run, [])).toBe(false);
    const otherShots = plan({ framePrompts: { SH1: 'old' } });
    expect(isRc3PlanPromptEditable(otherShots, edited, direction, run, [])).toBe(false);
  });

  it('is false for a plan that is not ready or has no plan or generation', () => {
    for (const extra of [
      { status: 'review' as const },
      { status: 'blocked' as const },
      { status: 'failed' as const },
      { status: 'running' as const },
      { generation: null },
      { plan: null },
    ]) {
      expect(isRc3PlanPromptEditable(plan(extra), storyboard, direction, run, [])).toBe(false);
    }
  });

  it('is false when the plan, the storyboard or the direction is stale', () => {
    expect(isRc3PlanPromptEditable(plan({ storyboardDigest: 'old' }), storyboard, direction, run, [])).toBe(false);
    const old = toRc3Storyboard('s1', 'r1', 'd1', { ...storyboard, directionDigest: 'old' });
    expect(isRc3PlanPromptEditable(plan(), old, direction, run, [])).toBe(false);
    expect(isRc3PlanPromptEditable(plan(), storyboard, { ...direction, scriptDigest: 'old' }, run, [])).toBe(false);
  });

  it('is false while a clip is queued, submitting or generating', () => {
    for (const status of ['queued', 'submitting', 'generating'] as const) {
      const clips = [toRc3Clip('SH2', { status })];
      expect(isRc3PlanPromptEditable(plan(), storyboard, direction, run, clips)).toBe(false);
    }
  });
});

describe('promptDiffersFromModel (#998 O7)', () => {
  it('is false before any edit and when the prompt matches the model copy', () => {
    expect(promptDiffersFromModel(plan(), 'SH1')).toBe(false);
    expect(promptDiffersFromModel(plan({ modelGeneration: jobs({ SH1: 'P1', SH2: 'P2' }) }), 'SH1')).toBe(false);
  });

  it('is true only for the shot that differs, and false for an unknown shot', () => {
    const edited = plan({
      generation: jobs({ SH1: 'changed', SH2: 'P2' }),
      modelGeneration: jobs({ SH1: 'P1', SH2: 'P2' }),
    });
    expect(promptDiffersFromModel(edited, 'SH1')).toBe(true);
    expect(promptDiffersFromModel(edited, 'SH2')).toBe(false);
    expect(promptDiffersFromModel(edited, 'SH9')).toBe(false);
    expect(modelPrompt(edited, 'SH1')).toBe('P1');
    expect(modelPrompt(plan(), 'SH1')).toBeNull();
  });
});

describe('lipsyncBadge (#1009 R11)', () => {
  it('is null without a clip or for a clip with no lip-sync status', () => {
    expect(lipsyncBadge(undefined)).toBeNull();
    expect(lipsyncBadge(toRc3Clip('SH1', {}))).toBeNull();
  });

  it('counts renders: a pass after n failed renders took n + 1', () => {
    expect(lipsyncBadge(toRc3Clip('SH1', { lipsyncStatus: 'applied' }))).toEqual({
      status: 'applied',
      reason: null,
      renders: 1,
    });
    const retried = toRc3Clip('SH1', {
      lipsyncStatus: 'applied',
      lipsyncReason: 'ignored',
      lipsyncAttempts: [
        { attempt: 1, reason: 'wrong_line' },
        { attempt: 2, reason: 'sync_over_80ms' },
      ],
    });
    expect(lipsyncBadge(retried)).toEqual({ status: 'applied', reason: null, renders: 3 });
  });

  it('keeps the reason for a fallback or skip, and never reports fewer than one render', () => {
    expect(lipsyncBadge(toRc3Clip('SH1', { lipsyncStatus: 'skipped', lipsyncReason: 'multi_speaker' }))).toEqual({
      status: 'skipped',
      reason: 'multi_speaker',
      renders: 1,
    });
    const fallback = toRc3Clip('SH1', {
      lipsyncStatus: 'fallback',
      lipsyncReason: 'wrong_line',
      lipsyncAttempts: [1, 2, 3].map((attempt) => ({ attempt, reason: 'wrong_line' })),
    });
    expect(lipsyncBadge(fallback)).toEqual({ status: 'fallback', reason: 'wrong_line', renders: 3 });
  });

  it('marks a fallback or skip silent only when the clip shipped with no dialogue audio', () => {
    const none = toRc3Clip('SH1', { lipsyncStatus: 'skipped', lipsyncReason: 'auth_failed', dialogueAudio: 'none' });
    expect(lipsyncBadge(none)).toEqual({ status: 'skipped', reason: 'auth_failed', renders: 1, silent: true });
    const voiced = toRc3Clip('SH1', { lipsyncStatus: 'fallback', lipsyncReason: 'wrong_line', dialogueAudio: 'voice' });
    expect(lipsyncBadge(voiced)?.silent).toBeUndefined();
    const older = toRc3Clip('SH1', { lipsyncStatus: 'skipped', lipsyncReason: 'prepare_failed' });
    expect(lipsyncBadge(older)?.silent).toBeUndefined();
    const applied = toRc3Clip('SH1', { lipsyncStatus: 'applied', dialogueAudio: 'none' });
    expect(lipsyncBadge(applied)?.silent).toBeUndefined();
  });

  it('carries the measured fit only for a line_too_long skip', () => {
    const fit = { lineSec: 4.35, limitSec: 4 };
    expect(
      lipsyncBadge(toRc3Clip('SH1', { lipsyncStatus: 'skipped', lipsyncReason: 'line_too_long', lipsyncFit: fit }))
    ).toEqual({ status: 'skipped', reason: 'line_too_long', renders: 1, fit });
    expect(
      lipsyncBadge(toRc3Clip('SH1', { lipsyncStatus: 'skipped', lipsyncReason: 'multi_speaker', lipsyncFit: fit }))?.fit
    ).toBeUndefined();
    expect(
      lipsyncBadge(toRc3Clip('SH1', { lipsyncStatus: 'skipped', lipsyncReason: 'line_too_long' }))?.fit
    ).toBeUndefined();
  });
});

describe('lipsyncBadge audio source (#1041 R9, R10)', () => {
  it('an old clip without audioSource keeps its badge and is not native', () => {
    const badge = lipsyncBadge(toRc3Clip('SH1', { lipsyncStatus: 'applied' }));
    expect(badge?.native).toBeUndefined();
    expect(badge?.noEffects).toBeUndefined();
  });

  it('reads audioSource and nativeReason off the clip', () => {
    expect(lipsyncBadge(toRc3Clip('SH1', { lipsyncStatus: 'applied', audioSource: 'native' }))?.native).toBe(true);
    expect(lipsyncBadge(toRc3Clip('SH1', { audioSource: 'silent', nativeReason: 'invented_speech' }))?.noEffects).toBe(true);
  });
});

describe('rc3ClipErrorText (#1053 S9)', () => {
  const t = (key: TranslationKey) => translate(key, 'en');
  it('localizes BALANCE_TOO_LOW and keeps other errors as written', () => {
    const clip = (error: unknown) => toRc3Clip('SH1', { error } as never);
    expect(rc3ClipErrorText(clip({ code: 'BALANCE_TOO_LOW', message: 'raw english' }), t)).toBe(
      'Video generation stopped because the balance is too low.'
    );
    expect(rc3ClipErrorText(clip({ code: 'BUDGET_REACHED', message: 'cap hit' }), t)).toBe(
      translate('rc3_video_error_budget_reached', 'en')
    );
    expect(rc3ClipErrorText(clip({ code: 'x', message: 'moderation' }), t)).toBe('moderation');
    // An unexpected failure keeps the exception's own line in the server's log, not on the page.
    expect(rc3ClipErrorText(clip({ code: 'provider_error', message: 'TypeError: x is None' }), t)).not.toContain('TypeError');
    // Phase B review M-4: CC-3's refusal in the worker reads in the page's words, in either language.
    expect(rc3ClipErrorText(clip({ code: 'step3_changed', message: 'raw english' }), t)).toBe(
      translate('rc3_job_refused_step3_changed', 'en')
    );
    expect(rc3ClipErrorText(clip({ code: 'step3_changed', message: 'raw english' }), (k: TranslationKey) => translate(k, 'ko'))).toBe(
      translate('rc3_job_refused_step3_changed', 'ko')
    );
    expect(rc3ClipErrorText(clip('plain'), t)).toBe('plain');
    expect(rc3ClipErrorText(clip(null), t)).toBeNull();
    expect(rc3ClipErrorText(undefined, t)).toBeNull();
  });
});
