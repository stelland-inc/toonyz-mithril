// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import type { Rc3Direction, Rc3Run, Rc3Storyboard } from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const mockSubscribe = vi.fn();
const mockSubscribeStoryboards = vi.fn();
const fetchMock = vi.fn();

vi.mock('../../services/firestore/rc3Runs', async () => {
  const actual = await vi.importActual<typeof import('../../services/firestore/rc3Runs')>(
    '../../services/firestore/rc3Runs'
  );
  return {
  rc3DirectionSheetChanges: actual.rc3DirectionSheetChanges,
  rc3BeatsChanged: actual.rc3BeatsChanged,
  isRc3StoryboardCurrent: actual.isRc3StoryboardCurrent,
  isRc3DirectionSheetsCurrent: actual.isRc3DirectionSheetsCurrent,
  subscribeToRc3Directions: (...args: unknown[]) => mockSubscribe(...args),
  subscribeToRc3Storyboards: (...args: unknown[]) => mockSubscribeStoryboards(...args),
  markRc3DirectionApproved: vi.fn(),
  isRc3DirectionCurrent: (d: Rc3Direction, r: Rc3Run) =>
    !r.views?.scriptDigest || !d.scriptDigest || d.scriptDigest === r.views.scriptDigest,
  isRc3DirectionApproved: (d: Rc3Direction) =>
    Boolean(d.approval && d.directionDigest && d.approval.directionDigest === d.directionDigest),
  isRc3DirectionApprovedEarlier: (d: Rc3Direction) =>
    Boolean(d.approval && !(d.directionDigest && d.approval.directionDigest === d.directionDigest)),
  };
});
vi.mock('../hooks/useRc3SheetDocs', () => ({
  useRc3SheetDocs: () => ({ props: [], backgrounds: [], loaded: false }),
}));
vi.mock('../hooks/useRc3DirectionOrchestrator', () => ({
  useRc3DirectionOrchestrator: () => ({
    submitJob: vi.fn(),
    cancelJob: vi.fn(),
    pendingCompletedUpdates: [],
    clearPendingUpdates: vi.fn(),
  }),
}));
vi.mock('./StoryboardSection', () => ({ StoryboardSection: () => null }));
vi.mock('@/lib/rc3/useRc3Config', () => ({ useRc3Config: () => null }));

import { DirectionSection } from './DirectionSection';

// The length suggestion makes its own read; it is tested on its own (DurationAdviceNote.test.tsx).
vi.mock('./DurationAdviceNote', () => ({ DurationAdviceNote: () => null }));

const run = {
  id: 'run-1',
  views: { scriptDigest: 'sd' },
  script: { scenes: [{ scene_id: 'SC1', beats: [{ beat_id: 'B1', text: 'FIRST BEAT' }] }] },
} as unknown as Rc3Run;

const shot = {
  shot_id: 'SH1',
  scene_id: 'SC1',
  primary_beat_ids: ['B1'],
  purpose: 'PURPOSE TEXT',
  entry_state: 'ENTRY',
  exit_state: 'EXIT',
  camera_movement: 'locked',
  focus: 'FOCUS TEXT',
  composition: 'COMPOSITION TEXT',
  acting: [{ actor_ref: 'P1', beat_id: 'B1', instruction: 'ACTING TEXT' }],
  audio_intent: 'AUDIO TEXT',
  asset_ids: ['CHAR:P1'],
};

const asset = (id: string, kind: string) => ({
  asset_id: id,
  entity_ref: id,
  state_ref: id,
  kind,
  description: '',
  design_origin: 'test_design',
  source_refs: [],
});

const direction = (extra: Partial<Rc3Direction> = {}) =>
  ({
    id: 'dir-1',
    runId: 'run-1',
    status: 'ready',
    scriptDigest: 'sd',
    model: null,
    assets: [asset('CHAR:P1', 'character'), asset('BG:L1', 'background')],
    assetSources: {
      'CHAR:P1': { sheetType: 'prop', docId: 'd1', name: 'Narin', imageRef: 'https://cdn/p1.png' },
      'BG:L1': { sheetType: 'background', docId: 'b1', name: 'Alley', imageRef: 'https://cdn/a.png' },
    },
    unused: [],
    unlinked: [],
    missing: { characters: [], locations: [] },
    direction: { shots: [shot] },
    issues: [],
    checkErrors: [],
    directionDigest: 'dd',
    approval: null,
    modelDirection: null,
    edited: false,
    edits: [],
    calls: [],
    error: null,
    jobId: 'dir-1',
    createdBy: 'u1',
    createdAt: null,
    ...extra,
  }) as Rc3Direction;

