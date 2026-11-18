// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3Direction, Rc3Run, Rc3SceneGraphEntry } from '../../services/firestore/types';

const callRc3World = vi.fn();

vi.mock('@/lib/rc3/rc3World', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/rc3/rc3World')>()),
  callRc3World: (...args: unknown[]) => callRc3World(...args),
}));

import { StagingPanel } from './StagingPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

/** CL-3: a check line's main text, and its technical details once opened. */
const mainOf = (li: Element) => li.querySelector('[data-testid="check-line-main"]')?.textContent ?? '';
function detailsOf(li: HTMLElement): string {
  fireEvent.click(within(li).getByRole('button', { name: t('rc3_state_review_details') }));
  return li.querySelector('[data-testid="check-line-details"]')?.textContent ?? '';
}
const sceneWord = (n: string) => interpolate(t('rc3_check_scene'), { n });

function sceneEntry(sceneId: string): Rc3SceneGraphEntry {
  return {
    repaired: false,
    error: null,
    violations: [],
    graph: {
      status: 'ready',
      issues: [],
      scene: {
        scene_id: sceneId,
        look: { time_of_day: 'night', light: 'moon' },
        geography: { zones: [{ zone_id: 'room', description: 'a room' }], openings: [] },
        entry: { characters: [], props: [], openings: [] },
        shots: [],
      },
    },
  } as unknown as Rc3SceneGraphEntry;
}

function direction(extra: Partial<Rc3Direction> = {}): Rc3Direction {
  return {
    directionDigest: 'd1',
    sceneGraphDigest: 'd1',
    sceneGraphs: { S01: sceneEntry('S01'), S02: sceneEntry('S02') },
    sceneTimelines: {
      S01: { timeline: 'dream', source: 'text', cue: 'nightmare' },
      S02: { timeline: 'main', source: 'default', cue: null },
    },
    ...extra,
  } as Rc3Direction;
}

const RUN = { id: 'run-1', sceneTimelineOverrides: { S02: 'flashback' } } as unknown as Rc3Run;

function show(d: Rc3Direction, withRun = true) {
  return render(
    <LanguageProvider>
      <StagingPanel direction={d} projectId={withRun ? 'p1' : undefined} run={withRun ? RUN : undefined} />
    </LanguageProvider>
  );
}

beforeEach(() => {
  callRc3World.mockReset();
  vi.stubEnv('NEXT_PUBLIC_RC3_STORY_TIMELINE_ENABLED', 'true');
});
afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
});

