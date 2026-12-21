// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3Direction, Rc3Run } from '../../services/firestore/types';
import { invalidateProjectRooms } from '../hooks/useProjectRooms';
import { blockingPlan, event, planChange, planEnd, planScene, planShot, sceneEntry, stagedShot } from '../utils/stageFixture';
import { shotLabel } from '../utils/shotLabels';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const mockSubscribe = vi.fn();
const mockApprove = vi.fn();
const fetchMock = vi.fn();

vi.mock('@/lib/rc3/useRc3Config', async () => ({ ...(await vi.importActual<typeof import('@/lib/rc3/useRc3Config')>('@/lib/rc3/useRc3Config')), useRc3Config: () => ({ workflowContract: true }) }));
vi.mock('../../services/firestore/rc3Runs', async () => {
  const actual = await vi.importActual<typeof import('../../services/firestore/rc3Runs')>('../../services/firestore/rc3Runs');
  return {
    ...actual,
    subscribeToRc3Directions: (...args: unknown[]) => mockSubscribe(...args),
    subscribeToRc3Storyboards: () => () => {},
    markRc3DirectionApproved: (...args: unknown[]) => mockApprove(...args),
  };
});
vi.mock('../hooks/useRc3SheetDocs', () => ({ useRc3SheetDocs: () => ({ props: [], backgrounds: [], loaded: false }) }));
vi.mock('../hooks/useRc3DirectionOrchestrator', () => ({
  useRc3DirectionOrchestrator: () => ({ submitJob: vi.fn(), cancelJob: vi.fn(), pendingCompletedUpdates: [], clearPendingUpdates: vi.fn() }),
}));
vi.mock('./StoryboardSection', () => ({ StoryboardSection: () => null }));

import { DirectionSection } from './DirectionSection';

const run = {
  id: 'run-1',
  views: { scriptDigest: 'sd' },
  script: {
    scenes: [
      { scene_id: 'S01_DOOR', location_ref: 'L1', beats: [{ beat_id: 'B1', kind: 'dialogue', actor_refs: ['C_ANA'], text: 'LINE ONE' }, { beat_id: 'B2', kind: 'action', actor_refs: ['C_ANA', 'C_BO'], text: 'ACTION TWO' }] },
      { scene_id: 'S02_HALL', location_ref: 'L1', beats: [{ beat_id: 'B3', kind: 'reaction', actor_refs: ['C_BO'], text: 'REACTION THREE' }] },
    ],
  },
  storyPack: { entities: [{ entity_id: 'C_ANA', display_name: 'Ana' }, { entity_id: 'C_BO', display_name: 'Bo' }] },
} as unknown as Rc3Run;

const shot = (id: string, scene: string, beats: string[], extra = {}) => ({
  shot_id: id, scene_id: scene, primary_beat_ids: beats, purpose: `PURPOSE ${id}`, entry_state: 'ENTRY', exit_state: 'EXIT', camera_movement: 'CAMERA', focus: 'FOCUS',
  composition: `COMPOSITION ${id}`, acting: [{ actor_ref: 'C_ANA', beat_id: beats[0], instruction: `ACTING ${id}` }], audio_intent: 'AUDIO', asset_ids: [], ...extra,
});
const shots = [shot('S01_SH01', 'S01_DOOR', ['B1']), shot('S01_SH02', 'S01_DOOR', ['B2']), shot('S02_SH01', 'S02_HALL', ['B3'])];
const graphs = {
  S02_HALL: sceneEntry({ shots: [stagedShot('S02_SH01')] }),
  S01_DOOR: sceneEntry({ shots: [stagedShot('S01_SH01', { events: [event('move', { to: 'z_hall' })] }), stagedShot('S01_SH02')] }),
};
/** The server's verified plan for those scenes. */
const plan = blockingPlan([
  planScene('S01_DOOR', { shots: [planShot('S01_SH01', { changes: [planChange('move', 'C_ANA', { from: 'z_room', to: 'z_hall' })], end: [planEnd('C_ANA', 'z_hall')] }), planShot('S01_SH02')] }),
  planScene('S02_HALL', { shots: [planShot('S02_SH01')] }),
]);
const direction = (extra: Partial<Rc3Direction> = {}) =>
  ({
    id: 'd1', runId: 'run-1', status: 'ready', scriptDigest: 'sd', model: null, assets: [], assetSources: {}, unused: [], unlinked: [], missing: { characters: [], locations: [] },
    direction: { shots }, issues: [], checkErrors: [], directionDigest: 'dd', sceneGraphDigest: 'dd', sceneGraphs: graphs, approval: null, calls: [], error: null, jobId: 'd1', createdBy: 'u', createdAt: null, ...extra,
  }) as unknown as Rc3Direction;