const show = (d: Rc3Direction, storyboards: Array<Partial<Rc3Storyboard>> = []) => {
  mockSubscribe.mockImplementation((_p: string, _r: string, cb: (x: Rc3Direction[]) => void) => {
    cb([d]);
    return () => {};
  });
  mockSubscribeStoryboards.mockImplementation(
    (_p: string, _r: string, _d: string, cb: (x: Rc3Storyboard[]) => void) => {
      cb(storyboards as Rc3Storyboard[]);
      return () => {};
    }
  );
};

const renderSection = () =>
  render(
    <LanguageProvider>
      <DirectionSection projectId="p1" run={run} approver={{ id: 'u1', name: 'PD' }} />
    </LanguageProvider>
  );

const reply = (ok: boolean, status: number, data: unknown) =>
  fetchMock.mockResolvedValue({ ok, status, json: async () => data });
const sent = () => JSON.parse(fetchMock.mock.calls[0][1].body);
const openEditor = () => fireEvent.click(screen.getByText(t('rc3_direction_edit_button')));

beforeEach(() => {
  mockSubscribe.mockReset();
  mockSubscribeStoryboards.mockReset();
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(cleanup);

describe('DirectionShotEditor via DirectionSection (#996)', () => {
  it('save sends baseDigest and only the changed fields, plus the reason', async () => {
    show(direction());
    reply(true, 200, { directionDigest: 'dd2', editsAppended: 1 });
    renderSection();
    openEditor();

    fireEvent.change(screen.getByLabelText(t('rc3_direction_shot_focus')), { target: { value: 'NEW FOCUS' } });
    fireEvent.change(screen.getByLabelText(t('rc3_direction_edit_reason')), { target: { value: 'fix' } });
    fireEvent.click(screen.getByText(t('rc3_direction_edit_save')));

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(fetchMock.mock.calls[0][0]).toBe('/api/rc3-direction/orchestrator/edit');
    expect(sent()).toEqual({
      projectId: 'p1',
      runId: 'run-1',
      directionId: 'dir-1',
      baseDigest: 'dd',
      shotId: 'SH1',
      fields: { focus: 'NEW FOCUS' },
      reason: 'fix',
    });
  });

  it('an acting instruction edit sends the whole list with refs untouched; refs are read-only', async () => {
    show(direction());
    reply(true, 200, { directionDigest: 'dd2' });
    renderSection();
    openEditor();

    const label = t('rc3_direction_edit_acting_for').replace('{actor}', 'P1').replace('{beat}', 'B1');
    fireEvent.change(screen.getByLabelText(label), { target: { value: 'NEW ACTING' } });
    fireEvent.click(screen.getByText(t('rc3_direction_edit_save')));

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(sent().fields).toEqual({
      acting: [{ beat_id: 'B1', actor_ref: 'P1', instruction: 'NEW ACTING' }],
    });
  });

  it('locked fields are not editable: only the seven text fields and acting have inputs', () => {
    show(direction());
    renderSection();
    openEditor();

    expect(screen.getAllByRole('textbox')).toHaveLength(7 + 1 + 1); // 7 text + 1 acting + reason
    const editor = within(screen.getByTestId('shot-SH1'));
    expect(editor.queryByDisplayValue('SH1')).toBeNull();
    expect(editor.queryByDisplayValue('SC1')).toBeNull();
  });

  it('the picker marks auto-linked sheets and Use auto-link restores them', async () => {
    const model = { shots: [{ ...shot, asset_ids: ['CHAR:P1', 'BG:L1'] }] };
    show(direction({ modelDirection: model, edited: true }));
    reply(true, 200, { directionDigest: 'dd2' });
    renderSection();
    openEditor();

    expect(screen.getAllByText(t('rc3_direction_edit_assets_auto'))).toHaveLength(2);
    const alley = screen.getByLabelText('Alley') as HTMLInputElement;
    expect(alley.checked).toBe(false);

    fireEvent.click(screen.getByText(t('rc3_direction_edit_assets_use_auto')));
    expect((screen.getByLabelText('Alley') as HTMLInputElement).checked).toBe(true);

    fireEvent.click(screen.getByText(t('rc3_direction_edit_save')));
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(sent().fields).toEqual({ asset_ids: ['CHAR:P1', 'BG:L1'] });
  });

  it('shows the check codes on the shot after a 422', async () => {
    show(direction());
    reply(false, 422, { error: 'x', code: 'empty_text', errors: [] });
    renderSection();
    openEditor();

    fireEvent.change(screen.getByLabelText(t('rc3_direction_shot_purpose')), { target: { value: ' ' } });
    fireEvent.click(screen.getByText(t('rc3_direction_edit_save')));

    expect(await screen.findByText(t('rc3_direction_edit_error_empty_text'))).toBeTruthy();
  });

  it('a 409 direction_changed shows the reload notice', async () => {
    show(direction());
    reply(false, 409, { error: 'x', code: 'direction_changed', errors: [] });
    renderSection();
    openEditor();

    fireEvent.change(screen.getByLabelText(t('rc3_direction_shot_focus')), { target: { value: 'Z' } });
    fireEvent.click(screen.getByText(t('rc3_direction_edit_save')));

    expect(await screen.findByText(t('rc3_direction_edit_conflict'))).toBeTruthy();
  });

  it('shows the edited badge, the original and Reset shot only when the shot differs from the model copy', () => {
    const model = { shots: [{ ...shot, focus: 'ORIGINAL FOCUS' }] };
    show(direction({ modelDirection: model, edited: true }));
    renderSection();

    expect(screen.getByText(t('rc3_direction_edit_badge'))).toBeTruthy();
    expect(screen.getByText(t('rc3_direction_edit_reset_shot'))).toBeTruthy();
    fireEvent.click(screen.getByText(t('rc3_direction_edit_original')));
    expect(screen.getByText(/ORIGINAL FOCUS/)).toBeTruthy();
  });

  it('no badge, original or Reset shot on an unedited shot', () => {
    show(direction({ modelDirection: { shots: [shot] }, edited: true }));
    renderSection();

    expect(screen.queryByText(t('rc3_direction_edit_badge'))).toBeNull();
    expect(screen.queryByText(t('rc3_direction_edit_original'))).toBeNull();
    expect(screen.queryByText(t('rc3_direction_edit_reset_shot'))).toBeNull();
  });

  it('Reset shot sends reset=shot', async () => {
    const model = { shots: [{ ...shot, focus: 'ORIGINAL FOCUS' }] };
    show(direction({ modelDirection: model, edited: true }));
    reply(true, 200, { directionDigest: 'dd3' });
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_direction_edit_reset_shot')));

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(sent()).toMatchObject({ shotId: 'SH1', reset: 'shot' });
  });

  it('Reset whole direction needs a confirmation before it sends reset=all', async () => {
    show(direction({ modelDirection: { shots: [shot] }, edited: true }));
    reply(true, 200, { directionDigest: 'dd3' });
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_direction_edit_reset_all')));
    expect(fetchMock).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText(t('rc3_direction_edit_reset_all_yes')));

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(sent()).toMatchObject({ reset: 'all' });
    expect(sent()).not.toHaveProperty('shotId');
  });

  it('renders the edit log newest first', () => {
    const edit = (shotId: string, newDigest: string) => ({
      kind: 'edit',
      shotId,
      field: 'focus',
      actingKey: null,
      before: 'a',
      after: 'b',
      baseDigest: 'x',
      newDigest,
      by: { id: 'u', name: 'Kim' },
      at: null,
    });
    show(direction({ edited: true, edits: [edit('SH1', 'n1'), edit('SH2', 'n2')] as never }));
    renderSection();

    const items = screen.getAllByText(/Kim/).map((el) => el.textContent ?? '');
    expect(items[0]).toContain('SH2');
    expect(items[1]).toContain('SH1');
  });

  it.each([
    ['not ready', { status: 'review' as const }],
    ['failing checks', { checkErrors: ['SCHEMA:x'] }],
    ['stale against the script', { scriptDigest: 'old' }],
  ])('has no editor when the direction is %s', (_name, extra) => {
    show(direction(extra));
    renderSection();
    expect(screen.queryByText(t('rc3_direction_edit_button'))).toBeNull();
  });

  it('has no editor while a storyboard is running on the direction', () => {
    show(direction(), [{ id: 'sb1', status: 'running' }]);
    renderSection();
    expect(screen.queryByText(t('rc3_direction_edit_button'))).toBeNull();
  });

  it('tells the PD to approve again when an earlier version was approved', () => {
    show(
      direction({
        approval: { directionDigest: 'old', approvedBy: { id: 'u', name: 'PD' }, approvedAt: null as never },
      })
    );
    renderSection();
    expect(screen.getByText(t('rc3_direction_edit_approve_again'))).toBeTruthy();
  });

  it('does not show approve-again with no approval or a matching one', () => {
    show(direction());
    renderSection();
    expect(screen.queryByText(t('rc3_direction_edit_approve_again'))).toBeNull();
  });
});
