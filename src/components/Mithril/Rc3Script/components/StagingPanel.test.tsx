// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';

// RC4 E4a: the review block reads the server's switches; a v1 scene never reaches it.
const config = vi.hoisted(() => ({ storyMusic: undefined as boolean | undefined }));
vi.mock('@/lib/rc3/useRc3Config', () => ({
  useRc3Config: () => ({ stateReview: { enabled: true, accept: true, notAcceptable: [] }, ...config }),
}));

import { StagingPanel } from './StagingPanel';
import type { Rc3Direction, Rc3SceneGraphEntry } from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const entry: Rc3SceneGraphEntry = {
  repaired: true,
  error: null,
  violations: [
    { level: 'error', code: 'ALREADY_OPEN', shot_id: 'S03_SH020', message: 'C_NARIN opens front_door, which is already open' },
    { level: 'warning', code: 'NO_SHEET', shot_id: 'S03_SH030', message: 'C_EUNHO is in frame with no sheet' },
  ],
  graph: {
    status: 'ready',
    issues: [],
    scene: {
      scene_id: 'S03',
      look: { time_of_day: 'morning', light: 'warm sun' },
      geography: {
        zones: [
          { zone_id: 'room', description: "Narin's studio" },
          { zone_id: 'corridor', description: 'the corridor' },
        ],
        openings: [{ opening_id: 'front_door', between: ['room', 'corridor'], description: 'the front door' }],
      },
      entry: {
        characters: [
          { entity_id: 'C_NARIN', name: 'Narin', present: true, zone: 'room', posture: 'standing', facing: 'front_door', holding: [], outfit: 'cardigan', condition: '' },
        ],
        props: [],
        openings: [{ opening_id: 'front_door', state: 'closed' }],
      },
      shots: [
        {
          shot_id: 'S03_SH010',
          camera: { size: 'MS', angle: 'eye', move: 'static', toward: 'front_door' },
          in_frame: [{ entity_id: 'C_NARIN', screen: 'left', depth: 'fore' }],
          events: [{ verb: 'open', actor: 'C_NARIN', target: 'front_door', to: null, outfit: null, source_refs: [] }],
        },
        {
          shot_id: 'S03_SH020',
          camera: { size: 'CU', angle: 'eye', move: 'static', toward: 'C_NARIN' },
          in_frame: [],
          events: [],
        },
      ],
    },
  },
};

function direction(extra: Partial<Rc3Direction> = {}): Rc3Direction {
  return { directionDigest: 'd1', sceneGraphDigest: 'd1', sceneGraphs: { S03: entry }, ...extra } as Rc3Direction;
}

function show(d: Rc3Direction) {
  return render(
    <LanguageProvider>
      <StagingPanel direction={d} />
    </LanguageProvider>
  );
}

afterEach(cleanup);

/** CL-3: a check line's main text, and its technical details once opened. */
const mainOf = (li: Element) => li.querySelector('[data-testid="check-line-main"]')?.textContent ?? '';
function detailsOf(li: HTMLElement): string {
  fireEvent.click(within(li).getByRole('button', { name: t('rc3_state_review_details') }));
  return li.querySelector('[data-testid="check-line-details"]')?.textContent ?? '';
}
const shotWord = (shot: string) => interpolate(t('rc3_state_review_shot'), { shot });

