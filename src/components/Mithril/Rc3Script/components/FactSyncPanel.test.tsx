// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import { FactSyncPanel, type FactSyncPanelProps } from './FactSyncPanel';

/**
 * Slice 6: the page names each output made from approved details that changed since, why, and what would fix it, in
 * plain words (KO and EN). The one fix it runs is the free check of a frame's words; paid fixes are only named.
 */

type Lang = 'en' | 'ko';
const t = (key: TranslationKey, lang: Lang = 'en') => translate(key, lang);

const item = (layer: string, id: string, status: string, kinds: string[], offers: Array<[string, boolean]>,
  extra: Record<string, unknown> = {}) => ({
  layer, id, status, causes: kinds.map((kind) => ({ kind, subject: 'chr_secret_key' })),
  offers: offers.map(([action, paid]) => ({ action, paid })), ...extra,
});

const report = {
  status: 'stale',
  direction: item('direction', 'direction', 'current', [], []),
  frames: [item('frame', 'S01_SH02', 'stale', ['gender', 'outfit'], [['recompile_frame', false], ['rewrite_storyboard', true]]),
    item('frame', 'S01_SH03', 'current', [], [])],
  keyframes: [item('keyframe', 'S01_SH02', 'unknown', ['unchecked'], [['redraw_keyframe', true]])],
  clips: [item('clip', 'S01_SH02', 'stale', ['voice'], [['revoice_clip', true]])],
  cuts: [item('cut', 'job-9', 'stale', ['upstream'], [['recut', false]], { finalVideo: true, shots: ['S01_SH02'] })],
};

let answer: { status: number; body: unknown };
let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  answer = { status: 200, body: report };
  fetchMock = vi.fn(async () => new Response(JSON.stringify(answer.body), { status: answer.status }));
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

const BASE: FactSyncPanelProps = {
  enabled: true,
  projectId: 'proj1',
  runId: 'run1',
  directionId: 'dir1',
  storyboardId: 'sb1',
  layers: ['direction', 'frame', 'keyframe'],
  refresh: 0,
};

function show(over: Partial<FactSyncPanelProps> = {}, lang: Lang = 'en') {
  window.localStorage.setItem('language_override', lang);
  return render(
    <LanguageProvider>
      <FactSyncPanel {...BASE} {...over} />
    </LanguageProvider>
  );
}

