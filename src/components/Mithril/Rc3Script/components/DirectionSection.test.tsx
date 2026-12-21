// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3Direction, Rc3Run } from '../../services/firestore/types';
import { shotLabel } from '../utils/shotLabels';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

// B-3: the server's switches (place sets); null keeps every other test as it was.
const mockConfig: { value: Record<string, unknown> | null } = { value: null };
vi.mock('@/lib/rc3/useRc3Config', async () => {
  const actual = await vi.importActual<typeof import('@/lib/rc3/useRc3Config')>('@/lib/rc3/useRc3Config');
  return { ...actual, useRc3Config: () => mockConfig.value };
});

const mockSubscribe = vi.fn();
const mockSubscribeStoryboards = vi.fn();
const mockMarkApproved = vi.fn();
const mockSubmitJob = vi.fn();
const mockCancelJob = vi.fn();
const fetchMock = vi.fn();

vi.mock('../../services/firestore/rc3Runs', async () => {
  const actual = await vi.importActual<typeof import('../../services/firestore/rc3Runs')>(
    '../../services/firestore/rc3Runs'
  );
  return {
  Rc3ApprovalError: actual.Rc3ApprovalError,
  rc3DirectionSheetChanges: actual.rc3DirectionSheetChanges,
  rc3BeatsChanged: actual.rc3BeatsChanged,
  isRc3StoryboardCurrent: actual.isRc3StoryboardCurrent,
  rc3MissingSheets: actual.rc3MissingSheets,
  rc3UnlinkedBackgrounds: actual.rc3UnlinkedBackgrounds,
  isRc3DirectionSheetsCurrent: actual.isRc3DirectionSheetsCurrent,
  subscribeToRc3Directions: (...args: unknown[]) => mockSubscribe(...args),
  subscribeToRc3Storyboards: (...args: unknown[]) => mockSubscribeStoryboards(...args),
  isRc3DirectionApprovedEarlier: (d: Rc3Direction) =>
    Boolean(d.approval && !(d.directionDigest && d.approval.directionDigest === d.directionDigest)),
  markRc3DirectionApproved: (...args: unknown[]) => mockMarkApproved(...args),
  isRc3DirectionCurrent: (d: Rc3Direction, r: Rc3Run) =>
    !r.views?.scriptDigest || !d.scriptDigest || d.scriptDigest === r.views.scriptDigest,
  isRc3DirectionApproved: (d: Rc3Direction) =>
    Boolean(d.approval && d.directionDigest && d.approval.directionDigest === d.directionDigest),
  };
});
let sheetDocs: {
  props: unknown[];
  backgrounds: unknown[];
  loaded: boolean;
  /** Step 3 M0 (S3-007): what useRc3SheetDocs adds when the server's Step 3 switch is on. */
  pinImage?: true;
} = { props: [], backgrounds: [], loaded: false };
vi.mock('../hooks/useRc3SheetDocs', () => ({ useRc3SheetDocs: () => sheetDocs }));
vi.mock('../hooks/useRc3DirectionOrchestrator', () => ({
  useRc3DirectionOrchestrator: () => ({
    submitJob: mockSubmitJob,
    cancelJob: mockCancelJob,
    pendingCompletedUpdates: [],
    clearPendingUpdates: vi.fn(),
  }),
}));

vi.mock('./StoryboardSection', () => ({
  StoryboardSection: (props: { projectId: string; direction: Rc3Direction; approver: unknown }) => (
    <div data-testid="storyboard-section">{`${props.projectId}:${props.direction.id}`}</div>
  ),
}));

import { DirectionSection } from './DirectionSection';
import { DirectionEditErrors, type Rc3DirectionEditApi } from './DirectionShotEditor';
import { Rc3ApprovalError } from '../../services/firestore/rc3Runs';

// The length suggestion makes its own read; it is tested on its own (DurationAdviceNote.test.tsx).
vi.mock('./DurationAdviceNote', () => ({ DurationAdviceNote: () => null }));

const run = {
  id: 'run-1',
  script: {
    scenes: [
      {
        scene_id: 'SC1',
        location_ref: 'L1',
        beats: [
          { beat_id: 'B1', text: 'FIRST BEAT TEXT' },
          { beat_id: 'B2', text: 'SECOND BEAT TEXT' },
        ],
      },
    ],
  },
} as unknown as Rc3Run;

const shot = {
  shot_id: 'SH1',
  scene_id: 'SC1',
  primary_beat_ids: ['B1', 'B2'],
  purpose: 'PURPOSE TEXT',
  entry_state: 'ENTRY',
  exit_state: 'EXIT',
  camera_movement: 'locked',
  focus: 'FOCUS TEXT',
  composition: 'COMPOSITION TEXT',
  acting: [{ actor_ref: 'P1', beat_id: 'B2', instruction: 'ACTING TEXT' }],
  audio_intent: 'AUDIO TEXT',
  asset_ids: ['CHAR:P1', 'BG:L1'],
};

const direction = (extra: Partial<Rc3Direction> = {}) =>
  ({
    id: 'dir-12345678',
    runId: 'run-1',
    status: 'ready',
    scriptDigest: 'sd',
    model: { provider: 'gemini', model: 'm1' },
    assets: [],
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
    calls: [],
    error: null,
    jobId: 'dir-12345678',
    createdBy: 'u1',
    createdAt: null,
    ...extra,
  }) as Rc3Direction;

const showDirections = (directions: Rc3Direction[]) =>
  mockSubscribe.mockImplementation((_p: string, _r: string, cb: (d: Rc3Direction[]) => void) => {
    cb(directions);
    return () => {};
  });

const renderSection = (approver: { id: string; name: string } | null = { id: 'u1', name: 'PD Kim' }) =>
  render(
    <LanguageProvider>
      <DirectionSection projectId="p1" run={run} approver={approver} />
    </LanguageProvider>
  );

beforeEach(() => {
  mockSubscribe.mockReset();
  mockSubscribeStoryboards.mockReset().mockImplementation(() => () => {});
  mockMarkApproved.mockReset().mockResolvedValue(undefined);
  mockSubmitJob.mockReset();
  mockCancelJob.mockReset();
  fetchMock.mockReset().mockResolvedValue({ ok: true, status: 200, json: async () => ({ jobId: 'sb1' }) });
  vi.stubGlobal('fetch', fetchMock);
  sheetDocs = { props: [], backgrounds: [], loaded: false };
  showDirections([]);
});
afterEach(cleanup);