describe('StagingPanel (batch 3)', () => {
  it('shows each shot with who is in frame and what changes, named from the scene', () => {
    show(direction());
    const first = screen.getByTestId('staging-shot-S03_SH010').textContent ?? '';
    expect(first).toContain('MS · eye · static');
    expect(first).toContain(`${t('rc3_staging_in_frame')}: Narin (left)`);
    expect(first).toContain(`${t('rc3_staging_changes')}: Narin open the front door`);
    expect(screen.getByTestId('staging-shot-S03_SH020').textContent).toContain(t('rc3_staging_nobody'));
    expect(screen.getByTestId('staging-scene-S03').textContent).toContain(t('rc3_staging_repaired'));
    expect(screen.queryByTestId('direction-staging-stale')).toBeNull();
  });

  it('lists the continuity checks by level', () => {
    show(direction());
    const list = screen.getByTestId('staging-checks-S03');
    expect(list.textContent).toContain(t('rc3_staging_continuity'));
    const items = list.querySelectorAll<HTMLElement>('li[data-level]');
    expect([...items].map((li) => li.getAttribute('data-level'))).toEqual(['error', 'warning']);
    // CL-3, CL-4, CL-7: the severity word, the family and the shot; the code only under the details (CL-5).
    expect(mainOf(items[0])).toBe(`${t('rc3_check_severity_error')} · ${t('rc3_check_family_door')} (${shotWord('20')})`);
    expect(mainOf(items[1])).toBe(`${t('rc3_check_severity_warning')} · ${t('rc3_check_family_acting')} (${shotWord('30')})`);
    expect(list.textContent).not.toMatch(/ALREADY_OPEN|NO_SHEET|S03_SH0/);
    expect(detailsOf(items[0])).toBe('ALREADY_OPEN S03_SH020C_NARIN opens front_door, which is already open');
  });

  it('says the staging is stale once the direction changed, and shows a failed scene', () => {
    show(direction({ directionDigest: 'd2', sceneGraphs: { S03: { ...entry, graph: null, violations: [], error: 'RunStoppedError: x' } } }));
    expect(screen.getByTestId('direction-staging-stale').textContent).toBe(t('rc3_staging_stale'));
    expect(screen.getByTestId('staging-error-S03').textContent).toBe(
      interpolate(t('rc3_staging_failed'), { error: 'RunStoppedError: x' })
    );
  });

  it('lists each performance with its shift, intent and what it reacts to (batch 4)', () => {
    const withPerf: Rc3SceneGraphEntry = JSON.parse(JSON.stringify(entry));
    withPerf.graph!.scene.shots[0].performances = [
      {
        entity_id: 'C_NARIN', role: 'actor', intent: 'get out before she is late', nuance: 'fear.panic',
        start_nuance: 'cognition.realisation', end_nuance: 'fear.panic', intensity: 4, gaze: 'front_door', reacts_to: null,
      },
    ];
    withPerf.graph!.scene.shots[1].performances = [
      {
        entity_id: 'C_NARIN', role: 'reactor', intent: '', nuance: 'surprise.shock',
        start_nuance: 'surprise.shock', end_nuance: 'surprise.shock', intensity: 3, gaze: '', reacts_to: 'S03_SH010#0',
      },
    ];
    show(direction({ sceneGraphs: { S03: withPerf } }));
    expect(screen.getByTestId('staging-perf-S03_SH010').textContent).toBe(
      'Narin: cognition.realisation → fear.panic (4) — get out before she is late'
    );
    expect(screen.getByTestId('staging-perf-S03_SH020').textContent).toBe(
      `Narin: surprise.shock (3) [${t('rc3_staging_reacts_to')} S03_SH010#0]`
    );
  });

  it('shows how a speaker says the line: to whom, pace, loudness and what they hide (audio V2)', () => {
    const withLine: Rc3SceneGraphEntry = JSON.parse(JSON.stringify(entry));
    withLine.graph!.scene.shots[0].performances = [
      {
        entity_id: 'C_NARIN', role: 'speaker', intent: 'warn him', nuance: 'smile.masking',
        start_nuance: 'smile.masking', end_nuance: 'smile.masking', intensity: 3, gaze: 'C_EUNHO', reacts_to: null,
        line: { addressee: 'C_EUNHO', conceal: 'fear.dread', pace: 'fast', loudness: 'whisper' },
      },
      {
        entity_id: 'C_EUNHO', role: 'listener', intent: '', nuance: 'neutral.attentive',
        start_nuance: 'neutral.attentive', end_nuance: 'neutral.attentive', intensity: 2, gaze: 'C_NARIN',
        reacts_to: null, line: null,
      },
    ];
    show(direction({ sceneGraphs: { S03: withLine } }));
    expect(screen.getByTestId('staging-line-S03_SH010-C_NARIN').textContent).toBe(
      ` ${interpolate(t('rc3_staging_line'), { to: 'C_EUNHO', pace: 'fast', loudness: 'whisper' })} ${interpolate(
        t('rc3_staging_line_conceal'),
        { nuance: 'fear.dread' }
      )}`
    );
    expect(screen.queryByTestId('staging-line-S03_SH010-C_EUNHO')).toBeNull();
  });

  it('lists the vocal cues of a scene with the sound plan (audio V7)', () => {
    const doc = direction({ sceneGraphs: { S03: entry } });
    doc.soundPlan = {
      version: 1,
      scenes: [{
        scene_id: 'S03', shot_ids: ['S03_SH010'],
        ambience: { key: 'k', place: 'hall', time: 'night', prompt: 'p' }, music: null, foley: [],
        vocal: [{ shot_id: 'S03_SH010', entity_id: 'C_NARIN', kind: 'gasp', event: 'S03_SH010#0', delay: 0.15, pan: -0.35 }],
      }],
    };
    show(doc);
    expect(screen.getByTestId('staging-vocal-S03').textContent).toBe(
      ` — ${interpolate(t('rc3_staging_sound_vocal'), { cues: `${interpolate(t('rc3_shot_label'), { scene: '3', shot: '10' })} Narin ${t('rc3_vocal_kind_gasp')}` })}`
    );
  });

  it('shows the transition of each shot with its reason as the title (batch 5)', () => {
    const withCuts: Rc3SceneGraphEntry = JSON.parse(JSON.stringify(entry));
    withCuts.graph!.scene.shots[0].transition_in = { kind: 'time_skip', reason: 'from bed to dressed' };
    show(direction({ sceneGraphs: { S03: withCuts } }));
    const badge = screen.getByTestId('staging-transition-S03_SH010');
    expect(badge.textContent).toBe('time skip');
    expect(badge.getAttribute('title')).toBe('from bed to dressed');
    expect(screen.queryByTestId('staging-transition-S03_SH020')).toBeNull();
  });

  it('shows the sound plan of each scene while the staging is current (batch 7)', () => {
    const sound = {
      version: 1,
      scenes: [
        {
          scene_id: 'S03', shot_ids: ['S03_SH010'],
          ambience: { key: 'k', place: 'a narrow wet alley', time: 'night', prompt: 'p' },
          music: { from: 'fear.dread', to: 'fear.panic', mood: 'ominous and tense', prompt: 'p' },
          foley: [{ shot_id: 'S03_SH010', verb: 'open', prompt: 'a rusted back door opening' }],
        },
      ],
    };
    show(direction({ soundPlan: sound }));
    expect(screen.getByTestId('staging-sound-S03').textContent).toBe(
      interpolate(t('rc3_staging_sound'), { where: 'a narrow wet alley, night', music: 'ominous and tense' }) +
        ' — ' +
        interpolate(t('rc3_staging_sound_foley'), { cues: `${interpolate(t('rc3_shot_label'), { scene: '3', shot: '10' })} a rusted back door opening` })
    );
    cleanup();
    show(direction({ soundPlan: sound, sceneGraphDigest: 'old' }));
    expect(screen.queryByTestId('staging-sound-S03')).toBeNull();
    cleanup();
    // Step 6 story audit: with the story's music on, the line says what the music follows.
    config.storyMusic = true;
    show(direction({ soundPlan: sound, reading: { scenes: [{ scene_id: 'S03', tension: 4 }] } as never }));
    expect(screen.getByTestId('staging-sound-S03').textContent).toContain(interpolate(t('rc3_staging_sound_music_story'), { n: 4 }));
    expect(screen.getByTestId('staging-sound-S03').textContent).not.toContain('ominous');
    config.storyMusic = undefined;
  });

  it('lists where this staging disagrees with the approved series facts (batch 16)', () => {
    const conflict = {
      level: 'warning' as const, code: 'LEDGER_POSSESSION' as const, entryId: 'e1', projectId: 'ep1', sceneId: 'S03',
      message: 'a school bag starts S03 held by Mira, but the series ledger says Eunho has it',
    };
    show(direction({ ledgerConflicts: [conflict] }));
    expect(screen.getByTestId('staging-ledger-conflicts').textContent).toBe(
      t('rc3_staging_ledger_conflicts') +
        `${t('rc3_check_family_series')} (${interpolate(t('rc3_check_scene'), { n: '3' })})` +
        t('rc3_state_review_details')
    );
    const line = within(screen.getByTestId('staging-ledger-conflicts')).getByRole('listitem');
    expect(detailsOf(line)).toBe(`LEDGER_POSSESSION S03${conflict.message}`);
    cleanup();
    show(direction({ ledgerConflicts: [conflict], sceneGraphDigest: 'old' }));
    expect(screen.queryByTestId('staging-ledger-conflicts')).toBeNull();
  });

  it('names who a direction-level check is about from that scene, and leaves an unnamed ID out (CL-4)', () => {
    const check = { level: 'warning' as const, code: 'ACTS_AGAINST_CONDITION' as const, sceneId: 'S03', shotId: 'S03_SH010',
      entityId: 'C_NARIN', message: 'C_NARIN runs while injured' };
    show(direction({ worldChecks: [check, { ...check, entityId: 'C_NOBODY' }] }));
    const lines = within(screen.getByTestId('staging-world-checks')).getAllByRole('listitem');
    const where = `${interpolate(t('rc3_check_scene'), { n: '3' })} · ${shotWord('10')}`;
    expect(mainOf(lines[0])).toBe(`${t('rc3_check_family_condition')} (${where} · Narin)`);
    expect(mainOf(lines[1])).toBe(`${t('rc3_check_family_condition')} (${where})`);
  });

  it('renders nothing without scene graphs', () => {
    const { container } = show(direction({ sceneGraphs: undefined }));
    expect(container.textContent).toBe('');
  });
});

