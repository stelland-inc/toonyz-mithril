// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- an invented story and what the page makes of it, not UI copy */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import type { PositionQuestion, PositionReview } from '@/lib/rc3/positionReview';
import type { Rc3Direction } from '../../services/firestore/types';

let config: { positionReview?: boolean } | null = null;
vi.mock('@/lib/rc3/useRc3Config', () => ({ useRc3Config: () => config }));

import { PositionReviewPanel } from './PositionReviewPanel';
import { usePositionReview } from '../hooks/usePositionReview';

const t = (key: TranslationKey) => translate(key, 'ko');
const IDS = { projectId: 'p1', runId: 'r1', directionId: 'd1' };
const DOORWAY = { zone: null, doorway: 'front_door', label: 'Front door' };
const INSIDE = { zone: 'z_in', doorway: null, label: 'Inside the flat' };
const HALL = { zone: 'z_hall', doorway: null, label: 'Corridor' };
const nameOf = (id: string) => ({ C_MINA: '미나' })[id] ?? id;

function question(over: Partial<PositionQuestion> = {}): PositionQuestion {
  return {
    id: 'q1', basis: 'b1', sceneId: 'S03', shotId: 'S03_SH01', when: 'start', what: 'place', who: 'C_MINA', label: '',
    moments: [{ shotId: 'S03_SH01', when: 'start' }],
    direction: { value: DOORWAY, words: ['미나가 문턱에 서 있다.'] },
    staging: { value: INSIDE },
    nearby: [{ at: 'after', shotId: 'S03_SH01', when: 'end', value: INSIDE }],
    script: [{ beatId: 'B1', text: '미나가 문을 연다.', names: true }, { beatId: 'B2', text: '비가 온다.', names: false }],
    options: [
      { id: 'o1', value: DOORWAY, from: ['direction'], targets: ['staging', 'direction'] },
      { id: 'o2', value: INSIDE, from: ['staging', 'after'], targets: ['direction'] },
    ],
    choices: [INSIDE, HALL, DOORWAY], state: 'open', holds: true, decision: null, ...over,
  };
}
const review = (questions: PositionQuestion[], over: Partial<PositionReview> = {}): PositionReview => ({
  directionDigest: 'dg', questions, notes: [], compared: ['S03_SH01'], notCompared: [], unsure: [], holding: questions.filter((q) => q.holds).length, ...over,
});
const fetchMock = vi.fn();
const replies = (...all: Array<{ status?: number; body: unknown }>) =>
  all.forEach(({ status = 200, body }) => fetchMock.mockResolvedValueOnce({ ok: status < 400, status, json: async () => body }));
const direction = (over: Partial<Rc3Direction> = {}) =>
  ({ id: 'd1', status: 'ready', direction: { shots: [] }, directionDigest: 'dg', sceneGraphDigest: 'dg', ...over }) as unknown as Rc3Direction;

function Page({ of = direction() }: { of?: Rc3Direction }) {
  const read = usePositionReview('p1', 'r1', of);
  return read.enabled ? <PositionReviewPanel ids={IDS} read={read} nameOf={nameOf} onOpenShot={() => {}} /> : <p>off</p>;
}
const show = (of?: Rc3Direction) => render(<LanguageProvider><Page of={of} /></LanguageProvider>);
const sent = (call: number) => JSON.parse(fetchMock.mock.calls[call][1].body);