describe('DirectionSection', () => {
  it('subscribes to the directions of the run and shows the empty state with a Run button', () => {
    renderSection();
    expect(mockSubscribe).toHaveBeenCalledWith('p1', 'run-1', expect.any(Function), expect.any(Function));
    expect(screen.getByText(t('rc3_direction_none'))).toBeTruthy();
    expect((screen.getByText(t('rc3_direction_run')).closest('button') as HTMLButtonElement).disabled).toBe(false);
  });

  it('says it is still reading, keeps the paid button off and asks for no sheets until the directions are answered', () => {
    let read: (d: Rc3Direction[], answered?: boolean) => void = () => {};
    mockSubscribe.mockImplementation((_p: string, _r: string, cb: typeof read) => {
      read = cb;
      return () => {};
    });
    renderSection();
    const button = screen.getByText(t('rc3_direction_run')).closest('button') as HTMLButtonElement;
    const stillReading = () => {
      expect(screen.getByRole('status').textContent).toBe(t('rc3_direction_loading'));
      expect(screen.queryByText(t('rc3_direction_none'))).toBeNull();
      expect(button.disabled).toBe(true);
    };
    stillReading();
    fireEvent.click(button);
    expect(mockSubmitJob).not.toHaveBeenCalled();
    act(() => read([], false)); // Firestore's own empty list after 10 s without an answer
    stillReading();

    act(() => read([], true));
    expect(screen.getByText(t('rc3_direction_none'))).toBeTruthy();
    expect(screen.queryByTestId('read-state')).toBeNull();
    expect(button.disabled).toBe(false);

    act(() => read([direction()], true));
    expect(screen.queryByText(t('rc3_direction_none'))).toBeNull();
    expect(button.disabled).toBe(false);
  });

  it('says the directions cannot be read, with the paid button off', () => {
    mockSubscribe.mockImplementation((_p: string, _r: string, _cb: unknown, onError: (e: Error) => void) => {
      onError(new Error('denied'));
      return () => {};
    });
    renderSection();
    expect(screen.getByRole('alert').textContent).toBe(t('rc3_read_failed'));
    expect(screen.queryByText(t('rc3_direction_none'))).toBeNull();
    expect((screen.getByText(t('rc3_direction_run')).closest('button') as HTMLButtonElement).disabled).toBe(true);
  });

  it('Run submits a direction job and selects the new one', async () => {
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'dir-new' });
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_direction_run')));

    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
  });

  it('after Run, the new direction arriving later is shown, and each tab selects its own (comparison-run report)', async () => {
    let emit: (d: Rc3Direction[]) => void = () => {};
    mockSubscribe.mockImplementation((_p: string, _r: string, cb: (d: Rc3Direction[]) => void) => {
      emit = cb;
      cb([direction({ id: 'dir-1', jobId: 'dir-1' })]);
      return () => {};
    });
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'dir-2' });
    renderSection();
    const second = direction({
      id: 'dir-2', jobId: 'dir-2', direction: { shots: [{ ...shot, shot_id: 'SH2' }] } as Rc3Direction['direction'],
    });

    fireEvent.click(screen.getByText(t('rc3_direction_run')));
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    // Newest first, as the subscription delivers them; tabs are numbered oldest first (audit UX-09).
    act(() => emit([second, direction({ id: 'dir-1', jobId: 'dir-1' })]));
    await waitFor(() => expect(screen.getByTestId('shot-SH2')).toBeTruthy());

    fireEvent.click(screen.getByText('#1'));
    expect(screen.getByTestId('shot-SH1')).toBeTruthy();
    fireEvent.click(screen.getByText('#2'));
    expect(screen.getByTestId('shot-SH2')).toBeTruthy();
  });

  it('shows the submit error from the proxy', async () => {
    mockSubmitJob.mockResolvedValue({ success: false, error: 'script not approved' });
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_direction_run')));

    await waitFor(() => expect(screen.getByText('script not approved')).toBeTruthy());
  });

  it('renders each shot with its beats, fields, acting and linked sheet names', () => {
    showDirections([direction()]);
    renderSection();

    const card = screen.getByTestId('shot-SH1');
    expect(card.textContent).toContain('FIRST BEAT TEXT');
    expect(card.textContent).toContain('SECOND BEAT TEXT');
    expect(card.textContent).toContain('PURPOSE TEXT');
    expect(card.textContent).toContain('ENTRY → EXIT');
    expect(card.textContent).toContain('locked');
    expect(card.textContent).toContain('FOCUS TEXT');
    expect(card.textContent).toContain('COMPOSITION TEXT');
    expect(card.textContent).toContain('ACTING TEXT');
    expect(card.textContent).toContain('AUDIO TEXT');
    expect(card.textContent).toContain('Narin');
    expect(card.textContent).toContain('Alley');
    expect(card.querySelectorAll('img')).toHaveLength(2);
    expect(screen.getByText(t('rc3_direction_check_clean'))).toBeTruthy();
  });

  it('notes a shot whose beats changed and Keep posts reset=keep for it (#1027 S3)', async () => {
    // B2's pinned text matches the run; B1's does not.
    showDirections([direction({ shotBeats: { SH1: 'B1\t\told text\nB2\t\tSECOND BEAT TEXT' } })]);
    renderSection();

    expect(screen.getByTestId('beats-changed-SH1').textContent).toContain(t('rc3_direction_beats_changed'));
    fireEvent.click(screen.getByTestId('direction-keep-SH1'));

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-direction/orchestrator/edit');
    expect(JSON.parse(init.body)).toMatchObject({ shotId: 'SH1', reset: 'keep' });
  });

  it('shows no beat note for a direction without shotBeats or with matching beats', () => {
    showDirections([direction()]);
    const { unmount } = renderSection();
    expect(screen.queryByTestId('beats-changed-SH1')).toBeNull();
    unmount();
  });

  it('shows a shot with no linked assets as such', () => {
    showDirections([direction({ direction: { shots: [{ ...shot, asset_ids: [] }] } })]);
    renderSection();
    expect(screen.getByText(t('rc3_direction_shot_no_assets'))).toBeTruthy();
  });

  it('lists check errors instead of the clean line', () => {
    showDirections([direction({ checkErrors: ['BEAT_COVERAGE_OR_ORDER'] })]);
    renderSection();
    const group = screen.getByTestId('review-group-blockers');
    for (const key of ['rc3_review_beats_title', 'rc3_review_beats_why', 'rc3_review_beats_action'] as const) expect(group.textContent).toContain(t(key));
    // The code is kept for support, folded.
    expect(within(group).getByText('BEAT_COVERAGE_OR_ORDER').closest('details')?.open).toBe(false);
    expect(screen.queryByText(t('rc3_direction_check_clean'))).toBeNull();
  });

  it('warns about shots that still describe a cut, and says nothing without warnings', () => {
    showDirections([direction({ framingWarnings: ['S04_SH01', 'S04_SH02'] })]);
    renderSection();
    expect(screen.getByTestId('direction-framing-warning').textContent).toBe(
      interpolate(t('rc3_direction_framing_warning'), { shots: `${shotLabel(t, 'S04_SH01')}, ${shotLabel(t, 'S04_SH02')}` })
    );
    cleanup();
    showDirections([direction()]);
    renderSection();
    expect(screen.queryByTestId('direction-framing-warning')).toBeNull();
  });

  it('warns when the shot count is outside the target budget, and only then (batch 2)', () => {
    const budget = { targetSec: 60, low: 10, high: 14, shots: 28, over: true, under: false };
    showDirections([direction({ shotBudget: budget })]);
    renderSection();
    expect(screen.getByTestId('direction-shot-budget').textContent).toBe(
      interpolate(t('rc3_direction_shot_budget_over'), { shots: 28, target: 60, low: 10, high: 14 })
    );
    cleanup();
    showDirections([direction({ shotBudget: { ...budget, shots: 6, over: false, under: true } })]);
    renderSection();
    expect(screen.getByTestId('direction-shot-budget').textContent).toBe(
      interpolate(t('rc3_direction_shot_budget_under'), { shots: 6, target: 60, low: 10, high: 14 })
    );
    cleanup();
    showDirections([direction({ shotBudget: { ...budget, shots: 12, over: false } })]);
    renderSection();
    expect(screen.queryByTestId('direction-shot-budget')).toBeNull();
  });

  it('lists script entities with no sheet, unused and unlinked backgrounds', () => {
    showDirections([
      direction({
        missing: { characters: ['P9'], locations: ['L7'] },
        unused: [{ docId: 'b2', name: 'Old Alley', locationId: 'L1' }],
        unlinked: [{ docId: 'b3', name: 'Roof' }],
      }),
    ]);
    renderSection();

    expect(screen.getByText('P9')).toBeTruthy();
    expect(screen.getByText('L7')).toBeTruthy();
    expect(screen.getByText('Old Alley')).toBeTruthy();
    expect(screen.getByText('Roof')).toBeTruthy();
  });

  it('Approve writes the direction digest with the session user', async () => {
    showDirections([direction()]);
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_direction_approve')));

    await waitFor(() => expect(mockMarkApproved).toHaveBeenCalledTimes(1));
    expect(mockMarkApproved).toHaveBeenCalledWith('p1', 'run-1', 'dir-12345678', 'dd', {
      id: 'u1',
      name: 'PD Kim',
    });
  });

  it('lists items with no sheet, and renders a direction without missing.items as before', () => {
    showDirections([direction({ missing: { characters: [], locations: [], items: ['I_ORB'] } })]);
    renderSection();
    // The name is read; the id is only on hover.
    expect(screen.getByText('Orb').getAttribute('title')).toBe('I_ORB');
    expect(screen.queryByText('I_ORB')).toBeNull();
    cleanup();

    showDirections([direction({ missing: { characters: [], locations: [] } })]);
    renderSection();
    expect(screen.queryByText('Orb')).toBeNull();
  });

  it('shows the approve error and keeps the button when saving fails', async () => {
    mockMarkApproved.mockRejectedValue(new Error('denied'));
    vi.spyOn(console, 'error').mockImplementation(() => {});
    showDirections([direction()]);
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_direction_approve')));

    await waitFor(() => expect(screen.getByText(t('rc3_direction_approve_failed'))).toBeTruthy());
    expect(screen.getByText(t('rc3_direction_approve'))).toBeTruthy();
  });

  describe('S3-007 R-M1: the server refuses an approval whose sheets changed', () => {
    // The story names the sheets; the refusal shows those names, never `CHAR:P1` or `P1`.
    // eslint-disable-next-line mithril/no-raw-hangul -- story names the test reads back, not UI copy
    const [NARIN, ALLEY] = ['나린', '골목'];
    const storyRun = {
      ...run,
      storyPack: { entities: [{ entity_id: 'P1', display_name: NARIN }], locations: [{ location_id: 'L1', display_name: ALLEY }] },
    } as unknown as Rc3Run;
    const renderStory = () =>
      render(
        <LanguageProvider>
          <DirectionSection projectId="p1" run={storyRun} approver={{ id: 'u1', name: 'PD Kim' }} />
        </LanguageProvider>
      );
    afterEach(() => localStorage.clear());

    for (const lang of ['ko', 'en'] as const) {
      it(`says which sheets changed by name (${lang}), starts no storyboard and keeps the button`, async () => {
        if (lang === 'en') localStorage.setItem('language_override', 'en');
        const tr = (key: Parameters<typeof translate>[0]) => translate(key, lang);
        mockMarkApproved.mockRejectedValue(
          new Rc3ApprovalError('A sheet changed after this direction was made: CHAR:P1, BG:L1', 'sheets_changed', [], {}, ['CHAR:P1', 'BG:L1'])
        );
        vi.spyOn(console, 'error').mockImplementation(() => {});
        showDirections([direction()]);
        renderStory();
        fireEvent.click(screen.getByText(tr('rc3_direction_approve')));
        const expected = interpolate(tr('rc3_direction_approve_sheets_changed'), { sheets: `${NARIN}, ${ALLEY}` });
        const line = await screen.findByText(expected);
        expect(line.textContent).not.toMatch(/CHAR:|BG:|\bP1\b|\bL1\b/);
        expect(fetchMock).not.toHaveBeenCalled();
        expect(screen.getByText(tr('rc3_direction_approve'))).toBeTruthy();
      });
    }

    it('a refusal without sheet names still says what happened, with no ids (review finding B3)', async () => {
      mockMarkApproved.mockRejectedValue(new Rc3ApprovalError('A sheet changed after this direction was made: CHAR:P1', 'sheets_changed', [], {}, []));
      vi.spyOn(console, 'error').mockImplementation(() => {});
      showDirections([direction()]);
      renderStory();
      fireEvent.click(screen.getByText(t('rc3_direction_approve')));
      const line = await screen.findByText(t('rc3_direction_approve_sheets_changed_unnamed'));
      expect(line.textContent).not.toMatch(/CHAR:|\bP1\b/);
    });

    it('says the sheets could not be checked, in the PD\'s language', async () => {
      mockMarkApproved.mockRejectedValue(new Rc3ApprovalError('The design sheets could not be checked', 'sheets_unreadable', [], {}));
      vi.spyOn(console, 'error').mockImplementation(() => {});
      showDirections([direction()]);
      renderStory();
      fireEvent.click(screen.getByText(t('rc3_direction_approve')));
      await screen.findByText(t('rc3_direction_approve_sheets_unreadable'));
      expect(fetchMock).not.toHaveBeenCalled();
    });

    it("shows any other refusal in the PD's words, not the server's sentence (Step 4 fix B2)", async () => {
      mockMarkApproved.mockRejectedValue(new Rc3ApprovalError('The direction changed since it was loaded', 'direction_changed', [], {}));
      vi.spyOn(console, 'error').mockImplementation(() => {});
      showDirections([direction()]);
      renderStory();
      fireEvent.click(screen.getByText(t('rc3_direction_approve')));
      await screen.findByText(t('rc3_direction_approve_direction_changed'));
      expect(screen.queryByText('The direction changed since it was loaded')).toBeNull();
    });
  });

  describe('approval starts nothing paid (handoff 4.9; was auto-start #1023)', () => {
    it('approves and sends no storyboard request: the storyboard starts from its own step', async () => {
      showDirections([direction()]);
      renderSection();
      fireEvent.click(screen.getByText(t('rc3_direction_approve')));
      await waitFor(() => expect(mockMarkApproved).toHaveBeenCalledTimes(1));
      expect(fetchMock).not.toHaveBeenCalled();
    });

    it('starts nothing when the approval is not saved', async () => {
      mockMarkApproved.mockRejectedValue(new Error('denied'));
      vi.spyOn(console, 'error').mockImplementation(() => {});
      showDirections([direction()]);
      renderSection();
      fireEvent.click(screen.getByText(t('rc3_direction_approve')));
      await screen.findByText(t('rc3_direction_approve_failed'));
      expect(fetchMock).not.toHaveBeenCalled();
    });

    it('starts nothing when there is no approver', async () => {
      showDirections([direction()]);
      renderSection(null);
      fireEvent.click(screen.getByText(t('rc3_direction_approve')));
      await waitFor(() => expect(mockMarkApproved).not.toHaveBeenCalled());
      expect(fetchMock).not.toHaveBeenCalled();
    });

    it('says who approved the script when this direction was auto-started', () => {
      showDirections([
        direction({
          autoStart: { trigger: 'script_approval', approvedBy: { id: 'u2', name: 'PD Lee' }, approvedAt: null },
        }),
      ]);
      renderSection();
      expect(screen.getByText(translate('rc3_auto_started_by', 'ko').replace('{name}', 'PD Lee'))).toBeTruthy();
    });

    it('shows no such line for a manual direction', () => {
      showDirections([direction()]);
      renderSection();
      expect(screen.queryByText(translate('rc3_auto_started_by', 'ko').replace('{name}', ''), { exact: false })).toBeNull();
    });
  });

  it('hides Approve and shows the approver once approved', () => {
    showDirections([
      direction({
        approval: {
          directionDigest: 'dd',
          approvedBy: { id: 'u1', name: 'PD Kim' },
          approvedAt: { toDate: () => new Date('2026-10-29T10:00:00Z') } as never,
        },
      }),
    ]);
    renderSection();

    expect(screen.queryByText(t('rc3_direction_approve'))).toBeNull();
    expect(screen.getByText(/PD Kim/)).toBeTruthy();
  });

  describe('which version is approved (#1104)', () => {
    const at = (ms: number) => ({ toMillis: () => ms, toDate: () => new Date(ms) }) as never;
    const edit = (base: string, next: string, ms: number) =>
      ({ kind: 'edit', shotId: 'SH1', field: 'purpose', actingKey: null, before: 'a', after: 'b', baseDigest: base, newDigest: next, at: at(ms), by: { id: 'u1', name: 'PD Kim' } }) as never;
    const approvedBy = (digest: string, ms: number) => ({
      directionDigest: digest,
      approvedBy: { id: 'u1', name: 'PD Kim' },
      approvedAt: at(ms),
    });

    it('R11: names the approved and current versions after edits', () => {
      showDirections([
        direction({ directionDigest: 'd3', edits: [edit('d1', 'd2', 200), edit('d2', 'd3', 300)], approval: approvedBy('d1', 100) }),
      ]);
      renderSection();
      expect(screen.getByTestId('direction-version').textContent).toBe('v3');
      const box = screen.getByTestId('direction-approved-earlier');
      expect(box.textContent).toContain('v1');
      expect(box.textContent).toContain('v3');
      expect(box.textContent).toContain('PD Kim');
      expect(box.textContent).toContain(t('rc3_direction_approve_to_use'));
      expect(screen.queryByText(t('rc3_direction_edit_approve_again'))).toBeNull();
    });

    it('R11: an approved, never edited direction is v1 approved', () => {
      showDirections([direction({ directionDigest: 'd1', approval: approvedBy('d1', 100) })]);
      renderSection();
      expect(screen.getByTestId('direction-version').textContent).toBe('v1');
      expect(screen.getByText(/v1/, { selector: 'span' })).toBeTruthy();
    });

    it('R11: a broken log shows no numbers, today\'s sentence and the approver', () => {
      showDirections([
        direction({ directionDigest: 'd3', edits: [edit('d1', 'd2', 150), edit('x', 'd3', 200)], approval: approvedBy('d1', 100) }),
      ]);
      renderSection();
      expect(screen.queryByTestId('direction-version')).toBeNull();
      expect(screen.getByText(t('rc3_direction_edit_approve_again'))).toBeTruthy();
      const byLine = t('rc3_direction_approved_by').replace('{name}', 'PD Kim').split(' {time}')[0];
      expect(screen.getByText((text) => text.startsWith(byLine))).toBeTruthy();
    });

    it('R15: the version button marks approved, approved earlier and never approved', () => {
      showDirections([
        direction({ id: 'dir-c', directionDigest: 'c1' }),
        direction({ id: 'dir-b', directionDigest: 'd3', edits: [edit('d1', 'd2', 200), edit('d2', 'd3', 300)], approval: approvedBy('d1', 100) }),
        direction({ id: 'dir-a', directionDigest: 'a1', approval: approvedBy('a1', 100) }),
      ]);
      renderSection();
      const [never, earlier, approved] = screen.getAllByRole('button', { pressed: undefined }).filter((b) => b.hasAttribute('aria-pressed'));
      expect(within(never).queryByRole('img')).toBeNull();
      const hint = t('rc3_version_list_approved_earlier').replace('{approved}', '1').replace('{current}', '3');
      expect(within(earlier).getByRole('img', { name: hint })).toBeTruthy();
      expect(within(approved).getByRole('img', { name: t('rc3_frame_history_approved') })).toBeTruthy();
    });
  });

  it('a stale approval does not count: Approve shows again', () => {
    showDirections([
      direction({
        approval: {
          directionDigest: 'old',
          approvedBy: { id: 'u1', name: 'PD Kim' },
          approvedAt: { toDate: () => new Date() } as never,
        },
      }),
    ]);
    renderSection();
    expect(screen.getByText(t('rc3_direction_approve'))).toBeTruthy();
  });

  it('a review direction shows its issues and shots but offers no Approve', () => {
    showDirections([direction({ status: 'review', issues: [{ code: 'C', path: 'p', message: 'MSG', repair_owner: 'o' }] })]);
    renderSection();
    expect(screen.queryByText(t('rc3_direction_approve'))).toBeNull();
    expect(screen.getByText('MSG')).toBeTruthy();
    expect(screen.getByTestId('shot-SH1')).toBeTruthy();
  });

  it('a blocked direction shows its issues and no shots', () => {
    showDirections([
      direction({
        status: 'blocked',
        direction: null,
        issues: [{ code: 'C', path: 'p', message: 'BLOCKED MSG', repair_owner: 'o' }],
      }),
    ]);
    renderSection();
    expect(screen.getByText('BLOCKED MSG')).toBeTruthy();
    expect(screen.queryByTestId('shot-SH1')).toBeNull();
    expect(screen.queryByText(t('rc3_direction_approve'))).toBeNull();
  });

  it('a failed direction shows the error and never shots', () => {
    showDirections([
      direction({ status: 'failed', direction: null, error: { stage: 'rc3_direction', message: 'schema broke' } }),
    ]);
    renderSection();
    expect(screen.getByText(/schema broke/)).toBeTruthy();
    expect(screen.queryByTestId('shot-SH1')).toBeNull();
    expect(screen.queryByText(t('rc3_direction_approve'))).toBeNull();
  });

  it('disables Run and offers Cancel while a direction is running', () => {
    showDirections([direction({ status: 'running', direction: null })]);
    renderSection();

    expect((screen.getByText(t('rc3_direction_run')).closest('button') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByText(t('rc3_direction_cancel')));
    expect(mockCancelJob).toHaveBeenCalledWith('dir-12345678');
  });

  it('lists the raw 03 call with its prompt version and latency', () => {
    showDirections([
      direction({
        calls: [
          {
            stage: 'rc3_direction',
            s3Key: 'rc3/p/r/direction/d/03_direction.json',
            promptVersion: 'v1',
            usage: { inputTokens: 1, outputTokens: 2, totalTokens: 3 },
            latencyMs: 1500,
            status: 'ok',
          },
        ],
      }),
    ]);
    renderSection();
    expect(screen.getByText(t('rc3_direction_call'))).toBeTruthy();
    expect(screen.getByText('1.5s')).toBeTruthy();
  });

  it('shows the storyboard section only under an approved direction, scoped to that direction', () => {
    showDirections([direction()]);
    const unapproved = renderSection();
    expect(screen.queryByTestId('storyboard-section')).toBeNull();
    unapproved.unmount();

    showDirections([
      direction({
        approval: {
          directionDigest: 'dd',
          approvedBy: { id: 'u1', name: 'PD Kim' },
          approvedAt: { toDate: () => new Date() } as never,
        },
      }),
    ]);
    renderSection();
    expect(screen.getByTestId('storyboard-section').textContent).toBe('p1:dir-12345678');
  });

  it('shows no storyboard section when nested is false, even if approved (#991 D5)', () => {
    showDirections([
      direction({
        approval: {
          directionDigest: 'dd',
          approvedBy: { id: 'u1', name: 'PD Kim' },
          approvedAt: { toDate: () => new Date() } as never,
        },
      }),
    ]);
    render(
      <LanguageProvider>
        <DirectionSection projectId="p1" run={run} approver={null} nested={false} />
      </LanguageProvider>
    );
    expect(screen.queryByTestId('storyboard-section')).toBeNull();
  });

  it('a stale direction approval shows no storyboard section', () => {
    showDirections([
      direction({
        approval: {
          directionDigest: 'old',
          approvedBy: { id: 'u1', name: 'PD Kim' },
          approvedAt: { toDate: () => new Date() } as never,
        },
      }),
    ]);
    renderSection();
    expect(screen.queryByTestId('storyboard-section')).toBeNull();
  });

  describe('stale direction (#995 D5)', () => {
    const staleRun = { ...run, views: { story: '', screenplay: '', scriptDigest: 'new' } } as unknown as Rc3Run;
    const renderStale = () =>
      render(
        <LanguageProvider>
          <DirectionSection projectId="p1" run={staleRun} approver={{ id: 'u1', name: 'PD Kim' }} />
        </LanguageProvider>
      );
    const approval = {
      directionDigest: 'dd',
      approvedBy: { id: 'u1', name: 'PD Kim' },
      approvedAt: { toDate: () => new Date() } as never,
    };

    it('labels a direction made on an older script and offers no Approve', () => {
      showDirections([direction({ scriptDigest: 'sd' })]);
      renderStale();
      expect(screen.getAllByText(t('rc3_script_edit_direction_stale')).length).toBeGreaterThan(0);
      expect(screen.queryByText(t('rc3_direction_approve'))).toBeNull();
    });

    it('shows no storyboard section under a stale approved direction', () => {
      showDirections([direction({ scriptDigest: 'sd', approval })]);
      renderStale();
      expect(screen.queryByTestId('storyboard-section')).toBeNull();
    });

    it('still offers Run, so the PD can make a direction on the new script', () => {
      showDirections([direction({ scriptDigest: 'sd' })]);
      renderStale();
      expect((screen.getByText(t('rc3_direction_run')).closest('button') as HTMLButtonElement).disabled).toBe(false);
    });

    it('a direction on the current script has no label and keeps Approve', () => {
      showDirections([direction({ scriptDigest: 'new' })]);
      renderStale();
      expect(screen.queryByText(t('rc3_script_edit_direction_stale'))).toBeNull();
      expect(screen.getByText(t('rc3_direction_approve'))).toBeTruthy();
    });
  });
  describe('sheets changed (#1000 D10)', () => {
    const approval = {
      directionDigest: 'dd',
      approvedBy: { id: 'u1', name: 'PD Kim' },
      approvedAt: { toDate: () => new Date() } as never,
    };
    const pinned = {
      sheetPin: {
        'CHAR:P1': { description: 'tall', drawnAt: null },
        'BG:L1': { description: 'alley', drawnAt: null },
      },
    };
    const docs = (description: string, loaded = true) => ({
      props: [{ id: 'd1', description }],
      backgrounds: [{ id: 'b1', description: 'alley', angles: [] }],
      loaded,
    });

    it('labels the changed sheets by name and offers no Approve', () => {
      sheetDocs = docs('short');
      showDirections([direction(pinned)]);
      renderSection();
      expect(
        screen.getByText(t('rc3_direction_sheets_changed').replace('{labels}', 'Narin'))
      ).toBeTruthy();
      expect(screen.queryByText(t('rc3_direction_approve'))).toBeNull();
    });

    it('shows no storyboard section under an approved direction with a changed sheet', () => {
      sheetDocs = docs('short');
      showDirections([direction({ ...pinned, approval })]);
      renderSection();
      expect(screen.queryByTestId('storyboard-section')).toBeNull();
    });

    it('unchanged sheets show no label and keep Approve', () => {
      sheetDocs = docs(' tall ');
      showDirections([direction(pinned)]);
      renderSection();
      expect(screen.queryByRole('status')).toBeNull();
      expect(screen.getByText(t('rc3_direction_approve'))).toBeTruthy();
    });

    describe('S3-007: enforcement reaches this check, for marked directions only', () => {
      const same = {
        props: [{ id: 'd1', description: 'tall', designSheetImageRef: 'https://cdn/p1.png' }],
        backgrounds: [{ id: 'b1', description: 'alley', angles: [{ angle: 'Front View', imageRef: 'https://cdn/a.png' }] }],
        loaded: true,
      };
      // The older Prop Designer screen replaced the picture and wrote no draw stamp.
      const replaced = { ...same, props: [{ id: 'd1', description: 'tall', designSheetImageRef: 'https://cdn/p1-2.png' }] };

      const marked = { ...pinned, sheetPinImage: true };
      // The older Prop Designer screen re-saved the same picture with a cache-busting query.
      const cacheBust = { ...same, props: [{ id: 'd1', description: 'tall', designSheetImageRef: 'https://cdn/p1.png?t=1763712000000' }] };

      it('enforcement off: an image replaced without a stamp goes unnoticed, as before M0, marked or not', () => {
        for (const d of [pinned, marked]) {
          sheetDocs = replaced;
          showDirections([direction(d)]);
          const { unmount } = renderSection();
          expect(screen.getByText(t('rc3_direction_approve'))).toBeTruthy();
          unmount();
        }
      });

      it('enforcement on, marked direction: the same replacement names the sheet and offers no Approve', () => {
        sheetDocs = { ...replaced, pinImage: true };
        showDirections([direction(marked)]);
        renderSection();
        expect(screen.getByText(t('rc3_direction_sheets_changed').replace('{labels}', 'Narin'))).toBeTruthy();
        expect(screen.queryByText(t('rc3_direction_approve'))).toBeNull();
      });

      it('enforcement on, unmarked direction (made before): the replacement is never a refusal (O-8)', () => {
        sheetDocs = { ...replaced, pinImage: true };
        showDirections([direction(pinned)]);
        renderSection();
        expect(screen.queryByRole('status')).toBeNull();
        expect(screen.getByText(t('rc3_direction_approve'))).toBeTruthy();
      });

      it('enforcement on, marked direction: a cache-busting ?t= keeps Approve (O-7)', () => {
        sheetDocs = { ...cacheBust, pinImage: true };
        showDirections([direction(marked)]);
        renderSection();
        expect(screen.queryByRole('status')).toBeNull();
        expect(screen.getByText(t('rc3_direction_approve'))).toBeTruthy();
      });

      it('enforcement on, marked direction: unchanged images keep Approve', () => {
        sheetDocs = { ...same, pinImage: true };
        showDirections([direction(marked)]);
        renderSection();
        expect(screen.queryByRole('status')).toBeNull();
        expect(screen.getByText(t('rc3_direction_approve'))).toBeTruthy();
      });
    });

    it('stays open while the docs are still loading', () => {
      sheetDocs = docs('short', false);
      showDirections([direction({ ...pinned, approval })]);
      renderSection();
      expect(screen.queryByRole('status')).toBeNull();
      expect(screen.getByTestId('storyboard-section')).toBeTruthy();
    });

    it('names a sheet drawn for a missing entity by its ref, without the prefix (#1024)', () => {
      sheetDocs = {
        props: [
          { id: 'p9', category: 'character', name: 'C_NEW', designSheetImageRef: 'https://cdn/c.png' },
        ],
        backgrounds: [],
        loaded: true,
      } as never;
      showDirections([
        direction({
          assetSources: {},
          sheetPin: {},
          missing: { characters: ['C_NEW'], locations: [], items: [] },
        }),
      ]);
      renderSection();
      expect(
        screen.getByText(t('rc3_direction_sheets_changed').replace('{labels}', 'C_NEW'))
      ).toBeTruthy();
      expect(screen.queryByText(t('rc3_direction_approve'))).toBeNull();
    });

    it('a direction without a pin reads as current', () => {
      sheetDocs = docs('short');
      showDirections([direction({ approval })]);
      renderSection();
      expect(screen.queryByRole('status')).toBeNull();
      expect(screen.getByTestId('storyboard-section')).toBeTruthy();
    });
  });

  describe('sheets needed before direction (#1025 R7)', () => {
    const needyRun = {
      ...run,
      script: {
        scenes: [{ location_ref: 'L1', beats: [{ beat_id: 'B1', text: 'x', actor_refs: ['C_MINA'] }] }],
      },
    } as unknown as Rc3Run;
    const unlinkedBg = {
      id: 'bg9',
      name: 'Rooftop',
      description: '',
      angles: [{ imageRef: 'https://cdn/r.png' }],
    };
    const renderNeedy = (onGoToSheets?: () => void) =>
      render(
        <LanguageProvider>
          <DirectionSection projectId="p1" run={needyRun} approver={null} onGoToSheets={onGoToSheets} />
        </LanguageProvider>
      );

    it('lists missing characters, places and unlinked backgrounds, and links to Sheets', () => {
      sheetDocs = { props: [], backgrounds: [unlinkedBg], loaded: true };
      const go = vi.fn();
      renderNeedy(go);
      expect(screen.getByText(t('rc3_direction_sheets_needed'))).toBeTruthy();
      expect(screen.getByText('C_MINA')).toBeTruthy();
      expect(screen.getByText('L1')).toBeTruthy();
      expect(screen.getByText(t('rc3_direction_link_backgrounds'))).toBeTruthy();
      expect(screen.getByText('Rooftop')).toBeTruthy();
      fireEvent.click(screen.getByText(t('rc3_direction_go_to_sheets')));
      expect(go).toHaveBeenCalledTimes(1);
    });

    it('shows no link without onGoToSheets, and keeps Run enabled', () => {
      sheetDocs = { props: [], backgrounds: [], loaded: true };
      renderNeedy();
      expect(screen.queryByText(t('rc3_direction_go_to_sheets'))).toBeNull();
      expect((screen.getByText(t('rc3_direction_run')).closest('button') as HTMLButtonElement).disabled).toBe(false);
    });

    it('is hidden while docs load, once nothing is missing, and with a direction on this script', () => {
      sheetDocs = { props: [], backgrounds: [], loaded: false };
      renderNeedy();
      expect(screen.queryByText(t('rc3_direction_sheets_needed'))).toBeNull();
      cleanup();

      sheetDocs = {
        props: [{ id: 'p1', name: 'C_MINA', category: 'character', designSheetImageRef: 'm.png' }],
        backgrounds: [{ id: 'b1', matchedLocationId: 'L1', angles: [{ imageRef: 'h.png' }] }],
        loaded: true,
      };
      renderNeedy();
      expect(screen.queryByText(t('rc3_direction_sheets_needed'))).toBeNull();
      cleanup();

      sheetDocs = { props: [], backgrounds: [], loaded: true };
      showDirections([direction()]);
      renderNeedy();
      expect(screen.queryByText(t('rc3_direction_sheets_needed'))).toBeNull();
    });
  });

  // Owner decision B-3 (2026-11-18): before approval (keyframes are drawn right after the storyboard), the walls the
  // shots face that have no picture yet, so the PD can draw them first.
  describe('walls with no picture yet', () => {
    const NEEDS = '/api/rc3-places/needs';
    const room = (walls: unknown[], extra: Record<string, unknown> = {}) => ({
      assetId: 'BG:L1', backgroundId: 'b1', name: 'Narin room', hasRecord: true, walls, unknown: [], ...extra,
    });
    const reply = (body: unknown, ok = true) => ({ ok, status: ok ? 200 : 500, json: async () => body });
    const answer = (backgrounds: unknown[] | null) =>
      fetchMock.mockImplementation(async (url: string) =>
        String(url).startsWith(NEEDS)
          ? backgrounds ? reply({ backgrounds }) : reply({ error: 'boom' }, false)
          : reply({ jobId: 'sb1' })
      );
    const needsCalls = () => fetchMock.mock.calls.filter(([url]) => String(url).startsWith(NEEDS));
    const renderWith = (d: Rc3Direction, onGoToSheets?: () => void) => {
      showDirections([d]);
      return render(
        <LanguageProvider>
          <DirectionSection projectId="p1" run={run} approver={{ id: 'u1', name: 'PD Kim' }} onGoToSheets={onGoToSheets} />
        </LanguageProvider>
      );
    };

    beforeEach(() => {
      mockConfig.value = { placeSets: true };
    });
    afterEach(() => {
      mockConfig.value = null;
    });

    it('names each wall with no picture, by place, wall and readable shot, and a place with no place set', async () => {
      answer([
        room([
          { wall: 'far', shots: ['S01_SH01'], covered: true },
          { wall: 'right', shots: ['S01_SH02', 'S01_SH03'], covered: false },
        ]),
        room([], { assetId: 'BG:L2', backgroundId: 'b2', name: 'Hallway', hasRecord: false, unknown: ['S01_SH04'] }),
      ]);
      const go = vi.fn();
      renderWith(direction(), go);
      const block = await screen.findByTestId('plate-needs');
      expect(needsCalls().map(([url]) => url)).toEqual([`${NEEDS}?projectId=p1&runId=run-1&directionId=dir-12345678`]);
      expect(within(block).getByText(t('rc3_direction_plates_title'))).toBeTruthy();
      expect(screen.getByTestId('plate-needed-b1-right').textContent).toBe(
        interpolate(t('rc3_direction_plates_missing'), {
          place: 'Narin room',
          wall: t('rc3_place_wall_right'),
          shots: `${shotLabel(t, 'S01_SH02')}, ${shotLabel(t, 'S01_SH03')}`,
        })
      );
      expect(screen.queryByTestId('plate-needed-b1-far')).toBeNull();
      expect(screen.getByTestId('plate-record-missing-b2').textContent).toBe(
        interpolate(t('rc3_direction_plates_no_record'), { place: 'Hallway' })
      );
      expect(block.textContent).not.toContain('S01_SH02');
      expect(block.textContent).not.toContain('right');
      fireEvent.click(within(block).getByText(t('rc3_direction_go_to_sheets')));
      expect(go).toHaveBeenCalledTimes(1);
    });

    it('says so when every wall has a picture, and says nothing when no wall is known', async () => {
      answer([room([{ wall: 'left', shots: ['S01_SH01'], covered: true }], { unknown: ['S01_SH02'] })]);
      renderWith(direction());
      expect((await screen.findByTestId('plate-needs-ok')).textContent).toBe(t('rc3_direction_plates_ok'));
      expect(screen.queryByTestId('plate-needs')).toBeNull();
      cleanup();

      answer([room([], { unknown: ['S01_SH01'] })]);
      renderWith(direction());
      await waitFor(() => expect(needsCalls().length).toBe(2));
      await act(async () => {});
      expect(screen.queryByTestId('plate-needs-ok')).toBeNull();
      expect(screen.queryByTestId('plate-needs')).toBeNull();
    });

    it('checks a direction waiting for review too, and only once its shots are in', async () => {
      answer([room([{ wall: 'behind', shots: ['S01_SH01'], covered: false }])]);
      renderWith(direction({ status: 'review' }));
      expect(await screen.findByTestId('plate-needed-b1-behind')).toBeTruthy();
      cleanup();

      renderWith(direction({ status: 'running', direction: null } as Partial<Rc3Direction>));
      renderWith(direction({ status: 'failed' }));
      await act(async () => {});
      expect(needsCalls().length).toBe(1);
    });

    it('asks nothing with place sets off or while the switches load, and stays quiet when the check fails', async () => {
      answer([room([{ wall: 'right', shots: ['S01_SH01'], covered: false }])]);
      mockConfig.value = { placeSets: false };
      renderWith(direction());
      cleanup();
      mockConfig.value = null;
      renderWith(direction());
      await act(async () => {});
      expect(needsCalls()).toEqual([]);
      cleanup();

      mockConfig.value = { placeSets: true };
      answer(null);
      renderWith(direction());
      await waitFor(() => expect(needsCalls().length).toBe(1));
      await act(async () => {});
      expect(screen.queryByTestId('plate-needs')).toBeNull();
      expect(screen.getByText(t('rc3_ws_checks'))).toBeTruthy();
    });

    it('never shows the walls of an earlier version while the edited direction is checked again', async () => {
      let emit: (d: Rc3Direction[]) => void = () => {};
      mockSubscribe.mockImplementation((_p: string, _r: string, cb: (d: Rc3Direction[]) => void) => {
        emit = cb;
        cb([direction()]);
        return () => {};
      });
      answer([room([{ wall: 'right', shots: ['S01_SH02'], covered: false }])]);
      render(
        <LanguageProvider>
          <DirectionSection projectId="p1" run={run} approver={{ id: 'u1', name: 'PD Kim' }} />
        </LanguageProvider>
      );
      expect(await screen.findByTestId('plate-needed-b1-right')).toBeTruthy();

      let release: (value: unknown) => void = () => {};
      fetchMock.mockImplementation((url: string) =>
        String(url).startsWith(NEEDS)
          ? new Promise((resolve) => {
              release = resolve;
            })
          : Promise.resolve(reply({ jobId: 'sb1' }))
      );
      act(() => emit([direction({ directionDigest: 'dd2' })]));
      expect(screen.queryByTestId('plate-needed-b1-right')).toBeNull();
      await act(async () => release(reply({ backgrounds: [room([{ wall: 'left', shots: ['S01_SH01'], covered: false }])] })));
      expect(await screen.findByTestId('plate-needed-b1-left')).toBeTruthy();
      expect(needsCalls().length).toBe(2);
    });
  });
});