describe('FactSyncPanel', () => {
  it('off, draws nothing and reads nothing', () => {
    const { container } = show({ enabled: false });
    expect(container.textContent).toBe('');
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('lists the storyboard page\'s out-of-date parts in plain words, out of date first, without ids', async () => {
    show({ onResync: vi.fn() });
    const items = await screen.findAllByTestId('fact-sync-item');
    expect(items.map((li) => `${li.dataset.layer}:${li.dataset.status}`)).toEqual(['frame:stale', 'keyframe:unknown']);
    const frame = items[0];
    expect(frame.textContent).toContain(`${t('rc4_fs_layer_frame')} · ${interpolate(t('rc3_shot_label'), { scene: '1', shot: '2' })}`);
    expect(frame.textContent).toContain(interpolate(t('rc4_fs_changed'), {
      list: `${t('rc4_fs_kind_gender')}, ${t('rc4_fs_kind_outfit')}` }));
    expect(items[1].textContent).toContain(t('rc4_fs_kind_unchecked'));
    // No record key, no programmer word.
    const panel = screen.getByTestId('fact-sync');
    expect(panel.textContent).not.toContain('chr_secret_key');
    expect(panel.textContent).not.toMatch(/stale|recompile|unchecked|S01_SH/);
    expect(panel.dataset.state).toBe('stale');
  });

  it('speaks Korean', async () => {
    show({}, 'ko');
    const items = await screen.findAllByTestId('fact-sync-item');
    expect(items[0].textContent).toContain(t('rc4_fs_kind_gender', 'ko'));
    expect(screen.getByTestId('fact-sync').textContent).toContain(t('rc4_fs_title', 'ko'));
  });

  it('runs only the free check; every paid fix is named and marked paid, never a button', async () => {
    const onResync = vi.fn(async () => ({ success: true as const, storyboardDigest: 'd2' }));
    show({ onResync });
    const button = await screen.findByTestId('fact-sync-resync-S01_SH02');
    expect(button.textContent).toBe(`${t('rc4_fs_offer_recompile_frame')} (${t('rc4_fs_free')})`);
    const paid = screen.getAllByTestId('fact-sync-offer');
    expect(paid.map((o) => [o.dataset.action, o.dataset.paid])).toEqual([
      ['rewrite_storyboard', 'true'], ['redraw_keyframe', 'true']]);
    for (const offer of paid) {
      expect(offer.tagName).toBe('SPAN');
      expect(offer.textContent).toContain(t('rc4_fs_paid'));
    }
    expect(screen.getAllByRole('button').map((b) => b.dataset.testid).sort()).toEqual([
      'fact-sync-again', 'fact-sync-resync-S01_SH02']);

    fireEvent.click(button);
    await waitFor(() => expect(onResync).toHaveBeenCalledWith('S01_SH02'));
    expect((await screen.findByTestId('fact-sync-resync-note')).textContent).toBe(t('rc4_fs_resync_done'));
    // A check that worked reads the answer again.
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
  });

  it('a frame whose words contradict the facts now says the storyboard needs writing again (paid)', async () => {
    const onResync = vi.fn(async () => ({ success: false as const, code: 'resync_needs_rewrite', errors: ['FACT_DOOR_CONFLICT'] }));
    show({ onResync });
    fireEvent.click(await screen.findByTestId('fact-sync-resync-S01_SH02'));
    const note = await screen.findByTestId('fact-sync-resync-note');
    expect(note.dataset.note).toBe('needsRewrite');
    expect(note.textContent).toBe(t('rc4_fs_resync_needs_rewrite'));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    onResync.mockResolvedValueOnce({ success: false as const, code: 'resync_unavailable', errors: [] });
    fireEvent.click(screen.getByTestId('fact-sync-resync-S01_SH02'));
    await waitFor(() => expect(screen.getByTestId('fact-sync-resync-note').dataset.note).toBe('failed'));
  });

  it('an unapproved direction asks for its approval, not a retry (review R-9)', async () => {
    for (const lang of ['en', 'ko'] as const) {
      const onResync = vi.fn(async () => ({ success: false as const, code: 'resync_direction_not_approved', errors: [] }));
      show({ onResync }, lang);
      fireEvent.click(await screen.findByTestId('fact-sync-resync-S01_SH02'));
      const note = await screen.findByTestId('fact-sync-resync-note');
      expect(note.dataset.note).toBe('approveDirection');
      expect(note.textContent).toBe(t('rc4_fs_resync_approve_direction', lang));
      expect(fetchMock).toHaveBeenCalledTimes(1);
      cleanup();
      fetchMock.mockClear();
    }
    // A code it does not know, or none at all, is still "try again".
    for (const code of ['toString', '']) {
      const onResync = vi.fn(async () => ({ success: false as const, code, errors: [] }));
      show({ onResync });
      fireEvent.click(await screen.findByTestId('fact-sync-resync-S01_SH02'));
      expect((await screen.findByTestId('fact-sync-resync-note')).dataset.note).toBe('failed');
      cleanup();
    }
  });

  it('names why each shot could not be checked, in plain words, KO and EN (review N-4)', async () => {
    const held = (id: string, subject: string) => ({ layer: 'keyframe', id, status: 'unknown',
      causes: [{ kind: 'unchecked', subject }], offers: [] });
    answer.body = { ...report, keyframes: [held('S01_SH01', 'direction_not_owner_approved'),
      held('S01_SH02', 'no_scene_graph'), held('S01_SH03', 'no_step3_package'), held('S01_SH04', 'reads')] };
    for (const lang of ['en', 'ko'] as const) {
      show({}, lang);
      const items = (await screen.findAllByTestId('fact-sync-item')).filter((li) => li.dataset.layer === 'keyframe');
      const keys: TranslationKey[] = ['rc4_fs_kind_direction_not_approved', 'rc4_fs_kind_no_staging',
        'rc4_fs_kind_records_not_ready', 'rc4_fs_kind_not_read'];
      expect(items.map((li) => li.textContent?.includes(t(keys[items.indexOf(li)], lang)))).toEqual([true, true, true, true]);
      for (const li of items) expect(li.textContent).not.toContain(t('rc4_fs_kind_unchecked', lang));
      const panel = screen.getByTestId('fact-sync');
      expect(panel.textContent).not.toMatch(/direction_not|no_scene|no_step3|reads|unchecked|S01_SH|graph|package/);
      cleanup();
    }
  });

  it('without a resync action the free check is only named', async () => {
    show();
    await screen.findAllByTestId('fact-sync-item');
    expect(screen.queryByTestId('fact-sync-resync-S01_SH02')).toBeNull();
    expect(screen.getAllByTestId('fact-sync-offer').map((o) => [o.dataset.action, o.dataset.paid])[0]).toEqual([
      'recompile_frame', 'false']);
  });

  it('the video plan lists its clips and finished videos, and says which one is the final video now', async () => {
    show({ layers: ['clip', 'cut'], planId: 'job1' });
    const items = await screen.findAllByTestId('fact-sync-item');
    expect(String(fetchMock.mock.calls[0][0])).toContain('&planId=job1');
    expect(items.map((li) => li.dataset.layer)).toEqual(['clip', 'cut']);
    expect(within(items[0]).getByTestId('fact-sync-offer').dataset.action).toBe('revoice_clip');
    expect(items[1].textContent).toContain(`${t('rc4_fs_layer_cut')} 1`);
    expect(within(items[1]).getByTestId('fact-sync-final').textContent).toBe(t('rc4_fs_final_video'));
    expect(within(items[1]).getByTestId('fact-sync-offer').dataset.paid).toBe('false');
  });

  it('says everything is up to date only when every listed part is', async () => {
    answer = { status: 200, body: { ...report, frames: [item('frame', 'S1', 'current', [], [])], keyframes: [] } };
    show();
    await waitFor(() => expect(screen.getByTestId('fact-sync').dataset.state).toBe('current'));
    expect(screen.getByTestId('fact-sync').textContent).toBe(t('rc4_fs_all_current'));
  });

  it('with nothing of its layers made yet, says nothing', async () => {
    answer = { status: 200, body: { ...report, clips: [], cuts: [] } };
    const { container } = show({ layers: ['clip', 'cut'], planId: 'job1' });
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await waitFor(() => expect(container.querySelector('[data-state="reading"]')).toBeNull());
    expect(container.textContent).toBe('');
  });

  it('a failed read says it could not check, never up to date, and can check again', async () => {
    answer = { status: 404, body: { error: 'off' } };
    show();
    await waitFor(() => expect(screen.getByTestId('fact-sync').dataset.state).toBe('failed'));
    expect(screen.getByTestId('fact-sync').textContent).toContain(t('rc4_fs_failed'));
    answer = { status: 200, body: report };
    fireEvent.click(screen.getByTestId('fact-sync-again'));
    await waitFor(() => expect(screen.getByTestId('fact-sync').dataset.state).toBe('stale'));
  });
});
