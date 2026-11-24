// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import type { Rc3StateReviewItem, Rc3StateValidation } from '../../services/firestore/types';

let config: { stateReview?: { enabled: boolean; accept: boolean; notAcceptable: string[] } } | null = null;
vi.mock('@/lib/rc3/useRc3Config', () => ({ useRc3Config: () => config }));

import { StateReviewBlock, type StateReviewContext } from './StateReviewBlock';

const t = (key: TranslationKey) => translate(key, 'ko');
const NAMES: Record<string, string> = { C_HOST: 'Mina', P_PHONE: 'the phone' };
const name = (id: string | null | undefined) => (id ? NAMES[id] ?? id : '');
const CONTEXT: StateReviewContext = { projectId: 'p1', runId: 'r1', directionId: 'd1', directionDigest: 'dg' };
const ON = { enabled: true, accept: true, notAcceptable: ['NOT_REACHABLE'] };

function item(over: Partial<Rc3StateReviewItem> = {}): Rc3StateReviewItem {
  return {
    id: 'i1',
    scene: 'S02',
    kind: 'event',
    entity: 'C_HOST',
    attribute: 'event',
    rules: ['NOT_REACHABLE'],
    inherited: null,
    staged: { verb: 'pick_up', actor: 'C_HOST', target: 'P_PHONE' },
    shot: 'SH005',
    message: 'C_HOST picks up P_PHONE, which is out of reach',
    answers: ['keep_inherited', 'restage'],
    answer: null,
    open: true,
    ...over,
  };
}

const validation = (...items: Rc3StateReviewItem[]): Rc3StateValidation => ({
  status: items.some((i) => i.open) ? 'review' : 'accepted',
  reviewItems: items,
});

/** `context` null: the direction as loaded is unknown (no answers). */
function show(v: Rc3StateValidation, context: StateReviewContext | null = CONTEXT) {
  return render(
    <LanguageProvider>
      <StateReviewBlock sceneId="S02" validation={v} name={name} context={context ?? undefined} />
    </LanguageProvider>
  );
}

const fetchMock = vi.fn();