describe('DirectionSection, Step 4 direction reading', () => {
  const readingRun = {
    ...run,
    script: {
      scenes: [
        {
          scene_id: 'S01_DOOR',
          location_ref: 'L1',
          beats: [
            { beat_id: 'B1', text: 'FIRST BEAT TEXT' },
            { beat_id: 'B2', text: 'SECOND BEAT TEXT' },
          ],
        },
      ],
    },
    storyPack: { entities: [{ entity_id: 'P2', display_name: 'Eunho' }] },
  } as unknown as Rc3Run;
  const readingShotFixture = { ...shot, shot_id: 'S01_SH01', scene_id: 'S01_DOOR' };
  const reading = {
    version: 3,
    viewer_question: 'QUESTION TEXT',
    last_image: 'LAST IMAGE TEXT',
    must_land: [{ beat_id: 'B2', effect: 'EFFECT TEXT', withhold: 'WITHHOLD TEXT', one_take: 'ONE TAKE TEXT' }],
    scenes: [{ scene_id: 'S01_DOOR', turn: 'TURN TEXT', contrast: 'CONTRAST TEXT', tension: 4 }],
    shots: [{ shot_id: 'S01_SH01', take: { path: 'push_in' as const, reason: 'REASON TEXT', faces_seen: ['P2'] } }],
  };
  const marked = (extra: Partial<Rc3Direction> = {}) =>
    direction({
      directionReading: 3,
      reading,
      direction: { shots: [{ ...readingShotFixture, primary_beat_ids: ['B1', 'B2'] }] },
      directionAdvice: [{ code: 'TENSION_FLAT', ref: null }],
      ...extra,
    } as Partial<Rc3Direction>);
  const renderReading = () =>
    render(
      <LanguageProvider>
        <DirectionSection projectId="p1" run={readingRun} approver={{ id: 'u1', name: 'PD Kim' }} />
      </LanguageProvider>
    );

  it('shows the question, the last image, what must land and the scenes in the Story view, and the advice in the review', () => {
    showDirections([marked()]);
    renderReading();
    const panel = screen.getByTestId('direction-reading');
    for (const text of ['QUESTION TEXT', 'LAST IMAGE TEXT']) expect(within(panel).getByText(text)).toBeTruthy();
    const moment = screen.getByTestId('direction-reading-moment-B2');
    for (const text of ['SECOND BEAT TEXT', 'EFFECT TEXT', 'WITHHOLD TEXT', 'ONE TAKE TEXT']) expect(within(moment).getByText(text)).toBeTruthy();
    expect(within(moment).getByRole('button', { name: shotLabel(t, 'S01_SH01') })).toBeTruthy(); // the shot that carries it
    const scene = screen.getByTestId('direction-reading-scene-S01_DOOR');
    for (const text of ['TURN TEXT', 'CONTRAST TEXT']) expect(within(scene).getByText(text)).toBeTruthy();
    expect(within(scene).getByText(interpolate(t('rc3_reading_tension_one'), { value: '4' }))).toBeTruthy();
    const story = screen.getByTestId('review-group-story');
    expect(story.textContent).toContain(t('rc3_advice_tension_flat'));
    expect(story.querySelector('[data-severity="suggestion"]')).toBeTruthy();
    // The shot that holds the moment says what must land in it, and the scene's turn is above the shots.
    expect(screen.getByTestId('shot-moments-S01_SH01').textContent).toContain('EFFECT TEXT');
    expect(screen.getByTestId('scene-strip').textContent).toContain('TURN TEXT');
  });

  it("shows each shot's one move, whose faces it sees and why", () => {
    showDirections([marked()]);
    renderReading();
    const note = screen.getByTestId('shot-reading-S01_SH01');
    expect(within(note).getByText(t('rc3_take_path_push_in'))).toBeTruthy();
    expect(within(note).getByText('REASON TEXT')).toBeTruthy();
    expect(note.textContent).toContain('Eunho');
  });

  it('says the reading is missing when only takes came back, and names an earlier format instead of drawing it', () => {
    showDirections([marked({ reading: { version: 3, shots: [] } })]);
    renderReading();
    expect(screen.getByTestId('direction-reading-missing').textContent).toBe(t('rc3_reading_missing'));
    cleanup();
    const old = { version: 1, story: { premise: 'OLD PREMISE' }, scenes: [], shots: [{ shot_id: 'S01_SH01', framing: {} }] };
    showDirections([marked({ reading: old } as never)]);
    renderReading();
    expect(screen.getByTestId('direction-reading-missing').textContent).toBe(t('rc3_reading_old_format'));
    expect(screen.queryByText('OLD PREMISE')).toBeNull();
    expect(screen.queryByTestId('shot-reading-S01_SH01')).toBeNull();
  });

  it('writes the shot rules in plain words and keeps the shot editable for them', () => {
    showDirections([marked({ checkErrors: ['SHOT_TEXT_POLICY:S01_SH01', 'SHOT_BUDGET'] })]);
    renderReading();
    expect(screen.getByText(interpolate(t('rc3_check_shot_text_policy'), { shot: shotLabel(t, 'S01_SH01') }))).toBeTruthy();
    expect(screen.getByText(t('rc3_check_shot_budget'))).toBeTruthy();
    expect(screen.queryByText('SHOT_BUDGET')).toBeNull();
    expect(screen.getByRole('button', { name: new RegExp(t('rc3_direction_edit_button')) })).toBeTruthy();
  });

  describe('the editor pass', () => {
    const pass = (extra = {}) => ({
      version: 1,
      outcome: 'edited' as const,
      reason: null,
      review: [{ shot_id: 'S01_SH01', problem: 'unseen_acting', fix: 'FIX TEXT' }],
      ...extra,
    });

    it('says what the second pass changed, shot by shot, and opens the shot', () => {
      showDirections([direction({ editorPass: pass(), direction: { shots: [readingShotFixture] } } as Partial<Rc3Direction>)]);
      renderReading();
      const notes = screen.getByTestId('direction-editor-notes');
      expect(notes.textContent).toContain(interpolate(t('rc3_editor_title_count'), { count: '1' }));
      expect(notes.textContent).toContain(t('rc3_editor_problem_unseen_acting'));
      expect(notes.textContent).toContain('FIX TEXT');
      expect(notes.textContent).not.toContain('unseen_acting');
      fireEvent.click(within(notes).getByRole('button', { name: shotLabel(t, 'S01_SH01') }));
      expect(screen.getByRole('tab', { selected: true }).id).toBe('direction-tab-shots'); // the shot opens in the shot view
      expect(screen.getByTestId('shot-editor-S01_SH01').textContent).toContain('FIX TEXT'); // and says it there too
      expect(screen.queryByTestId('direction-reading')).toBeNull(); // works without the reading
    });

    it('says plainly when the second pass was not used or listed nothing', () => {
      showDirections([direction({ editorPass: pass({ outcome: 'kept_draft', reason: 'new_check_errors', review: [] }) } as Partial<Rc3Direction>)]);
      renderReading();
      expect(screen.getByTestId('direction-editor-kept').textContent).toBe(t('rc3_editor_kept_draft'));
      cleanup();
      showDirections([direction({ editorPass: pass({ review: [] }) } as Partial<Rc3Direction>)]);
      renderReading();
      expect(screen.getByTestId('direction-editor-clean').textContent).toBe(t('rc3_editor_clean'));
    });

    it('shows nothing for a direction made without it', () => {
      showDirections([direction()]);
      renderReading();
      for (const id of ['direction-editor-notes', 'direction-editor-kept', 'direction-editor-clean']) expect(screen.queryByTestId(id)).toBeNull();
    });
  });

  it('holds the following shot list in a grid of its own, so it cannot slide over the review column', () => {
    // A sticky grid item is bounded by its grid container, not its row. When the review column wrapped below the shots
    // in the same grid (1024-1279 px), the list covered the review results and the approval button while scrolling.
    showDirections([marked()]);
    renderReading();
    const area = screen.getByTestId('direction-shots-area');
    const list = screen.getByRole('navigation', { name: t('rc3_direction_shots') });
    const approve = screen.getByText(t('rc3_direction_approve'));
    // The list follows the page as a column (FollowColumn) and has no scroll of its own.
    expect(list.parentElement?.parentElement).toBe(area);
    expect(list.parentElement?.className).toContain('lg:sticky');
    expect(list.className).not.toMatch(/overflow-y|max-h/);
    expect(area.contains(approve)).toBe(false);
    expect(area.className).not.toContain('19rem');
  });

  describe('fixes after Option A', () => {
    it('B4: the reading never stands above the shots: it is a view of its own, closed until it is asked for', () => {
      showDirections([marked()]);
      renderReading();
      const shots = screen.getByRole('tab', { name: new RegExp(t('rc3_view_shots')) });
      const story = screen.getByRole('tab', { name: new RegExp(t('rc3_view_story')) });
      expect(shots.getAttribute('aria-selected')).toBe('true');
      const panel = document.getElementById('direction-view-story') as HTMLElement;
      expect(panel.className).toContain('hidden');
      expect(screen.getByTestId('direction-shots-area').contains(screen.getByTestId('direction-reading'))).toBe(false);
      fireEvent.click(story);
      expect(story.getAttribute('aria-selected')).toBe('true');
      expect(panel.className).not.toContain('hidden');
      expect((document.getElementById('direction-view-shots') as HTMLElement).className).toContain('hidden');
    });

    it('F3: writes the text-policy rule in plain words and keeps the shot editable for it', () => {
      showDirections([marked({ checkErrors: ['SHOT_TEXT_POLICY:S01_SH01'] })]);
      renderReading();
      expect(
        screen.getByText(interpolate(t('rc3_check_shot_text_policy'), { shot: shotLabel(t, 'S01_SH01') }))
      ).toBeTruthy();
      expect(screen.queryByText(/SHOT_TEXT_POLICY/)).toBeNull();
      expect(screen.getByRole('button', { name: new RegExp(t('rc3_direction_edit_button')) })).toBeTruthy();
    });

    it('F4: shows a cut-off text warning on its shot, naming the field', () => {
      showDirections([marked({ directionAdvice: [{ code: 'TEXT_CUT_OFF', ref: 'S01_SH01', detail: ['audio_intent'] }] })]);
      renderReading();
      const advice = screen.getByTestId('shot-advice-S01_SH01');
      expect(advice.textContent).toContain(t('rc3_direction_shot_audio'));
      expect(advice.textContent).not.toContain('TEXT_CUT_OFF');
    });

    it('B3: hides Edit on a v4 direction, says why, and offers approve-with-reason or a re-run', () => {
      const v4 = { stateValidationSummary: { reviewScenes: [] } } as unknown as Partial<Rc3Direction>;
      showDirections([marked({ ...v4, checkErrors: ['SHOT_TEXT_POLICY:S01_SH01'] })]);
      renderReading();
      expect(screen.queryByRole('button', { name: new RegExp(t('rc3_direction_edit_button')) })).toBeNull();
      expect(screen.getByTestId('direction-edit-locked-v4').textContent).toBe(t('rc3_direction_edit_locked_v4'));
      expect(
        screen.getByText(interpolate(t('rc3_check_shot_text_policy_locked'), { shot: shotLabel(t, 'S01_SH01') }))
      ).toBeTruthy();
      expect(screen.queryByText(interpolate(t('rc3_check_shot_text_policy'), { shot: shotLabel(t, 'S01_SH01') }))).toBeNull();
    });

    it('B2: an approval that needs a reason says how many problems remain, in plain words', async () => {
      const codes = [
        ...['S01_SH01', 'S02_SH01', 'S02_SH02', 'S03_SH01', 'S03_SH02', 'S04_SH01', 'S04_SH02'].map((id) => `SHOT_TEXT_POLICY:${id}`),
        'SHOT_BUDGET',
      ];
      mockMarkApproved.mockRejectedValue(
        new Rc3ApprovalError(`8 check error(s) remain (${codes.join(', ')}); approve anyway only with a reason`, 'override_reason_required', codes, {})
      );
      vi.spyOn(console, 'error').mockImplementation(() => {});
      showDirections([marked({ checkErrors: codes })]);
      renderReading();
      fireEvent.click(screen.getByText(t('rc3_direction_approve')));
      const message = await screen.findByTestId('direction-approve-error');
      expect(message.textContent).toBe(interpolate(t('rc3_direction_approve_needs_reason'), { count: '8' }));
      expect(message.textContent).not.toMatch(/SHOT_|check error|approve anyway/);
      expect(message.getAttribute('title')).toContain('SHOT_BUDGET');
      expect(screen.getByTestId('direction-approve-anyway')).toBeTruthy();
    });

    it('B2: a refusal no reason can lift says so', async () => {
      mockMarkApproved.mockRejectedValue(
        new Rc3ApprovalError('Fix 1 check error(s) first: BEAT_COVERAGE_OR_ORDER', 'check_errors', ['BEAT_COVERAGE_OR_ORDER', 'SHOT_BUDGET'], {})
      );
      vi.spyOn(console, 'error').mockImplementation(() => {});
      showDirections([marked({ checkErrors: ['BEAT_COVERAGE_OR_ORDER', 'SHOT_BUDGET'] })]);
      renderReading();
      fireEvent.click(screen.getByText(t('rc3_direction_approve')));
      const message = await screen.findByTestId('direction-approve-error');
      expect(message.textContent).toBe(interpolate(t('rc3_direction_approve_blocked'), { count: '2' }));
      expect(screen.queryByTestId('direction-approve-anyway')).toBeNull();
    });

    it('B1: an edit refused for adding a problem says so in plain words, not the code', () => {
      const edit = {
        errorCodes: ['SHOT_TEXT_POLICY:S04_SH03', 'ACTING_SCOPE'],
        errorCode: 'check_failed',
        errorShotId: 'S04_SH03',
      } as unknown as Rc3DirectionEditApi;
      render(
        <LanguageProvider>
          <DirectionEditErrors edit={edit} shotId="S04_SH03" />
        </LanguageProvider>
      );
      const shot = shotLabel(t, 'S04_SH03');
      expect(screen.getByText(t('rc3_direction_edit_error_check_failed'))).toBeTruthy();
      expect(screen.getByText(interpolate(t('rc3_check_shot_text_policy_edit'), { shot }))).toBeTruthy();
      expect(screen.queryByText('SHOT_TEXT_POLICY:S04_SH03')).toBeNull();
      expect(screen.getByText('ACTING_SCOPE')).toBeTruthy(); // a code with no sentence stays as it was
    });
  });

  it('shows nothing new for a direction made without the reading', () => {
    showDirections([direction()]);
    renderSection();
    expect(screen.queryByTestId('direction-reading')).toBeNull();
    expect(screen.queryByTestId('shot-reading-SH1')).toBeNull();
  });
});

