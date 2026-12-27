// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import type { PositionReview, SceneRestaging } from '@/lib/rc3/positionReview';
import { SceneRestageSection } from './SceneRestageSection';

const t = (key: TranslationKey) => translate(key, 'ko');
const IDS = { projectId: 'p1', runId: 'r1', directionId: 'd1' };
const PREVIEW = { sceneId: 'S03_HALL', basis: { stagingDigest: 's' }, shots: ['S03_SH01'], decisions: 1, scenesAfter: [], estimateUsd: 0.3, maxUsd: 0.57 };
const correction = { questionId: 'q1', result: 'met', shotId: 'S03_SH01', when: 'start', what: 'posture', who: 'C_MINA', label: '', words: '', value: 'sitting', before: 'standing', now: 'sitting' } as const;
const result = { corrections: [correction], othersIn: [], alsoChanged: [], things: [], rewritten: [], newQuestions: [], newItems: [], scenes: ['S03_HALL'] };
const latest = (over: Partial<SceneRestaging> = {}): SceneRestaging => ({
  id: 'a1', sceneId: 'S03_HALL', status: 'ready', why: null, startedAt: new Date().toISOString(), costUsd: 0.29, free: false, undo: false, result: { ...result, corrections: [correction] }, ...over,
});
const after = { questions: [], directionDigest: 'dg' } as unknown as PositionReview;
const fetchMock = vi.fn();
const replies = (...all: Array<{ status?: number; body: unknown }>) =>
  all.forEach(({ status = 200, body }) => fetchMock.mockResolvedValueOnce({ ok: status < 400, status, json: async () => body }));
const onReview = vi.fn();
const onReload = vi.fn();
const show = (restage: NonNullable<PositionReview['restage']>) =>
  render(<LanguageProvider><SceneRestageSection ids={IDS} restage={restage} nameOf={() => 'Mina'} onReview={onReview} onReload={onReload} /></LanguageProvider>);
const sent = (call: number) => [fetchMock.mock.calls[call][0], JSON.parse(fetchMock.mock.calls[call][1].body)];

