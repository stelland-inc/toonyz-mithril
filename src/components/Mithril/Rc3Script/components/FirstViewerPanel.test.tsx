// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3Cut, Rc3FirstViewer, Rc3FirstViewerResult } from '../../services/firestore/types';
import { FirstViewerPanel } from './FirstViewerPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
afterEach(cleanup);

const result: Rc3FirstViewerResult = {
  version: 'rc4.viewer.v1',
  inShort: 'A woman opens a door to a man.',
  questionLeft: 'Why did he come?',
  happened: [],
  lost: [],
  scenes: [
    { sceneId: 'SCENE_001', fromSec: 0, toSec: 65, understood: 'yes', missing: '' },
    { sceneId: 'S02_WARNING', fromSec: 65, toSec: 75, understood: 'no', missing: 'someone is coming' },
  ],
  moments: [{ beatId: 'B3', fromSec: 65, shotId: 'S02_SH01', effect: 'dread', landed: 'partly', felt: 'a chat' }],
  question: { approved: 'Who is coming?', left: 'partly' },
  breaks: [{ atSec: 67, shotId: 'S02_SH01', what: 'A warning about nobody.', why: 'Someone is coming.', cause: 'words' }],
};
const look = (extra: Partial<Rc3FirstViewer>): Rc3FirstViewer => ({
  id: 'l1', status: 'done', startedAt: new Date().toISOString(), error: null, ...extra,
});
const onAsk = vi.fn(async (_id: string, _sec: number | null): Promise<{ success: boolean; error?: string; code?: string }> => ({ success: true }));
const wrap = (firstViewer?: Rc3FirstViewer) =>
  render(<LanguageProvider><FirstViewerPanel cut={{ id: 'c1', durationSec: 94, firstViewer } as Rc3Cut} onAsk={onAsk} /></LanguageProvider>);
const askButton = () => screen.queryByTestId('first-viewer-ask-c1') as HTMLButtonElement | null;

describe('FirstViewerPanel', () => {
  it('says what it does and its price, and asks only on a press', async () => {
    wrap();
    expect(screen.getByText(t('rc3_viewer_about'))).toBeTruthy();
    expect(askButton()!.textContent).toContain('$0.29');
    expect(onAsk).not.toHaveBeenCalled();
    fireEvent.click(askButton()!);
    await waitFor(() => expect(onAsk).toHaveBeenCalledWith('c1', 94));
  });

  it('shows where the story breaks: the second, the shot, what was missed and where to fix it', () => {
    wrap(look({ result }));
    const broken = screen.getByTestId('first-viewer-break-0').textContent;
    expect(broken).toContain(`1:07 · ${interpolate(t('rc3_shot_label'), { scene: '2', shot: '1' })}`);
    expect(broken).toContain('A warning about nobody.');
    expect(broken).toContain(t('rc3_viewer_fix_words'));
    const all = screen.getByTestId('first-viewer-c1').textContent!;
    for (const said of ['A woman opens a door', 'someone is coming', 'dread', 'Why did he come?', 'Who is coming?', t('rc3_viewer_no'), interpolate(t('rc3_viewer_scene'), { n: '1' })]) {
      expect(all).toContain(said);
    }
  });

  it('says so when the story held', () => {
    wrap(look({ result: { ...result, breaks: [] } }));
    expect(screen.getByText(t('rc3_viewer_holds'))).toBeTruthy();
  });

  it('offers no second press while the viewer watches, and one again when it stopped long ago', () => {
    wrap(look({ status: 'running' }));
    expect(askButton()).toBeNull();
    expect(screen.getByRole('status').textContent).toContain(t('rc3_viewer_running'));
    cleanup();
    wrap(look({ status: 'running', startedAt: new Date(Date.now() - 3_600_000).toISOString() }));
    expect(askButton()).not.toBeNull();
    expect(screen.getByRole('alert').textContent).toBe(t('rc3_viewer_failed'));
  });

  it('keeps the earlier result on the page when a new look fails', () => {
    wrap(look({ status: 'failed', error: 'failed', result }));
    expect(screen.getByRole('alert').textContent).toBe(t('rc3_viewer_failed'));
    expect(screen.getByTestId('first-viewer-break-0')).toBeTruthy();
  });

  it('says in plain words why it was refused, and nothing after "Not now"', async () => {
    onAsk.mockResolvedValueOnce({ success: false, error: 'x', code: 'no_timeline' });
    wrap();
    fireEvent.click(askButton()!);
    await waitFor(() => expect(screen.getByRole('alert').textContent).toBe(t('rc3_viewer_no_timeline')));
    onAsk.mockResolvedValueOnce({ success: false, error: t('paid_cancelled_notice') });
    fireEvent.click(askButton()!);
    await waitFor(() => expect(askButton()!.disabled).toBe(false));
    expect(screen.queryByRole('alert')).toBeNull();
  });
});