describe('DirectionSection, E-04b character approval check', () => {
  const stop = {
    success: false,
    error: 'Direction did not start',
    code: 'step3_not_ready',
    step3: { status: 'STOP', required: [{ ids: ['C_MIRA'], role: 'supporting' }], optional: [], failed: false },
  };

  it('shows nothing of the check when the backend never sends it (its switch off)', async () => {
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'dir-new' });
    renderSection();
    fireEvent.click(screen.getByText(t('rc3_direction_run')));
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    expect(mockSubmitJob).toHaveBeenCalledWith();
    expect(screen.queryByTestId('step3-gate-notice')).toBeNull();
    expect(screen.queryByTestId('step3-gate-warning')).toBeNull();
  });

  it('a stop shows who is not approved, in plain names, and no error line', async () => {
    mockSubmitJob.mockResolvedValue(stop);
    renderSection();
    fireEvent.click(screen.getByText(t('rc3_direction_run')));
    await waitFor(() => expect(screen.getByTestId('step3-gate-notice')).toBeTruthy());
    expect(screen.getByTestId('step3-gate-names').textContent).toBe('Mira');
    expect(screen.queryByText('Direction did not start')).toBeNull();
    expect(screen.queryByText(/C_MIRA/)).toBeNull();
  });

  it('starting anyway sends the reason with every listed ID, then clears the notice', async () => {
    mockSubmitJob.mockResolvedValueOnce(stop).mockResolvedValueOnce({ success: true, jobId: 'dir-new' });
    renderSection();
    fireEvent.click(screen.getByText(t('rc3_direction_run')));
    await waitFor(() => expect(screen.getByTestId('step3-gate-notice')).toBeTruthy());
    fireEvent.change(screen.getByTestId('step3-gate-reason'), { target: { value: ' Mira is only seen from behind in this episode ' } });
    fireEvent.click(screen.getByTestId('step3-gate-start'));
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(2));
    expect(mockSubmitJob.mock.calls[1]).toEqual([{ reason: 'Mira is only seen from behind in this episode', ids: ['C_MIRA'] }]);
    await waitFor(() => expect(screen.queryByTestId('step3-gate-notice')).toBeNull());
  });

  it('a start that goes on with extras not approved yet warns once', async () => {
    mockSubmitJob.mockResolvedValue({
      success: true,
      jobId: 'dir-new',
      step3: { status: 'WARN', required: [], optional: [{ ids: ['C_PASSERBY'], role: 'extra' }], failed: false },
    });
    renderSection();
    fireEvent.click(screen.getByText(t('rc3_direction_run')));
    await waitFor(() => expect(screen.getByTestId('step3-gate-warning')).toBeTruthy());
    expect(screen.getByTestId('step3-gate-warning').textContent).toBe(
      interpolate(t('rc3_step3_gate_warning'), { names: 'Passerby' })
    );
  });

  it('words the refusal of a start with a reason in the page language', async () => {
    mockSubmitJob.mockResolvedValueOnce(stop).mockResolvedValueOnce({
      success: false, error: 'Only a person allowed to approve characters can start Direction without approval.',
      code: 'step3_override_forbidden',
    });
    renderSection();
    fireEvent.click(screen.getByText(t('rc3_direction_run')));
    await waitFor(() => expect(screen.getByTestId('step3-gate-notice')).toBeTruthy());
    fireEvent.change(screen.getByTestId('step3-gate-reason'), { target: { value: 'Mira is only seen from behind in this episode' } });
    fireEvent.click(screen.getByTestId('step3-gate-start'));
    await waitFor(() => expect(screen.getByText(t('rc3_step3_gate_override_forbidden'))).toBeTruthy());
    expect(screen.getByTestId('step3-gate-notice')).toBeTruthy(); // the list stays on screen
  });

  it('clears the notice when another run is opened (E04B-R-L9, W08)', async () => {
    mockSubmitJob.mockResolvedValue(stop);
    const view = renderSection();
    fireEvent.click(screen.getByText(t('rc3_direction_run')));
    await waitFor(() => expect(screen.getByTestId('step3-gate-notice')).toBeTruthy());
    view.rerender(
      <LanguageProvider>
        <DirectionSection projectId="p1" run={{ ...run, id: 'run-2' } as Rc3Run} approver={{ id: 'u1', name: 'PD Kim' }} />
      </LanguageProvider>
    );
    await waitFor(() => expect(screen.queryByTestId('step3-gate-notice')).toBeNull());
  });

  it('says in the page language that the script changed while starting', async () => {
    mockSubmitJob.mockResolvedValue({ success: false, error: 'Direction did not start', code: 'step3_script_changed' });
    renderSection();
    fireEvent.click(screen.getByText(t('rc3_direction_run')));
    await waitFor(() => expect(screen.getByText(t('rc3_step3_gate_script_changed'))).toBeTruthy());
    expect(screen.queryByTestId('step3-gate-notice')).toBeNull();
  });
});