beforeEach(() => {
  [fetchMock, onReview, onReload].forEach((m) => m.mockReset());
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(cleanup);

describe('SceneRestageSection', () => {
  it('shows nothing when no decision waits and nothing was made', () => {
    expect(show({ waiting: {}, latest: null }).container.textContent).toBe('');
    expect(show({ waiting: {}, latest: latest({ status: 'rejected' }) }).container.textContent).toBe('');
  });

  it('asks the price first, then starts with exactly what was shown', async () => {
    replies({ body: PREVIEW }, { body: after });
    show({ waiting: { S03_HALL: 1 }, latest: null });
    fireEvent.click(screen.getByTestId('restage-start-S03_HALL'));
    await waitFor(() => expect(onReview).toHaveBeenCalledWith(after));
    expect(sent(0)).toEqual(['/api/rc3-approvals/direction/scene-restaging/preview', { ...IDS, sceneId: 'S03_HALL', part: 'staging' }]);
    expect(sent(1)).toEqual(['/api/rc3-approvals/direction/scene-restaging/start', { ...IDS, sceneId: 'S03_HALL', part: 'staging', basis: PREVIEW.basis, maxUsd: 0.57, estimateUsd: 0.3 }]);
  });

  it('starts nothing when the preview refuses, and says why', async () => {
    replies({ status: 409, body: { code: 'state_mismatch' } });
    show({ waiting: { S03_HALL: 1 }, latest: null });
    fireEvent.click(screen.getByTestId('restage-start-S03_HALL'));
    expect((await screen.findByRole('alert')).textContent).toBe(t('rc4_restage_refused_whole'));
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('is quiet when the person says no to the price', async () => {
    replies({ body: PREVIEW }, { status: 499, body: { code: 'paid_action_cancelled' } });
    show({ waiting: { S03_HALL: 1 }, latest: null });
    fireEvent.click(screen.getByTestId('restage-start-S03_HALL'));
    await waitFor(() => expect((screen.getByTestId('restage-start-S03_HALL') as HTMLButtonElement).disabled).toBe(false));
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('offers no second start while one runs or waits to be looked at', () => {
    show({ waiting: { S03_HALL: 1, S04_ROOF: 2 }, latest: latest({ status: 'running', result: null }) });
    expect(screen.getByRole('status').textContent).toContain(interpolate(t('rc4_restage_running'), { scene: '' }).trim().slice(-8));
    expect(screen.queryByTestId('restage-start-S04_ROOF')).toBeNull();
    cleanup();
    show({ waiting: { S03_HALL: 1, S04_ROOF: 2 }, latest: latest() });
    expect(screen.queryByTestId('restage-start-S04_ROOF')).toBeNull();
  });

  it('gives the sentence of a choice to read and never says it is done', () => {
    show({ waiting: {}, latest: latest({ part: 'direction', result: { ...result, corrections: [{ ...correction, result: 'read', sentences: [{ shotId: 'S03_SH01', field: 'exit_state', who: null, text: 'She is up.' }, { shotId: 'S03_SH01', field: 'acting', who: 'C_MINA', text: 'She sinks into the armchair.' }] }] } }) });
    const row = screen.getByTestId('restage-correction-q1').textContent ?? '';
    expect(row).toContain(t('rc4_restage_result_read'));
    expect(row).toContain('She sinks into the armchair.');
    expect(row).not.toContain(t('rc4_restage_result_met'));
    expect(row).toContain('She is up.');
    expect(row).not.toMatch(/S03_|C_MINA|exit_state/);
  });

  it('names the sentences that may be about somebody nobody decided about', () => {
    show({ waiting: {}, latest: latest({ part: 'direction', result: { ...result, corrections: [correction], alsoSaid: [
      { shotId: 'S03_SH01', field: 'exit_state', sentence: 'The guest has left.', gone: false }, { shotId: 'S03_SH01', field: 'exit_state', sentence: 'The guest waits.', gone: true }] } }) });
    const rows = [...screen.getByTestId('restage-also-said').querySelectorAll('li')].map((x) => x.textContent);
    expect(rows).toHaveLength(2);
    expect(rows[0]).toContain('The guest has left.');
    expect(rows[1]).toContain('The guest waits.');
    expect(rows.join()).not.toMatch(/S03_/);
  });

  it('shows what came back beside what was there, and what else changed, before it is approved', async () => {
    replies({ body: after });
    show({ waiting: { S03_HALL: 1 }, latest: latest({ result: {
      ...result, alsoChanged: [{ shotId: 'S03_SH02', when: 'end', what: 'posture', who: 'C_MINA', label: '', before: 'standing', after: 'sitting' }],
      rewritten: ['S03_SH01'], newQuestions: [{ shotId: 'S03_SH02', when: 'end', what: 'posture', who: 'C_MINA', label: '' }], scenes: ['S03_HALL', 'S04_ROOF'] } }) });
    const card = screen.getByTestId('restage-ready');
    expect(screen.getByTestId('restage-correction-q1').textContent).toContain(t('rc4_restage_result_met'));
    expect(card.textContent).toContain(interpolate(t('rc4_restage_from_to'), { before: t('rc4_positions_posture_standing'), after: t('rc4_positions_posture_sitting') }));
    expect(screen.getByTestId('restage-also').querySelectorAll('li')).toHaveLength(1);
    expect(screen.getByTestId('restage-new').textContent).toContain('1');
    expect(card.textContent).toContain('Roof');
    expect(card.textContent).not.toMatch(/C_MINA|S03_|S04_|own_words|met\b/);
    fireEvent.click(screen.getByTestId('restage-approve'));
    await waitFor(() => expect(onReview).toHaveBeenCalled());
    expect(sent(0)).toEqual(['/api/rc3-approvals/direction/scene-restaging/decision', { ...IDS, restagingId: 'a1', action: 'approve' }]);
  });

  it.each([
    ['unmet', 'not_as_chosen', 'rc4_restage_why_not_as_chosen'], ['unmet', 'others_changed', 'rc4_restage_why_others'], ['outdated', 'changed', 'rc4_restage_why_changed'],
    ['failed', 'impossible_state', 'rc4_restage_why_impossible'], ['failed', 'no_reply', 'rc4_restage_why_unusable'], ['failed', 'lost', 'rc4_restage_why_other'],
    ['failed', 'inputs_changed', 'rc4_restage_refused_whole'], ['failed', 'direction_replaced', 'rc4_restage_refused_replaced']] as const)('never offers to approve what is not used: %s, %s', (status, why, key) => {
    show({ waiting: { S03_HALL: 1 }, latest: latest({ status, why, costUsd: null }) });
    const card = screen.getByTestId('restage-not-used');
    expect(card.textContent).toContain(t(key));
    expect(card.textContent).toContain(t('rc4_restage_cost_unknown'));
    expect(screen.queryByTestId('restage-approve')).toBeNull();
    expect(screen.getByTestId('restage-start-S03_HALL')).toBeTruthy();
  });

  it('says whether it cost nothing or nobody knows, and lets it be put away', async () => {
    replies({ body: after });
    show({ waiting: {}, latest: latest({ status: 'failed', why: 'lost', costUsd: null, free: true, result: null }) });
    const card = screen.getByTestId('restage-not-used');
    expect(card.textContent).toContain(t('rc4_restage_cost_none'));
    expect(card.textContent).not.toContain(t('rc4_restage_cost_unknown'));
    fireEvent.click(screen.getByTestId('restage-reject'));
    await waitFor(() => expect(onReview).toHaveBeenCalled());
    expect(sent(0)[1]).toMatchObject({ restagingId: 'a1', action: 'reject' });
  });

  it('names the shots where somebody else changes, and says when a choice is only under way', () => {
    show({ waiting: {}, latest: latest({ result: { ...result, corrections: [{ ...correction, now: 'standing', underWay: true }], othersIn: ['S04_SH01'] } }) });
    expect(screen.getByTestId('restage-others').textContent).not.toContain('S04_SH01');
    expect(screen.getByTestId('restage-correction-q1').textContent).toContain(t('rc4_restage_under_way'));
  });

  it('names what somebody carries when it is otherwise', () => {
    show({ waiting: {}, latest: latest({ result: { ...result, corrections: [correction], things: [{ who: 'C_MINA', thing: 'a letter', shots: ['S03_SH02'] }] } }) });
    const said = screen.getByTestId('restage-things').textContent;
    expect(said).toContain('Mina');
    expect(said).toContain('a letter');
    expect(said).not.toContain('S03_SH02');
  });

  it('keeps asking about a run that should be over', () => {
    vi.useFakeTimers();
    show({ waiting: {}, latest: latest({ status: 'running', result: null }) });
    vi.advanceTimersByTime(906_000 + 60_000);
    expect(onReload.mock.calls.length).toBeGreaterThanOrEqual(3);
    vi.useRealTimers();
  });

  it('says nothing was charged when it never started', () => {
    show({ waiting: {}, latest: latest({ status: 'failed', why: 'queue_failed', costUsd: null, result: null }) });
    expect(screen.getByTestId('restage-not-used').textContent).not.toContain(t('rc4_restage_cost_unknown'));
  });

  it('puts an approved one back only while nothing else changed', async () => {
    replies({ status: 409, body: { code: 'changed' } });
    show({ waiting: {}, latest: latest({ status: 'approved', undo: true }) });
    fireEvent.click(screen.getByTestId('restage-undo'));
    expect((await screen.findByRole('alert')).textContent).toBe(t('rc4_restage_refused_changed'));
    expect(onReload).toHaveBeenCalled();
    cleanup();
    expect(show({ waiting: {}, latest: latest({ status: 'approved', undo: false }) }).container.textContent).toBe('');
  });

  // --- stage 4C: the words of the direction ---

  it('has the words of a scene written before its blocking is made', async () => {
    replies({ body: { ...PREVIEW, part: 'direction' } }, { body: after });
    show({ waiting: { S03_HALL: 1, S04_ROOF: 1 }, waitingWords: { S03_HALL: 2 }, latest: null });
    expect(screen.getByTestId('restage-S03_HALL').textContent).toContain(interpolate(t('rc4_rewrite_line'), { count: '2' }));
    expect(screen.getByTestId('restage-S04_ROOF').textContent).toContain(interpolate(t('rc4_restage_line'), { count: '1' }));
    fireEvent.click(screen.getByTestId('restage-start-S03_HALL'));
    await waitFor(() => expect(onReview).toHaveBeenCalledWith(after));
    expect(sent(0)[1]).toEqual({ ...IDS, sceneId: 'S03_HALL', part: 'direction' });
    expect(sent(1)[1]).toMatchObject({ part: 'direction', basis: PREVIEW.basis, maxUsd: 0.57 });
  });

  it('shows every sentence before and after, and says when the blocking still follows', () => {
    show({ waiting: {}, waitingWords: {}, latest: latest({ part: 'direction', result: {
      ...result, corrections: [{ ...correction, stagingNext: true }],
      texts: [{ shotId: 'S03_SH01', field: 'acting', who: 'C_MINA', before: 'She stands.', after: 'She sits down.' }, { shotId: 'S03_SH01', field: 'exit_state', who: null, before: '', after: 'Mina sits.' }] } }) });
    const said = screen.getByTestId('restage-texts').textContent;
    for (const words of ['She stands.', 'She sits down.', 'Mina sits.', t('rc4_rewrite_text_none'), t('rc4_rewrite_acting'), t('rc3_direction_edit_exit_state')]) expect(said).toContain(words);
    expect(screen.getByTestId('restage-correction-q1').textContent).toContain(t('rc4_rewrite_staging_next'));
    expect(screen.getByTestId('restage-ready').textContent).not.toMatch(/C_MINA|S03_|exit_state|acting/);
  });

  it.each([['needs_split', 'rc4_rewrite_why_needs_split'], ['check_failed', 'rc4_rewrite_why_check_failed'], ['fact_conflict', 'rc4_rewrite_why_fact_conflict'],
    ['others_changed', 'rc4_rewrite_why_others'], ['not_usable', 'rc4_restage_why_unusable']] as const)('says why new words are not used: %s', (why, key) => {
    show({ waiting: {}, waitingWords: { S03_HALL: 1 }, latest: latest({ part: 'direction', status: 'failed', why, result: null }) });
    expect(screen.getByTestId('restage-not-used').textContent).toContain(t(key));
    expect(screen.queryByTestId('restage-approve')).toBeNull();
  });

  // --- stage 4D: the scene divided into shots again ---

  const told = { entry_state: 'Mina stands.', exit_state: 'Mina sits.', composition: 'Wide.', focus: '', camera_movement: '', audio_intent: '', acting: [{ who: 'C_MINA', instruction: 'Sits down.' }], lines: ['Mina finds a chair.'], purpose: 'She gives in.' };
  const left = { questionId: 'q9', shotId: 'S03_SH02', when: 'end' as const, what: 'posture' as const, who: 'C_MINA', label: '', value: null, words: 'She lies on the sofa.' };
  const divided = {
    ...result, corrections: [{ ...correction, toldIn: [{ shotId: 'S03_SH04', when: 'end' as const }] }],
    shotsBefore: [{ ...told, shotId: 'S03_SH01', sameAs: 'S03_SH03' }, { ...told, shotId: 'S03_SH02', sameAs: null, exit_state: 'Mina still stands.' }],
    shotsNow: [{ ...told, shotId: 'S03_SH03', sameAs: 'S03_SH01' }, { ...told, shotId: 'S03_SH04', sameAs: null }],
  };

  it('offers to divide the scene only where the server says one shot could not tell it', async () => {
    replies({ body: { ...PREVIEW, part: 'split' } }, { body: after });
    show({ waiting: {}, waitingWords: { S03_HALL: 1, S04_ROOF: 1 }, splitScenes: ['S03_HALL'], leftBehind: { S03_HALL: [left] }, latest: latest({ part: 'direction', status: 'failed', why: 'needs_split', result: null }) });
    expect(screen.getByTestId('restage-S03_HALL').textContent).toContain('She lies on the sofa.');
    expect(screen.getByTestId('restage-S04_ROOF').textContent).toContain(interpolate(t('rc4_rewrite_line'), { count: '1' }));
    expect(screen.getByTestId('restage-S03_HALL').textContent).toContain(interpolate(t('rc4_split_line'), { count: '1' }));
    fireEvent.click(screen.getByTestId('restage-start-S03_HALL'));
    await waitFor(() => expect(onReview).toHaveBeenCalledWith(after));
    expect([sent(0)[1].part, sent(1)[1].part]).toEqual(['split', 'split']);
  });

  it('shows the new shots and offers their blocking, never an approval, after the first step', async () => {
    replies({ body: { ...PREVIEW, part: 'split_staging' } }, { body: after });
    show({ waiting: {}, latest: latest({ part: 'split', stage: true, result: divided }) });
    expect(screen.getByTestId('split-shot-S03_SH04').textContent).toContain('Sits down.');
    expect(screen.getByTestId('split-shot-S03_SH03').textContent).not.toContain('Sits down.');
    for (const words of ['Mina finds a chair.', 'She gives in.']) expect(screen.getByTestId('split-shot-S03_SH04').textContent).toContain(words);
    expect(screen.getByTestId('split-shot-S03_SH02').textContent).toContain('Mina still stands.');
    expect(screen.getByTestId('restage-correction-q1').textContent).toContain(t('rc4_split_told_in').split('{')[0].trim());
    expect(screen.getByTestId('restage-ready').textContent).not.toMatch(/C_MINA|S03_|exit_state/);
    expect(screen.queryByTestId('restage-approve')).toBeNull();
    fireEvent.click(screen.getByTestId('restage-stage'));
    await waitFor(() => expect(onReview).toHaveBeenCalledWith(after));
    expect(sent(1)[1]).toMatchObject({ sceneId: 'S03_HALL', part: 'split_staging', basis: PREVIEW.basis });
  });

  it('has the shots and their blocking approved together, or the blocking made again', () => {
    show({ waiting: {}, latest: latest({ part: 'split_staging', stage: true, result: { ...divided, corrections: [{ ...correction, stagingNext: true }], leftBehind: [left], drawnAfter: ['S04_SH01'] } }) });
    expect(screen.getByTestId('restage-approve')).toBeTruthy();
    expect(screen.getByTestId('restage-correction-q1').textContent).toContain(t('rc4_split_staging_differs'));
    expect(screen.getByTestId('restage-left-behind').textContent).toContain('She lies on the sofa.');
    expect(screen.getByTestId('restage-drawn-after')).toBeTruthy();
    expect(screen.getByTestId('restage-ready').textContent).not.toMatch(/C_MINA|S0[34]_|posture/);
    expect(screen.queryByTestId('restage-stage')).toBeNull();
    cleanup();
    show({ waiting: {}, latest: latest({ part: 'split_staging', stage: true, status: 'failed', why: 'not_usable', result: null }) });
    expect(screen.getByTestId('restage-stage')).toBeTruthy();
    expect(screen.queryByTestId('restage-approve')).toBeNull();
  });

  it('says that the blocking is otherwise where nobody can be sure of the place', () => {
    show({ waiting: {}, latest: latest({ part: 'split_staging', result: { ...divided, corrections: [{ ...correction, result: 'unsure', stagingNext: true }] } }) });
    expect(screen.getByTestId('restage-correction-q1').textContent).toContain(t('rc4_split_staging_unsure'));
  });

  it('says when only another script could show it', () => {
    show({ waiting: {}, latest: latest({ part: 'split', status: 'failed', why: 'needs_script', result: null }) });
    expect(screen.getByTestId('restage-not-used').textContent).toContain(t('rc4_split_why_needs_script'));
  });
});