describe('StagingPanel: the v4 continuity review (RC4 E4a)', () => {
  const v4: Rc3SceneGraphEntry = {
    ...entry,
    stateValidation: {
      status: 'review',
      reviewItems: [
        {
          id: 'i1',
          scene: 'S03',
          kind: 'event',
          entity: 'C_NARIN',
          attribute: 'event',
          rules: ['ALREADY_OPEN'],
          staged: { verb: 'open', actor: 'C_NARIN', target: 'front_door' },
          shot: 'S03_SH020',
          answers: ['keep_inherited', 'restage'],
          answer: null,
          open: true,
        },
      ],
    },
  };
  const summary = { status: 'review', reviewScenes: ['S03'], staleAnswers: [] };

  it('leaves a v1 scene exactly as before: no review block, no summary', () => {
    show(direction());
    expect(screen.queryByTestId('review-S03')).toBeNull();
    expect(screen.queryByTestId('staging-review-summary')).toBeNull();
  });

  it('shows a v4 scene its review, and the scenes waiting for an answer above the scenes', () => {
    show(direction({ sceneGraphs: { S03: v4 }, stateValidationSummary: summary }));
    expect(screen.getByTestId('review-S03')).toBeTruthy();
    expect(screen.getByTestId('review-sentence-i1').textContent).toContain('the front door');
    expect(screen.getByTestId('staging-review-summary').textContent).toBe(
      interpolate(t('rc3_state_review_summary'), { count: '1' })
    );
    // No project in this view: the review is shown, never answered.
    expect(screen.queryByTestId('review-form-i1')).toBeNull();
  });

  it('folds a v4 scene\'s check list to one closed line under its review (CL-2)', () => {
    show(direction({ sceneGraphs: { S03: v4 }, stateValidationSummary: summary }));
    expect(screen.queryByTestId('staging-checks-S03')).toBeNull();
    const notes = screen.getByTestId('staging-check-notes-S03');
    const toggle = within(notes).getByRole('button', { name: interpolate(t('rc3_staging_check_notes'), { count: '2' }) });
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(within(notes).queryAllByRole('listitem')).toHaveLength(0);
    fireEvent.click(toggle);
    const lines = within(notes).getAllByRole('listitem');
    expect(lines.map((li) => li.dataset.family)).toEqual(['door', 'acting']);
    expect(notes.textContent).not.toContain('ALREADY_OPEN');
    // A v1 scene keeps its titled list and has no fold.
    cleanup();
    show(direction());
    expect(screen.queryByTestId('staging-check-notes-S03')).toBeNull();
  });

  it('offers answers only with the direction as loaded, and never on a stale staging', () => {
    const render4 = (d: Rc3Direction) =>
      render(
        <LanguageProvider>
          <StagingPanel direction={{ ...d, id: 'd1', runId: 'r1' }} projectId="p1" />
        </LanguageProvider>
      );
    render4(direction({ sceneGraphs: { S03: v4 }, stateValidationSummary: summary }));
    expect(screen.getByTestId('review-form-i1')).toBeTruthy();
    cleanup();
    render4(direction({ sceneGraphs: { S03: v4 }, stateValidationSummary: summary, sceneGraphDigest: 'old' }));
    expect(screen.getByTestId('review-S03')).toBeTruthy();
    expect(screen.queryByTestId('review-form-i1')).toBeNull();
    expect(screen.queryByTestId('staging-review-summary')).toBeNull();
  });
});

