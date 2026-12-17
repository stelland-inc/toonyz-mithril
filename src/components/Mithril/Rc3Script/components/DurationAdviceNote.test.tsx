// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { DurationAdviceNote } from './DurationAdviceNote';
import { noteState, reasonText, type DurationAdvice, type DurationAdviceView } from '../utils/durationAdvice';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const ADVICE: DurationAdvice = {
  suggestedLowSec: 45,
  suggestedHighSec: 52,
  recommendedSec: 48,
  targetSec: 30,
  needSec: 51,
  basis: 'direction',
  confidence: 'high',
  reasons: [
    { key: 'lines', text: '12 spoken lines…', values: { count: 12, sec: 20 } },
    { key: 'direction_agrees', text: 'The Direction step…', values: { low: 45, high: 52 } },
    { key: 'a_reason_this_page_does_not_know', text: 'A sentence from the server.', values: {} },
  ],
};
const VIEW: DurationAdviceView = { targetSec: 30, advice: ADVICE, show: true, decision: null };

const fetchMock = vi.fn();

function respond(map: Record<string, { status?: number; body: unknown }>) {
  fetchMock.mockImplementation(async (url: string) => {
    const path = String(url).split('?')[0];
    const found = map[path] ?? { status: 404, body: { error: 'not found' } };
    const status = found.status ?? 200;
    return { ok: status < 400, status, json: async () => found.body };
  });
}

function show(directionId: string | null = 'd1') {
  return render(
    <LanguageProvider>
      <DurationAdviceNote projectId="p1" runId="r1" directionId={directionId} testId="note" />
    </LanguageProvider>
  );
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('noteState: what the note shows', () => {
  it('shows a suggestion the server says to show, and nothing otherwise', () => {
    expect(noteState(VIEW, null)).toEqual({ phase: 'shown', advice: ADVICE });
    expect(noteState({ ...VIEW, show: false }, null)).toEqual({ phase: 'hidden' });
    expect(noteState({ ...VIEW, advice: null, show: false }, null)).toEqual({ phase: 'hidden' });
    expect(noteState(null, null)).toEqual({ phase: 'hidden' });
  });

  it('lets the choice made on the page win over the read', () => {
    expect(noteState(VIEW, { kind: 'accepted', sec: 48, redo: ['direction'] })).toEqual({ phase: 'accepted', sec: 48, redo: ['direction'] });
    expect(noteState(VIEW, { kind: 'kept', sec: 30 })).toEqual({ phase: 'kept', sec: 30 });
  });

  it('words known reasons in the page language and falls back to the server sentence', () => {
    expect(reasonText(t, ADVICE.reasons[0])).toBe(interpolate(t('rc3_duration_advice_reason_lines'), { count: 12, sec: 20 }));
    expect(reasonText(t, ADVICE.reasons[2])).toBe('A sentence from the server.');
  });
});

describe('DurationAdviceNote', () => {
  it('shows the suggestion inline with both choices and a folded why', async () => {
    respond({ '/api/rc3-duration-advice': { body: VIEW } });
    show();
    expect((await screen.findByTestId('note-text')).textContent).toContain(
      interpolate(t('rc3_duration_advice_title'), { low: 45, high: 52, target: 30 })
    );
    expect((screen.getByTestId('note-use')).textContent).toContain(interpolate(t('rc3_duration_advice_use'), { sec: 48 }));
    expect((screen.getByTestId('note-keep')).textContent).toContain(interpolate(t('rc3_duration_advice_keep'), { sec: 30 }));
    expect(screen.getByTestId('note').closest('details')).toBeNull();
    expect(screen.getByTestId('note-reasons').closest('details')?.hasAttribute('open')).toBe(false);
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(String(fetchMock.mock.calls[0][0])).toBe('/api/rc3-duration-advice?projectId=p1&runId=r1&directionId=d1');
  });

  it('shows nothing when the server says not to (dismissed, or the length is enough)', async () => {
    respond({ '/api/rc3-duration-advice': { body: { ...VIEW, show: false } } });
    const { container } = show();
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(container.innerHTML).toBe('');
  });

  it('shows nothing when the read fails', async () => {
    respond({ '/api/rc3-duration-advice': { status: 500, body: { error: 'boom' } } });
    const { container } = show();
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(container.innerHTML).toBe('');
  });

  it('"Use" sends the recommended length and says which steps to redo', async () => {
    respond({
      '/api/rc3-duration-advice': { body: VIEW },
      '/api/rc3-duration-advice/accept': { body: { targetSec: 48, redo: ['direction', 'storyboard'] } },
    });
    show();
    fireEvent.click(await screen.findByTestId('note-use'));
    expect((await screen.findByTestId('note-accepted')).textContent).toContain(interpolate(t('rc3_duration_advice_accepted'), { sec: 48 }));
    expect((screen.getByTestId('note-redo')).textContent).toContain(
      interpolate(t('rc3_duration_advice_redo'), { steps: `${t('rc3_duration_advice_redo_direction')}, ${t('rc3_duration_advice_redo_storyboard')}` })
    );
    const [url, init] = fetchMock.mock.calls[1];
    expect(url).toBe('/api/rc3-duration-advice/accept');
    expect(JSON.parse(init.body)).toEqual({ projectId: 'p1', runId: 'r1', directionId: 'd1', toSec: 48 });
  });

  it('"Keep" dismisses and never sends a length', async () => {
    respond({
      '/api/rc3-duration-advice': { body: VIEW },
      '/api/rc3-duration-advice/dismiss': { body: { targetSec: 30 } },
    });
    show(null);
    fireEvent.click(await screen.findByTestId('note-keep'));
    expect((await screen.findByTestId('note-kept')).textContent).toContain(interpolate(t('rc3_duration_advice_kept'), { sec: 30 }));
    const [url, init] = fetchMock.mock.calls[1];
    expect(url).toBe('/api/rc3-duration-advice/dismiss');
    expect(JSON.parse(init.body)).toEqual({ projectId: 'p1', runId: 'r1', directionId: null });
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes('/accept'))).toBe(false);
  });

  it('keeps the suggestion and says so when saving fails', async () => {
    respond({
      '/api/rc3-duration-advice': { body: VIEW },
      '/api/rc3-duration-advice/accept': { status: 400, body: { error: 'bad', code: 'target_duration_out_of_range' } },
    });
    show();
    fireEvent.click(await screen.findByTestId('note-use'));
    expect((await screen.findByTestId('note-error')).textContent).toContain(t('rc3_duration_advice_error'));
    expect((screen.getByTestId('note-use') as HTMLButtonElement).disabled).toBe(false);
  });
});