beforeEach(() => {
  config = { positionReview: true };
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(cleanup);

describe('PositionReviewPanel', () => {
  it('reads nothing while the server has it off, or while the direction is not finished', () => {
    config = {};
    show();
    config = { positionReview: true };
    show(direction({ status: 'running' }));
    expect(screen.getAllByText('off')).toHaveLength(2);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('shows what each side says, the script line about that person, and picks nothing beforehand', async () => {
    replies({ body: review([question()]) });
    show();
    const card = await screen.findByTestId('position-q1');
    expect(card.textContent).toContain('미나: 어디에 있나요?');
    expect(card.textContent).toContain('미나가 문턱에 서 있다.');
    expect(card.textContent).toContain('미나가 문을 연다.');
    expect(card.textContent).not.toContain('비가 온다.');
    expect(card.textContent).not.toMatch(/C_MINA|z_in|front_door|S03_SH01/);
    expect(card.querySelectorAll('input:checked')).toHaveLength(0);
    expect((screen.getByTestId('position-send-q1') as HTMLButtonElement).disabled).toBe(true);
  });

  it('asks which part to correct, and sends the value with it', async () => {
    replies({ body: review([question()]) }, { body: review([question({ state: 'waiting', decision: { decisionId: 'x', choice: 'value', value: DOORWAY, words: '', target: 'staging' } })]) });
    show();
    fireEvent.click(await screen.findByTestId('position-option-q1-0'));
    const send = screen.getByTestId('position-send-q1') as HTMLButtonElement;
    expect(send.disabled).toBe(true);
    fireEvent.click(screen.getByTestId('position-target-q1-staging'));
    fireEvent.click(send);
    await waitFor(() => expect(screen.getByTestId('position-answer-q1').textContent).toContain('Front door'));
    expect(fetchMock.mock.calls[1][0]).toBe('/api/rc3-approvals/direction/position-review/decision');
    expect(sent(1)).toEqual({ ...IDS, directionDigest: 'dg', questionId: 'q1', basis: 'b1', supersedes: null, choice: 'value', value: DOORWAY, target: 'staging' });
    expect(screen.queryByTestId('position-form-q1')).toBeNull();
  });

  it('needs no choice of part where only the words can be wrong', async () => {
    replies({ body: review([question()]) }, { body: review([]) });
    show();
    fireEvent.click(await screen.findByTestId('position-option-q1-1'));
    fireEvent.click(screen.getByTestId('position-send-q1'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(sent(1)).toMatchObject({ choice: 'value', value: INSIDE, target: 'direction' });
  });

  it('takes the producer\'s own words, or a value nobody told', async () => {
    replies({ body: review([question()]) }, { body: review([question()]) }, { body: review([question()]) });
    show();
    fireEvent.click(await screen.findByTestId('position-other-q1'));
    fireEvent.change(screen.getByRole('textbox'), { target: { value: ' 문 옆 벽에 기대어 있다 ' } });
    fireEvent.click(screen.getByTestId('position-target-q1-direction'));
    fireEvent.click(screen.getByTestId('position-send-q1'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(sent(1)).toMatchObject({ choice: 'words', words: '문 옆 벽에 기대어 있다', target: 'direction' });
    expect(screen.getByTestId('position-form-q1').textContent).toContain(t('rc4_positions_other_list'));
    fireEvent.change(document.querySelector('select')!, { target: { value: '0' } });
    fireEvent.click(screen.getByTestId('position-send-q1'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
    expect(sent(2)).toMatchObject({ choice: 'value', value: HALL, target: 'direction' });
  });

  it('sends no words typed before another answer was picked', async () => {
    replies({ body: review([question()]) }, { body: review([]) });
    show();
    fireEvent.click(await screen.findByTestId('position-other-q1'));
    fireEvent.change(screen.getByRole('textbox'), { target: { value: '누워 있다' } });
    fireEvent.click(screen.getByTestId('position-option-q1-1'));
    fireEvent.click(screen.getByTestId('position-send-q1'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(sent(1).words).toBeUndefined();
  });

  const jun = (over: Partial<PositionQuestion> = {}) => question({ id: 'q2', basis: 'b2', who: 'C_JUN', group: 'q1', ...over });
  const waiting = (q: PositionQuestion): PositionQuestion => ({ ...q, state: 'waiting', holds: false, decision: { decisionId: `d-${q.id}`, choice: 'value', value: DOORWAY, words: '', target: 'staging' } });

  it('asks differences of one cause together, and gives each its own answer', async () => {
    const [a, b] = [question({ group: 'q1' }), jun()];
    replies({ body: review([a, b], { holding: 1 }) }, { body: review([waiting(a), b]) }, { body: review([waiting(a), waiting(b)], { holding: 0 }) });
    show();
    expect((await screen.findByTestId('position-group-q1')).textContent).toContain(interpolate(t('rc4_positions_group_title'), { count: '2' }));
    expect(screen.getByTestId('positions-count').textContent).toBe(interpolate(t('rc4_positions_title'), { count: '1' }));
    expect(screen.getByTestId('position-group-q1').querySelectorAll('input:checked')).toHaveLength(0);
    const send = screen.getByTestId('position-group-send-q1') as HTMLButtonElement;
    expect(send.disabled).toBe(true);
    fireEvent.click(screen.getByTestId('position-group-q1-direction'));
    fireEvent.click(send);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
    expect(sent(1)).toEqual({ ...IDS, directionDigest: 'dg', questionId: 'q1', basis: 'b1', supersedes: null, choice: 'value', value: DOORWAY, target: 'staging' });
    expect(sent(2)).toMatchObject({ directionDigest: 'dg', questionId: 'q2', basis: 'b2', value: DOORWAY, target: 'staging' });
    await waitFor(() => expect(screen.queryByTestId('position-group-send-q1')).toBeNull());
  });

  it.each([
    ['its content', { basis: 'b2-new' }, {}],
    ['an answer somebody else gave', { decision: { decisionId: 'x9', choice: 'later', value: null, words: '', target: null } }, {}],
    ['the direction', {}, { directionDigest: 'dg2' }],
  ])('never answers what was not on the screen: %s changed after the first answer', async (_what, member, whole) => {
    const [a, b] = [question({ group: 'q1' }), jun()];
    replies({ body: review([a, b], { holding: 1 }) }, { body: { ...review([waiting(a), { ...b, ...member } as typeof b], { holding: 1 }), ...whole } });
    show();
    fireEvent.click(await screen.findByTestId('position-group-q1-direction'));
    fireEvent.click(screen.getByTestId('position-group-send-q1'));
    expect((await screen.findByRole('alert')).textContent).toBe(t('rc4_positions_refused_changed'));
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId('position-q1').dataset.state).toBe('waiting');
  });

  it('never picks an answer for a second person whose difference is the same', async () => {
    const same = { basis: 'b-same' };
    const [a, b, c, d] = [question({ group: 'q1', ...same }), jun(same), jun({ id: 'q3', group: 'q3', ...same }), jun({ id: 'q4', group: 'q3', ...same })];
    replies({ body: review([a, b, c, d], { holding: 2 }) }, { body: review([waiting(a), b, c, d], { holding: 2 }) }, { body: review([waiting(a), waiting(b), c, d], { holding: 1 }) });
    show();
    fireEvent.click(await screen.findByTestId('position-group-q1-direction'));
    fireEvent.click(screen.getByTestId('position-group-send-q1'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
    await waitFor(() => expect(screen.queryByTestId('position-group-send-q1')).toBeNull());
    expect(screen.getByTestId('position-group-q3').querySelectorAll('input:checked')).toHaveLength(0);
    expect((screen.getByTestId('position-group-send-q3') as HTMLButtonElement).disabled).toBe(true);
  });

  it('keeps the answers of a group that were taken when a later one is refused, and skips those given before', async () => {
    const [a, b, c] = [waiting(question({ group: 'q1' })), jun(), jun({ id: 'q3', basis: 'b3' })];
    const open = { ...a, holds: true };
    replies({ body: review([open, b, c], { holding: 1 }) }, { body: review([open, waiting(b), c], { holding: 1 }) }, { status: 403, body: {} });
    show();
    fireEvent.click(await screen.findByTestId('position-group-q1-staging'));
    fireEvent.click(screen.getByTestId('position-group-send-q1'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
    expect([sent(1).questionId, sent(2).questionId]).toEqual(['q2', 'q3']);
    expect(sent(1)).toMatchObject({ value: INSIDE, target: 'direction' });
    expect((await screen.findByTestId('position-q2')).dataset.state).toBe('waiting');
  });

  it('offers no answer for a whole group where one side has no value to take', async () => {
    replies({ body: review([question({ group: 'q1' }), jun({ options: [{ id: 'o1', value: DOORWAY, from: ['direction'], targets: ['staging', 'direction'] }] })]) });
    show();
    await screen.findByTestId('position-group-q1');
    expect(screen.queryByTestId('position-group-q1-staging')).toBeNull();
    expect(screen.getByTestId('position-group-q1-direction')).toBeTruthy();
  });

  it('says which side stands alone, and what the direction says beside it', async () => {
    replies({ body: review([question({ outOfLine: 'direction', nearby: [{ at: 'after', shotId: 'S03_SH01', when: 'end', value: INSIDE, said: HALL }] })]) });
    show();
    expect((await screen.findByTestId('position-alone-q1')).textContent).toBe(t('rc4_positions_alone_direction'));
    expect(screen.getByTestId('position-q1').textContent).toContain(interpolate(t('rc4_positions_near_said'), { value: 'Corridor' }));
  });

  it('calls a place by its short name, keeps the whole description beside it, and sends the place as it is', async () => {
    const bed = { zone: 'Z_BED', doorway: null, label: 'Display corner up a step, with beds and wardrobes', shown: '침대 코너', named: true };
    const lift = { zone: 'Z_LIFT', doorway: null, label: 'Lift lobby beyond one of the grey steel doors', shown: 'Lift lobby', named: false };
    replies({ body: review([question({ direction: { value: bed, words: [] }, staging: { value: lift },
      options: [{ id: 'o1', value: bed, from: ['direction', 'before'], targets: ['staging'] }, { id: 'o2', value: lift, from: ['staging'], targets: ['direction'] }],
      choices: [bed, lift, { ...lift, zone: 'Z_STOCK', label: 'Stockroom beyond the other door', shown: 'Stockroom' }] })]) });
    show();
    const card = await screen.findByTestId('position-q1');
    expect(card.textContent).toContain('A. 침대 코너');
    expect(card.textContent).not.toContain(bed.label);
    expect(card.textContent).toContain('B. Lift lobby');
    expect(card.textContent).toContain(lift.label);
    const listed = [...screen.getByTestId('position-list-q1').querySelectorAll('option')].map((o) => o.textContent);
    expect(listed.slice(1)).toEqual(['Stockroom beyond the other door']);
    fireEvent.click(screen.getByTestId('position-option-q1-0'));
    replies({ body: review([]) });
    fireEvent.click(screen.getByTestId('position-send-q1'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(sent(1)).toMatchObject({ choice: 'value', target: 'staging' });
    expect(sent(1).value).toEqual({ zone: 'Z_BED', doorway: null, label: bed.label }); // the server refuses anything else in it
  });

  it('asks where somebody is who only left the picture, and lets another place be corrected in the blocking', async () => {
    replies({ body: review([question({ when: 'end', outOfSight: true, direction: { value: null, words: ['미나가 화면 밖으로 뛰어간다.'] },
      options: [{ id: 'o2', value: INSIDE, from: ['staging', 'before'], targets: ['direction'] }] })]) });
    show();
    const card = await screen.findByTestId('position-q1');
    expect(card.textContent).toContain('미나: 어디에 있나요?');
    expect(card.textContent).toContain(t('rc4_positions_out_of_sight'));
    expect(card.textContent).not.toContain(t('rc4_positions_not_said'));
    fireEvent.click(screen.getByTestId('position-other-q1').querySelector('input') ?? screen.getByTestId('position-other-q1'));
    fireEvent.change(await screen.findByTestId('position-list-q1'), { target: { value: '0' } });
    fireEvent.click(screen.getByTestId('position-target-q1-staging'));
    replies({ body: review([]) });
    fireEvent.click(screen.getByTestId('position-send-q1'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(sent(1)).toMatchObject({ choice: 'value', value: HALL, target: 'staging' });
  });

  it('lists what could not be checked in plain words, also when nothing is asked', async () => {
    const item = { who: ['C_MINA'], label: '', said: null, staging: null, shots: ['S03_SH01', 'S03_SH02'] };
    replies({ body: review([], { unchecked: [
      { ...item, what: 'place', why: 'name', name: '다락' }, { ...item, what: 'door', why: 'name', name: '뒷문' },
      { ...item, what: 'present', why: 'passing', name: '' }, { ...item, what: 'place', why: 'no_field', name: '' },
      { ...item, what: 'door', why: 'moving', name: '', label: '현관문', staging: 'closed' },
      { ...item, what: 'posture', why: 'own_words', name: '', said: '쪼그려 앉음', staging: 'standing' }, { ...item, what: 'door', why: 'told_twice', name: '', label: '현관문' },
      { ...item, what: 'screen_side', why: 'near', name: '', said: 'left', staging: 'center' }, { ...item, what: 'in_picture', why: 'when_seen', name: '', said: 'later', staging: 'yes' },
      { ...item, what: 'present', why: 'outside', name: '' }, { ...item, what: 'place', why: 'moving', name: '' },
      { ...item, what: 'place', why: 'which_door', name: '' }, { ...item, what: 'present', why: 'half_told', name: '' }, { ...item, what: 'present', why: 'set_aside', name: '' },
      { ...item, what: 'place', why: 'out_of_sight', name: '', staging: 'Mat' }] }) });
    show();
    const list = await screen.findByTestId('positions-unchecked');
    const rows = [...list.querySelectorAll('li')].map((li) => li.textContent);
    expect(rows).toHaveLength(15);
    expect(rows[5]).toContain('쪼그려 앉음');
    expect(rows[5]).toContain(t('rc4_positions_posture_standing'));
    expect(rows[0]).toContain('다락');
    expect(rows[1]).toContain('뒷문');
    expect(rows[2]).toContain('미나');
    expect(rows[4]).toContain('현관문');
    expect(rows[7]).toContain(t('rc4_positions_side_center'));
    expect(rows[14]).toContain('Mat');
    expect(new Set(rows).size).toBe(15);
    expect(list.textContent).not.toMatch(/C_MINA|S03_SH0|no_field|closed|own_words|standing|told_twice|center|when_seen|out_of_sight/);
  });

  it('never lets an older read replace a newer answer', async () => {
    replies({ body: review([question()]) });
    const page = show();
    await screen.findByTestId('position-q1');
    let late: (value: unknown) => void = () => {};
    fetchMock.mockReturnValueOnce(new Promise((resolve) => { late = resolve; }));
    page.rerender(<LanguageProvider><Page of={direction({ sceneGraphs: {} })} /></LanguageProvider>);
    replies({ body: review([question({ state: 'postponed', decision: { decisionId: 'x1', choice: 'later', value: null, words: '', target: null } })]) });
    fireEvent.click(screen.getByTestId('position-later-q1'));
    await waitFor(() => expect(screen.getByTestId('position-q1').dataset.state).toBe('postponed'));
    late({ ok: true, status: 200, json: async () => review([question()]) });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.getByTestId('position-q1').dataset.state).toBe('postponed');
  });

  it('keeps the questions when reading them again fails', async () => {
    replies({ body: review([question()]) }, { status: 503, body: {} });
    const page = show();
    await screen.findByTestId('position-q1');
    page.rerender(<LanguageProvider><Page of={direction({ sceneGraphs: {} })} /></LanguageProvider>);
    expect(await screen.findByTestId('positions-failed')).toBeTruthy();
    expect(screen.getByTestId('position-q1')).toBeTruthy();
  });

  it('leaves the reply about an earlier version of the direction out', async () => {
    replies({ body: review([question()]) });
    const page = show();
    await screen.findByTestId('position-q1');
    let late: (value: unknown) => void = () => {};
    fetchMock.mockReturnValueOnce(new Promise((resolve) => { late = resolve; }));
    fireEvent.click(screen.getByTestId('position-later-q1'));
    replies({ body: review([question({ id: 'q9' })]) });
    page.rerender(<LanguageProvider><Page of={direction({ directionDigest: 'd9' })} /></LanguageProvider>);
    await screen.findByTestId('position-q9');
    late({ ok: true, status: 200, json: async () => review([question()]) });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.getByTestId('position-q9')).toBeTruthy();
  });

  it('says which shots can no longer be compared, and what to do', async () => {
    replies({ body: review([], { notCompared: ['S01_SH02', 'S01_SH03'], unsure: ['S01_SH02'] }) });
    show();
    const shot = (n: string) => interpolate(t('rc3_shot_label'), { scene: '1', shot: n });
    expect((await screen.findByTestId('positions-unsure')).textContent).toBe(interpolate(t('rc4_positions_unsure'), { shots: shot('2') }));
    expect(screen.getByTestId('positions-not-compared').textContent).toBe(interpolate(t('rc4_positions_not_compared'), { shots: shot('3') }));
  });

  it('puts a question off, says both mean the same, and names the answer it replaces', async () => {
    const later = question({ state: 'postponed', decision: { decisionId: 'x1', choice: 'later', value: null, words: '', target: null } });
    const same = question({ state: 'settled', holds: false, decision: { decisionId: 'x2', choice: 'both_fit', value: null, words: '', target: null } });
    replies({ body: review([question()]) }, { body: review([later]) }, { body: review([same]) });
    show();
    fireEvent.click(await screen.findByTestId('position-later-q1'));
    await waitFor(() => expect(screen.getByTestId('position-q1').dataset.state).toBe('postponed'));
    expect(sent(1)).toMatchObject({ choice: 'later', supersedes: null });
    fireEvent.click(screen.getByTestId('position-same-q1'));
    fireEvent.click(screen.getByTestId('position-send-q1'));
    await waitFor(() => expect(screen.getByTestId('positions-count').textContent).toBe(t('rc4_positions_none')));
    expect(sent(2)).toMatchObject({ choice: 'both_fit', supersedes: 'x1' });
    fireEvent.click(screen.getByTestId('position-change-q1'));
    expect(screen.getByTestId('position-form-q1')).toBeTruthy();
  });

  it('reads again when the question changed meanwhile, and says why an answer was refused', async () => {
    replies({ body: review([question()]) }, { status: 409, body: { code: 'question_changed' } }, { body: review([]) }); // and it is gone now
    show();
    fireEvent.click(await screen.findByTestId('position-later-q1'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
    expect((await screen.findByRole('alert')).textContent).toBe(t('rc4_positions_refused_changed'));
  });

  it('says what was not compared and what could not be recorded, and offers a retry when it cannot be read', async () => {
    replies({ status: 500, body: {} }, { body: review([], { notCompared: ['S01_SH02'], notes: [{ shotId: 'S03_SH01', who: 'C_MINA', text: '난간에 기댐' }] }) });
    show();
    fireEvent.click(await screen.findByText(t('rc4_positions_retry')));
    expect((await screen.findByTestId('positions-not-compared')).textContent).toBe(
      interpolate(t('rc4_positions_not_compared'), { shots: interpolate(t('rc3_shot_label'), { scene: '1', shot: '2' }) }));
    expect(screen.getByTestId('positions-notes').textContent).toContain('미나: 난간에 기댐');
  });

  it('never shows another version\'s questions', async () => {
    replies({ body: review([question()]) }, { body: review([]) });
    const page = show();
    await screen.findByTestId('position-q1');
    page.rerender(<LanguageProvider><Page of={direction({ directionDigest: 'dg2' })} /></LanguageProvider>);
    expect(screen.queryByTestId('position-q1')).toBeNull();
    await waitFor(() => expect(screen.getByTestId('positions-count').textContent).toBe(t('rc4_positions_none')));
  });
});