beforeEach(() => {
  config = { stateReview: ON };
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('RC4 E4a StateReviewBlock', () => {
  it('shows an open change as a plain sentence, with the rule code only under Details', () => {
    show(validation(item()));
    expect(screen.getByTestId('review-status-S02').textContent).toContain(
      interpolate(t('rc3_state_review_status_open'), { count: '1' })
    );
    const sentence = screen.getByTestId('review-sentence-i1').textContent ?? '';
    expect(sentence).toContain(interpolate(t('rc3_state_review_reach'), { who: 'Mina', what: 'the phone' }));
    expect(sentence).not.toContain('NOT_REACHABLE');
    expect(screen.getByTestId('review-details-i1').textContent).toContain('NOT_REACHABLE');
  });

  it('offers only the answers the item allows, and needs an answer and a reason before sending', () => {
    show(validation(item()));
    expect(screen.queryByTestId('review-answer-i1-accept_staged')).toBeNull();
    const send = screen.getByTestId('review-send-i1') as HTMLButtonElement;
    expect(send.disabled).toBe(true);
    fireEvent.click(screen.getByTestId('review-answer-i1-keep_inherited'));
    expect(send.disabled).toBe(true);
    fireEvent.change(screen.getByTestId('review-reason-i1'), { target: { value: '   ' } });
    expect(send.disabled).toBe(true);
    fireEvent.change(screen.getByTestId('review-reason-i1'), { target: { value: 'keep it' } });
    expect(send.disabled).toBe(false);
  });

  it('sends a first answer with no supersedes and shows what else changed', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ changedScenes: ['S02', 'S03'], newItems: [{}], staleAnswers: [] }),
    });
    show(validation(item()));
    fireEvent.click(screen.getByTestId('review-answer-i1-restage'));
    expect(screen.getByTestId('review-answer-i1-restage').textContent).toContain(t('rc3_state_review_help_restage'));
    fireEvent.change(screen.getByTestId('review-reason-i1'), { target: { value: ' restage it ' } });
    fireEvent.click(screen.getByTestId('review-send-i1'));
    await waitFor(() => expect(screen.getByTestId('review-result-S02')).toBeTruthy());
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body).toEqual({ ...CONTEXT, sceneId: 'S02', itemId: 'i1', answer: 'restage', reason: 'restage it', supersedes: null });
    const result = screen.getByTestId('review-result-S02').textContent ?? '';
    expect(result).toContain(interpolate(t('rc3_state_review_result_changed'), { scenes: 'S03' }));
    expect(result).toContain(interpolate(t('rc3_state_review_result_new'), { count: '1' }));
  });

  it('shows a refusal in plain words', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 403, json: async () => ({ code: 'forbidden', error: 'Owner only' }) });
    show(validation(item()));
    fireEvent.click(screen.getByTestId('review-answer-i1-keep_inherited'));
    fireEvent.change(screen.getByTestId('review-reason-i1'), { target: { value: 'x' } });
    fireEvent.click(screen.getByTestId('review-send-i1'));
    await waitFor(() => expect(screen.getByTestId('review-refused-i1').textContent).toBe(t('rc3_state_review_refused_owner')));
  });

  it('lets the owner change an answer, superseding it', async () => {
    fetchMock.mockResolvedValue({ ok: true, status: 200, json: async () => ({}) });
    const answered = item({
      rules: ['SIDE_CHANGE'],
      answers: ['accept_staged', 'keep_inherited', 'restage'],
      answer: { answerId: 'a7', answer: 'keep_inherited', reason: 'stay inside', at: 'x' },
      open: false,
    });
    show(validation(answered));
    expect(screen.getByTestId('review-status-S02').textContent).toContain(t('rc3_state_review_status_clear'));
    expect(screen.getByTestId('review-answered-i1').textContent).toContain('stay inside');
    expect(screen.queryByTestId('review-form-i1')).toBeNull();
    fireEvent.click(screen.getByTestId('review-change-i1'));
    fireEvent.click(screen.getByTestId('review-answer-i1-accept_staged'));
    fireEvent.change(screen.getByTestId('review-reason-i1'), { target: { value: 'the story moves her' } });
    fireEvent.click(screen.getByTestId('review-send-i1'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toMatchObject({ answer: 'accept_staged', supersedes: 'a7' });
  });

  it('lists a demoted change as a note that does not block; answering it supersedes nothing', async () => {
    fetchMock.mockResolvedValue({ ok: true, status: 200, json: async () => ({}) });
    const note = item({
      rules: ['SIDE_CHANGE'],
      answers: ['accept_staged', 'keep_inherited', 'restage'],
      answer: { answerId: 'demotion-1', answer: 'accept_staged', reason: 'S1', at: 'x' },
      open: false,
      demoted: { stage: 'S1', rules: ['SIDE_CHANGE'], answerId: 'demotion-1' },
    });
    show(validation(note));
    expect(screen.getByTestId('review-notes-S02').textContent).toContain(t('rc3_state_review_note_demoted'));
    expect(screen.queryByTestId('review-answered-i1')).toBeNull();
    fireEvent.click(screen.getByTestId('review-change-i1'));
    fireEvent.click(screen.getByTestId('review-answer-i1-keep_inherited'));
    fireEvent.change(screen.getByTestId('review-reason-i1'), { target: { value: 'no' } });
    fireEvent.click(screen.getByTestId('review-send-i1'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).supersedes).toBeNull();
  });

  it('keeps a re-stage answer out of "needs your answer" until the next run', () => {
    show(validation(item({ answer: { answerId: 'a1', answer: 'restage', reason: 'redo', at: 'x' }, open: true })));
    expect(screen.getByTestId('review-status-S02').textContent).toContain(t('rc3_state_review_status_restage'));
    expect(screen.queryByTestId('review-open-S02')).toBeNull();
    expect(screen.getByTestId('review-closed-S02')).toBeTruthy();
    expect(screen.queryByTestId('review-form-i1')).toBeNull();
  });

  it('shows a scene that could not be checked with no answers (C-3)', () => {
    show(validation(item({ kind: 'engine', rules: ['ENGINE_ERROR'], answers: ['keep_inherited', 'restage'], staged: null })));
    expect(screen.getByTestId('review-status-S02').textContent).toBe(t('rc3_state_review_badge_unchecked'));
    expect(screen.getByTestId('review-S02').textContent).toContain(t('rc3_state_review_status_unchecked'));
    expect(screen.queryByTestId('review-form-i1')).toBeNull();
    expect(screen.queryByTestId('review-change-i1')).toBeNull();
  });

  it('shows the review read-only when answers are off here, or without the direction as loaded', () => {
    config = { stateReview: { enabled: false, accept: false, notAcceptable: [] } };
    show(validation(item()));
    expect(screen.queryByTestId('review-form-i1')).toBeNull();
    expect(screen.getByTestId('review-off-S02').textContent).toContain(t('rc3_state_review_refused_off'));
    cleanup();
    config = { stateReview: ON };
    show(validation(item()), null);
    expect(screen.queryByTestId('review-form-i1')).toBeNull();
    expect(screen.getByTestId('review-sentence-i1')).toBeTruthy();
  });

  it('shows each choice as an option card that says what it does, and marks the chosen one (E4a polish)', () => {
    show(validation(item({ rules: ['SIDE_CHANGE'], answers: ['accept_staged', 'keep_inherited', 'restage'] })));
    const group = screen.getByRole('radiogroup', { name: t('rc3_state_review_choose') });
    const radios = screen.getAllByRole('radio');
    expect(group.contains(radios[0])).toBe(true);
    expect(radios.map((r) => r.getAttribute('aria-checked'))).toEqual(['false', 'false', 'false']);
    // An action's "keep" says the action is left out; each card explains itself.
    expect(radios[0].textContent).toContain(t('rc3_state_review_help_keep_event'));
    expect(radios[1].textContent).toContain(t('rc3_state_review_help_accept'));
    fireEvent.click(radios[1]);
    expect(radios.map((r) => r.getAttribute('aria-checked'))).toEqual(['false', 'true', 'false']);
  });

  it('opens the reason only after a choice is made, labelled for screen readers', () => {
    show(validation(item()));
    const box = () => screen.getByTestId('review-reason-box-i1').closest('[data-state]');
    expect(box()?.getAttribute('data-state')).toBe('closed');
    fireEvent.click(screen.getByTestId('review-answer-i1-keep_inherited'));
    expect(box()?.getAttribute('data-state')).toBe('open');
    expect(screen.getByLabelText(t('rc3_state_review_reason'))).toBe(screen.getByTestId('review-reason-i1'));
  });

  it('words a starting-state change for the next scene, and shows shots as people say them', () => {
    show(
      validation(
        item({ kind: 'departure', attribute: 'posture', rules: ['CT07'], inherited: 'standing', staged: 'lying',
          answers: ['accept_staged', 'keep_inherited', 'restage'] }),
        item({ id: 'i2', shot: 'S02_SH012' })
      )
    );
    expect(screen.getByTestId('review-answer-i1-keep_inherited').textContent).toContain(t('rc3_state_review_help_keep_start'));
    expect(screen.getByTestId('review-sentence-i2').textContent).toContain(interpolate(t('rc3_state_review_shot'), { shot: '12' }));
    expect(screen.getByTestId('review-sentence-i2').textContent).not.toContain('SH012');
  });

  it('keeps every rule code inside "Technical details"', () => {
    show(validation(item()));
    const card = screen.getByTestId('review-item-i1');
    const details = screen.getByTestId('review-details-i1');
    expect(card.textContent).toContain('NOT_REACHABLE');
    expect((card.textContent ?? '').replace(details.textContent ?? '', '')).not.toMatch(/[A-Z]{3,}_[A-Z]/);
  });

  it('drops accepting when the server cannot take it', () => {
    config = { stateReview: { ...ON, accept: false } };
    show(validation(item({ rules: ['SIDE_CHANGE'], answers: ['accept_staged', 'keep_inherited', 'restage'] })));
    expect(screen.queryByTestId('review-answer-i1-accept_staged')).toBeNull();
    expect(screen.getByTestId('review-answer-i1-keep_inherited')).toBeTruthy();
  });
});