describe('DirectionSection, E-04c later-screen mark', () => {
  const overridden = {
    status: 'STOP',
    auto: false,
    override: { at: {}, reason: 'Mira is only seen from behind in this episode', ids: ['C_MIRA'] },
  };
  afterEach(() => {
    mockConfig.value = null;
  });

  it('marks the shown direction that was started past the check, with the reason, while the switch is on', () => {
    mockConfig.value = { step3Planning: true };
    showDirections([direction({ step3Gate: overridden } as Partial<Rc3Direction>)]);
    renderSection();
    expect(screen.getByTestId('step3-direction-mark')).toBeTruthy();
    expect(screen.getByText(t('rc3_step3_mark_unapproved_title'))).toBeTruthy();
    expect(screen.getByTestId('step3-direction-mark-reason').textContent).toBe('Mira is only seen from behind in this episode');
    expect(screen.getByTestId('step3-direction-mark-names').textContent).toContain('Mira');
    expect(screen.getByTestId('step3-direction-mark').textContent).not.toContain('C_MIRA');
  });

  it('marks nothing with the switch off, or for a direction that started without overriding', () => {
    showDirections([direction({ step3Gate: overridden } as Partial<Rc3Direction>)]);
    renderSection();
    expect(screen.queryByTestId('step3-direction-mark')).toBeNull();
    cleanup();
    mockConfig.value = { step3Planning: true };
    showDirections([direction({ step3Gate: { status: 'READY', auto: false, override: null } } as Partial<Rc3Direction>)]);
    renderSection();
    expect(screen.queryByTestId('step3-direction-mark')).toBeNull();
  });
});