describe('StagingPanel scene timelines (W1)', () => {
  it('shows the derived timeline with its cue, and the PD override over it', () => {
    show(direction());
    const dream = screen.getByTestId('staging-timeline-S01');
    expect(dream.getAttribute('data-timeline')).toBe('dream');
    expect(dream.textContent).toContain(interpolate(t('rc3_timeline_label'), { timeline: t('rc3_timeline_dream') }));
    expect(dream.textContent).toContain(interpolate(t('rc3_timeline_why_text'), { cue: 'nightmare' }));
    const overridden = screen.getByTestId('staging-timeline-S02');
    expect(overridden.getAttribute('data-timeline')).toBe('flashback');
    expect(overridden.textContent).toContain(t('rc3_timeline_why_pd'));
    expect((screen.getByTestId('staging-timeline-pick-S02') as HTMLSelectElement).value).toBe('flashback');
  });

  it('saves an override through the backend and clears it with automatic', async () => {
    callRc3World.mockResolvedValue({});
    show(direction());
    fireEvent.change(screen.getByTestId('staging-timeline-pick-S01'), { target: { value: 'imagined' } });
    await waitFor(() =>
      expect(callRc3World).toHaveBeenCalledWith('timeline', { projectId: 'p1', runId: 'run-1', sceneId: 'S01', timeline: 'imagined' })
    );
    await waitFor(() => expect(screen.getByTestId('staging-timeline-S01').getAttribute('data-timeline')).toBe('imagined'));

    fireEvent.change(screen.getByTestId('staging-timeline-pick-S02'), { target: { value: '' } });
    await waitFor(() =>
      expect(callRc3World).toHaveBeenLastCalledWith('timeline', { projectId: 'p1', runId: 'run-1', sceneId: 'S02', timeline: null })
    );
    await waitFor(() => expect(screen.getByTestId('staging-timeline-S02').getAttribute('data-timeline')).toBe('main'));
  });

  it('shows a failed save and keeps the timeline', async () => {
    callRc3World.mockRejectedValue(new Error('down'));
    show(direction());
    fireEvent.change(screen.getByTestId('staging-timeline-pick-S01'), { target: { value: 'main' } });
    expect(await screen.findByTestId('staging-timeline-error-S01')).toBeTruthy();
    expect(screen.getByTestId('staging-timeline-S01').getAttribute('data-timeline')).toBe('dream');
  });

  it('is read-only without the run, and hidden without the flag or when stale', () => {
    show(direction(), false);
    expect(screen.getByTestId('staging-timeline-S01')).toBeTruthy();
    expect(screen.queryByTestId('staging-timeline-pick-S01')).toBeNull();
    cleanup();
    show(direction({ sceneGraphDigest: 'old' }));
    expect(screen.queryByTestId('staging-timeline-S01')).toBeNull();
    cleanup();
    vi.stubEnv('NEXT_PUBLIC_RC3_STORY_TIMELINE_ENABLED', 'false');
    show(direction());
    expect(screen.queryByTestId('staging-timeline-S01')).toBeNull();
  });

  it('shows the identity check only when it differs from the ID check (W2 shadow)', () => {
    const conflict = { level: 'warning' as const, code: 'LEDGER_CONDITION' as const, entryId: 'e1', projectId: 'p0', sceneId: 'S01', message: 'Mira was injured' };
    show(direction({ ledgerConflicts: [], ledgerConflictsShadow: [conflict] }));
    expect(mainOf(within(screen.getByTestId('staging-ledger-shadow')).getByRole('listitem'))).toBe(
      `${t('rc3_check_family_series')} (${sceneWord('1')})`
    );
    cleanup();
    show(direction({ ledgerConflicts: [conflict], ledgerConflictsShadow: [] }));
    expect(screen.getByTestId('staging-ledger-shadow').textContent).toContain(t('rc3_staging_ledger_shadow_none'));
    cleanup();
    show(direction({ ledgerConflicts: [conflict], ledgerConflictsShadow: [{ ...conflict, message: 'other words' }] }));
    expect(screen.queryByTestId('staging-ledger-shadow')).toBeNull();
    cleanup();
    show(direction({ ledgerConflicts: [conflict] }));
    expect(screen.queryByTestId('staging-ledger-shadow')).toBeNull();
  });

  it('lists the continuity checks of every scene, and none when stale (W5)', () => {
    const finding = { level: 'warning' as const, code: 'ITEM_DESTROYED' as const, sceneId: 'S02', shotId: null, entityId: 'sword',
      message: 'a short sword was destroyed earlier, but it is in S02' };
    show(direction({ worldChecks: [finding, { ...finding, code: 'ACTS_AGAINST_CONDITION' as const, shotId: 'S02_SH010' }] }));
    const list = screen.getByTestId('staging-world-checks');
    expect(list.textContent).toContain(t('rc3_staging_world_checks'));
    const lines = within(list).getAllByRole('listitem');
    expect(mainOf(lines[0])).toBe(`${t('rc3_check_family_objects')} (${sceneWord('2')})`);
    expect(mainOf(lines[1])).toBe(
      `${t('rc3_check_family_condition')} (${sceneWord('2')} · ${interpolate(t('rc3_state_review_shot'), { shot: '10' })})`
    );
    expect(list.textContent).not.toMatch(/ITEM_DESTROYED|ACTS_AGAINST_CONDITION|S02_SH010/);
    expect(detailsOf(lines[0])).toBe('ITEM_DESTROYED S02a short sword was destroyed earlier, but it is in S02');
    cleanup();
    show(direction({ worldChecks: [finding], sceneGraphDigest: 'old' }));
    expect(screen.queryByTestId('staging-world-checks')).toBeNull();
    cleanup();
    show(direction({ worldChecks: [] }));
    expect(screen.queryByTestId('staging-world-checks')).toBeNull();
  });

  it('anchors a flashback to an episode and lists the timeline checks (W6)', async () => {
    vi.stubEnv('NEXT_PUBLIC_RC3_TIMELINE_STATE_ENABLED', 'true');
    callRc3World.mockImplementation(async (action: string) =>
      action === 'episodes'
        ? { seriesId: 's', problems: [], episodes: [{ projectId: 'ep1', name: 'Episode one', predecessorId: null, order: 1, source: 'chain' }] }
        : {}
    );
    const flashRun = { id: 'run-1', sceneTimelineOverrides: { S02: 'flashback' }, sceneTimelineAnchors: { S02: { start: true } } } as unknown as Rc3Run;
    render(
      <LanguageProvider>
        <StagingPanel
          direction={direction({ timelineChecks: [{ level: 'warning', code: 'FLASHBACK_PRESENT_VARIANT', sceneId: 'S02', entityId: 'C_A_PRESENT', message: 'uses C_A_PRESENT' }] })}
          projectId="p1"
          run={flashRun}
        />
      </LanguageProvider>
    );
    expect(screen.getByTestId('staging-as-of-S02').textContent).toContain(
      interpolate(t('rc3_timeline_as_of'), { asOf: t('rc3_timeline_as_of_start') })
    );
    expect(screen.queryByTestId('staging-as-of-S01')).toBeNull(); // not a flashback
    await waitFor(() => expect(screen.getAllByRole('option', { name: '#1 Episode one' })).toHaveLength(1));
    fireEvent.change(screen.getByTestId('staging-as-of-pick-S02'), { target: { value: 'ep1' } });
    fireEvent.change(screen.getByTestId('staging-as-of-scene-S02'), { target: { value: 'S05' } });
    fireEvent.click(screen.getByTestId('staging-as-of-save-S02'));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenCalledWith('timeline', {
        projectId: 'p1', runId: 'run-1', sceneId: 'S02', timeline: 'flashback', asOf: { projectId: 'ep1', sceneId: 'S05' },
      })
    );
    await waitFor(() => expect(screen.getByTestId('staging-as-of-S02').textContent).toContain('Episode one S05'));
    expect(mainOf(within(screen.getByTestId('staging-timeline-checks')).getByRole('listitem'))).toBe(
      `${t('rc3_check_family_flashback')} (${sceneWord('2')})`
    );
  });

  it('lists the ability checks (W7)', () => {
    show(direction({ abilityChecks: [{ level: 'warning', code: 'ABILITY_UNAVAILABLE', sceneId: 'S01', shotId: 'S01_SH020',
      entityId: 'C_A', message: 'C_A uses fire manipulation, which is not available now' }] }));
    const ability = within(screen.getByTestId('staging-ability-checks')).getByRole('listitem');
    expect(mainOf(ability)).toBe(
      `${t('rc3_check_family_ability')} (${sceneWord('1')} · ${interpolate(t('rc3_state_review_shot'), { shot: '20' })})`
    );
    expect(detailsOf(ability)).toBe('ABILITY_UNAVAILABLE S01 S01_SH020C_A uses fire manipulation, which is not available now');
    cleanup();
    show(direction({ abilityChecks: [] }));
    expect(screen.queryByTestId('staging-ability-checks')).toBeNull();
  });

  it('lists the address checks (W8)', () => {
    show(direction({ relationshipChecks: [{ level: 'warning', code: 'WRONG_ADDRESS', sceneId: 'S01', shotId: 'S01_SH010',
      entityId: 'C_A', message: "C_A calls C_B 'sister', but C_A is the child" }] }));
    expect(mainOf(within(screen.getByTestId('staging-relationship-checks')).getByRole('listitem'))).toBe(
      `${t('rc3_check_family_address')} (${sceneWord('1')} · ${interpolate(t('rc3_state_review_shot'), { shot: '10' })})`
    );
  });
});

describe('StagingPanel: how each scene starts sits above its storyline line (RC4 U-E4-8, T-2)', () => {
  it('puts the start line right under the header, before the storyline line', () => {
    const plain = sceneEntry('S01');
    const stamped = { ...plain, graph: { ...plain.graph, stamp: { reader: { release: 'all' } } } } as Rc3SceneGraphEntry;
    show(direction({ sceneGraphs: { S01: stamped, S02: sceneEntry('S02') } }));
    const start = screen.getByTestId('scene-start-S01');
    const storyline = screen.getByTestId('staging-timeline-S01');
    expect(start.compareDocumentPosition(storyline) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(start.getAttribute('data-mode')).toBe('all');
    expect(screen.queryByTestId('scene-start-S02')).toBeNull(); // no stamp: no line
  });
});