describe('StagingPanel: how each scene starts (RC4 U-E4-8)', () => {
  const withRelease = (release: unknown): Rc3SceneGraphEntry =>
    ({ ...entry, graph: { ...entry.graph, stamp: { stateModel: 'v2', reader: { release } } } }) as Rc3SceneGraphEntry;

  it.each([
    ['none', 'rc3_scene_start_none_title', 'rc3_scene_start_none_line'],
    ['positions', 'rc3_scene_start_positions_title', 'rc3_scene_start_positions_line'],
    ['episode_positions', 'rc3_scene_start_episode_positions_title', 'rc3_scene_start_episode_positions_line'],
  ] as const)('shows the %s mode in plain words', (release, title, line) => {
    show(direction({ sceneGraphs: { S03: withRelease(release) } }));
    const start = screen.getByTestId('scene-start-S03');
    expect(start.getAttribute('data-mode')).toBe(release);
    expect(start.textContent).toBe(t(title) + t(line));
  });

  it('shows no line for a v1 scene or an unknown mode, and leaves the scene as before', () => {
    show(direction());
    expect(screen.queryByTestId('scene-start-S03')).toBeNull();
    cleanup();
    show(direction({ sceneGraphs: { S03: withRelease('later') } }));
    expect(screen.queryByTestId('scene-start-S03')).toBeNull();
  });
});