const show = (...directions: Rc3Direction[]) => {
  mockSubscribe.mockImplementation((_p: string, _r: string, cb: (d: Rc3Direction[]) => void) => {
    cb(directions);
    return () => {};
  });
  return render(
    <LanguageProvider>
      <DirectionSection projectId="p1" run={run} approver={{ id: 'u1', name: 'PD' }} nested={false} />
    </LanguageProvider>
  );
};
const tab = (key: Parameters<typeof translate>[0]) => screen.getByRole('tab', { name: new RegExp(t(key)) });
const visible = (id: string) => !(document.getElementById(`direction-view-${id}`)?.className ?? 'hidden').split(' ').includes('hidden');

beforeEach(() => {
  invalidateProjectRooms();
  mockApprove.mockReset().mockResolvedValue(undefined);
  fetchMock.mockReset().mockImplementation(async (url: string) => String(url).startsWith('/api/rc3-blocking') ? { ok: true, status: 200, json: async () => plan } : ({ ok: false, status: 404, json: async () => ({ code: 'not_found' }), text: async () => '' }));
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(cleanup);

describe('the Direction workspace', () => {
  it('opens on the shots; the other views are one click or one arrow key away', () => {
    show(direction());
    expect(visible('shots')).toBe(true);
    expect(visible('staging')).toBe(false);
    fireEvent.click(tab('rc3_view_staging'));
    expect([visible('shots'), visible('staging')]).toEqual([false, true]);
    tab('rc3_view_staging').focus();
    fireEvent.keyDown(tab('rc3_view_staging'), { key: 'ArrowLeft' });
    expect(tab('rc3_view_shots').getAttribute('aria-selected')).toBe('true');
    expect(document.activeElement).toBe(tab('rc3_view_shots'));
    expect(tab('rc3_view_staging').getAttribute('tabindex')).toBe('-1');
  });

  it('keeps the review a view of its own on narrow screens and a column on wide ones', () => {
    show(direction());
    const review = tab('rc3_view_review');
    expect(review.className).toContain('xl:hidden');
    const column = screen.getByTestId('direction-readiness').closest('[role="complementary"]') as HTMLElement;
    expect(column.className).toContain('hidden');
    expect(column.className).toContain('xl:block');
    fireEvent.click(review);
    expect(column.className.split(' ')).not.toContain('hidden');
  });

  it('groups the shots by scene and walks through them', () => {
    show(direction());
    const shotButtons = (scene: string) => screen.getByTestId(`nav-scene-${scene}`).querySelectorAll('ul button');
    expect(shotButtons('S01_DOOR')).toHaveLength(2);
    expect(shotButtons('S02_HALL')).toHaveLength(1);
    // One scene open at a time: the open shot's, until another is looked into.
    const scene = (id: string) => screen.getByTestId(`nav-scene-${id}`).querySelector('h3 button') as HTMLButtonElement;
    const openScenes = () => ['S01_DOOR', 'S02_HALL'].filter((id) => scene(id).getAttribute('aria-expanded') === 'true');
    expect(openScenes()).toEqual(['S01_DOOR']);
    fireEvent.click(scene('S02_HALL'));
    expect(openScenes()).toEqual(['S02_HALL']);
    fireEvent.click(scene('S01_DOOR'));
    const card = () => within(screen.getAllByTestId(/^shot-S0\d_SH\d\d$/).find((li) => !li.className.includes('hidden'))!);
    expect((card().getByRole('button', { name: t('rc3_stage_previous') }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(card().getByRole('button', { name: t('rc3_stage_next') }));
    fireEvent.click(card().getByRole('button', { name: t('rc3_stage_next') }));
    expect(screen.getByTestId('shot-S02_SH01').className).not.toContain('hidden');
    expect(openScenes()).toEqual(['S02_HALL']);
    expect((card().getByRole('button', { name: t('rc3_stage_next') }) as HTMLButtonElement).disabled).toBe(true);
    const list = screen.getByRole('navigation', { name: t('rc3_direction_shots') });
    expect(within(list).getByRole('button', { name: shotLabel(t, 'S02_SH01') }).getAttribute('aria-pressed')).toBe('true');
    // The phone pickers follow, and lead.
    const [scenePicker, shotPicker] = within(list).getAllByRole('combobox') as HTMLSelectElement[];
    expect([scenePicker.value, shotPicker.value]).toEqual(['S02_HALL', 'S02_SH01']);
    fireEvent.change(scenePicker, { target: { value: 'S01_DOOR' } });
    expect(screen.getByTestId('shot-S01_SH01').className).not.toContain('hidden');
  });

  it('puts each line with who says it and its acting, and hides ids from the reading', () => {
    show(direction());
    const performance = screen.getByTestId('shot-performance-S01_SH01');
    expect(performance.textContent).toContain('Ana');
    expect(performance.textContent).toContain('LINE ONE');
    expect(performance.textContent).toContain('ACTING S01_SH01');
    expect(performance.textContent).not.toMatch(/\bB1\b|C_ANA/);
  });

  it('shows a shot its own blocking, follows it into the scene view, and back', async () => {
    show(direction());
    const own = screen.getByTestId('shot-stage-S01_SH01');
    expect(await within(own).findByTestId('stage-map-S01_SH01')).toBeTruthy();
    // One map component, whichever view it is read in.
    expect(screen.getAllByTestId('stage-map-S01_SH01').every((map) => map.closest('[data-testid="shot-stage-S01_SH01"], [data-testid="stage-board"]'))).toBe(true);
    fireEvent.click(within(own).getByText(t('rc3_stage_open_scene')));
    expect(visible('staging')).toBe(true);
    const board = within(screen.getByTestId('stage-board'));
    fireEvent.click(within(board.getByTestId('stage-scrubber')).getByRole('button', { name: shotLabel(t, 'S01_SH02') }));
    fireEvent.click(tab('rc3_view_shots'));
    expect(screen.getByTestId('shot-S01_SH02').className).not.toContain('hidden'); // the same shot
  });

  it('counts what the verified checks found on the shot it is about, and it blocks no approval', async () => {
    fetchMock.mockImplementation(async (url: string) =>
      String(url).startsWith('/api/rc3-blocking')
        ? { ok: true, status: 200, json: async () => ({ ...plan, findings: [{ code: 'MOVES_WHILE_SEATED', group: 'movement', sceneId: 'S01_DOOR', shotId: 'S01_SH02', entity: 'C_ANA' }] }) }
        : { ok: false, status: 404, json: async () => ({ code: 'not_found' }), text: async () => '' }
    );
    show(direction());
    const alert = interpolate(t('rc3_stage_alerts'), { count: '1' });
    await waitFor(() => expect(screen.getByTestId('nav-scene-S01_DOOR').textContent).toContain(alert));
    expect(screen.getByTestId('nav-scene-S02_HALL').textContent).not.toContain(alert);
    expect(screen.getByTestId('direction-readiness').dataset.state).toBe('ready');
  });

  it('where the verified plan cannot be read, says so and draws no position from the stored staging', async () => {
    // Also what an older server without the route answers.
    fetchMock.mockImplementation(async () => ({ ok: false, status: 404, json: async () => ({ error: 'Not Found' }), text: async () => '' }));
    show(direction());
    const own = () => within(screen.getByTestId('shot-stage-S01_SH01')).getByTestId('stage-plan-note');
    await waitFor(() => expect(own().dataset.status).toBe('error'));
    expect(document.querySelector('[data-actor], [data-move], [data-zone]')).toBeNull();
    expect(fetchMock.mock.calls.some(([url]) => String(url).startsWith('/api/rc3-blocking'))).toBe(true);
  });

  it('says a shot without blocking has none, and shows no blocking for a direction made without it', () => {
    show(direction({ sceneGraphs: { S02_HALL: graphs.S02_HALL } as never }));
    expect(screen.getByTestId('shot-unstaged-S01_SH01').textContent).toBe(t('rc3_stage_shot_missing'));
    cleanup();
    show(direction({ sceneGraphs: undefined }));
    expect(screen.queryByRole('tab', { name: new RegExp(t('rc3_view_staging')) })).toBeNull();
    expect(screen.queryByTestId('shot-unstaged-S01_SH01')).toBeNull();
  });

  it('says in one sentence whether it can be approved, with the counts behind it', () => {
    const state = () => screen.getByTestId('direction-readiness').dataset.state;
    show(direction());
    expect(state()).toBe('ready');
    cleanup();
    show(direction({ framingWarnings: ['S01_SH01'] }));
    expect(state()).toBe('ready_warnings');
    expect(screen.getByTestId('direction-readiness').querySelector('[data-count="warning"]')?.textContent).toContain('1');
    cleanup();
    show(direction({ checkErrors: ['SHOT_TEXT_POLICY:S01_SH02'] }));
    expect(state()).toBe('needs_reason');
    const row = screen.getByTestId('review-group-blockers');
    fireEvent.click(within(row).getByRole('button', { name: shotLabel(t, 'S01_SH02') })); // goes to the shot it names
    expect(screen.getByTestId('shot-S01_SH02').className).not.toContain('hidden');
    cleanup();
    show(direction({ checkErrors: ['DUPLICATE_SHOT'] }));
    expect(state()).toBe('needs_fix');
    // The button stays: the server decides, as before.
    expect(screen.getByText(t('rc3_direction_approve'))).toBeTruthy();
  });

  it('keeps long version lists short: three buttons and a list of earlier ones', () => {
    show(...Array.from({ length: 7 }, (_, i) => direction({ id: `d${7 - i}`, jobId: `d${7 - i}` })));
    const group = screen.getByRole('group', { name: t('rc3_direction_list') });
    expect(within(group).getAllByRole('button').map((b) => b.textContent)).toEqual(['#7', '#6', '#5']);
    fireEvent.change(within(group).getByRole('combobox'), { target: { value: 'd2' } });
    expect(within(group).getByRole('button', { name: /#2/ }).getAttribute('aria-pressed')).toBe('true');
  });

  describe('the first version beside the edited one', () => {
    const edited = () =>
      direction({
        editorPass: { version: 1, outcome: 'edited', reason: null, review: [{ shot_id: 'S01_SH01', problem: 'unseen_acting', fix: 'FIX' }] },
        calls: [{ stage: 'rc3_direction_editor', s3Key: 'rc3/p/editor.json', promptVersion: 'v1', usage: null, latencyMs: 1, status: 'ok' }],
      } as unknown as Partial<Rc3Direction>);
    const record = { request: { user: { draft_direction: { shots: [shot('SH1', 'S01_DOOR', ['B1'], { composition: 'OLD COMPOSITION' }), shot('SH2', 'S01_DOOR', ['B2', 'B3'], { composition: 'COMPOSITION S01_SH02' })] } } } };

    beforeEach(() => vi.stubEnv('NEXT_PUBLIC_VIDEOS_CLOUDFRONT', 'cdn.test'));
    afterEach(() => vi.unstubAllEnvs());

    it('is read only when asked for, with a GET through the page, and shown field by field', async () => {
      fetchMock.mockImplementation(async () => ({ ok: true, status: 200, json: async () => record, text: async () => '' }));
      show(edited());
      expect(fetchMock.mock.calls.some(([url]) => String(url).includes('editor.json'))).toBe(false);
      fireEvent.click(tab('rc3_view_story'));
      fireEvent.click(within(screen.getByTestId('direction-draft-summary')).getByText(t('rc3_draft_compare')));
      await waitFor(() => expect(screen.getByTestId('direction-draft-summary').textContent).toContain(interpolate(t('rc3_draft_counts'), { changed: '2', added: '1', removed: '0', same: '0' })));
      const calls = fetchMock.mock.calls.filter(([url]) => String(url).includes('editor.json'));
      expect(calls).toHaveLength(1);
      expect(String(calls[0][0])).toMatch(/^\/api\/mithril\/s3\/proxy\?url=/);
      expect((calls[0][1] as RequestInit | undefined)?.method ?? 'GET').toBe('GET');
      const change = screen.getByTestId('shot-draft-S01_SH01');
      expect(change.textContent).toContain('OLD COMPOSITION');
      expect(change.textContent).toContain('COMPOSITION S01_SH01');
    });

    it('says so when the record cannot be read, and keeps the editor notes', async () => {
      show(edited());
      fireEvent.click(tab('rc3_view_story'));
      fireEvent.click(within(screen.getByTestId('direction-draft-summary')).getByText(t('rc3_draft_compare')));
      await waitFor(() => expect(screen.getByTestId('direction-draft-summary').textContent).toContain(t('rc3_draft_failed')));
      expect(screen.getByTestId('shot-editor-S01_SH01').textContent).toContain('FIX');
      cleanup();
      vi.stubEnv('NEXT_PUBLIC_VIDEOS_CLOUDFRONT', '');
      show(edited());
      expect(screen.getByTestId('direction-draft-summary').textContent).toContain(t('rc3_draft_unavailable'));
    });
  });

  it('sends nothing on its own: opening every view makes no request that could change anything', async () => {
    show(direction({ checkErrors: ['SHOT_BUDGET'] }));
    for (const key of ['rc3_view_staging', 'rc3_view_review', 'rc3_view_shots'] as const) fireEvent.click(tab(key));
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    for (const [, init] of fetchMock.mock.calls) expect((init as RequestInit | undefined)?.method ?? 'GET').toBe('GET');
    expect(mockApprove).not.toHaveBeenCalled();
  });
});
