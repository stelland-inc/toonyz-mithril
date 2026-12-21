// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { PLACE_PLAN_POLL_MS, useRc3PlacePlan } from '../hooks/useRc3PlacePlan';
import type { PlacePicture, PlacePlanView, PlaceSummary } from '../utils/placePlanApi';
import { PlacePlanCard } from './PlacePlanCard';

const t = (key: Parameters<typeof translate>[0], values: Record<string, string> = {}) => interpolate(translate(key, 'en'), values);
const picture = (view: 'in' | 'back', imageRef: string | null = null, outOfDate = false) => ({ view, imageRef, outOfDate });

const STUDIO: PlaceSummary = {
  place: 'L1', workedOut: false, label: { en: 'Studio' }, basis: 'stated', quote: '', paragraph: '',
  things: [
    { id: 'bed', label: { en: 'bed', ko: 'bed-ko' }, look: 'narrow, wooden', where: 'left', basis: 'stated', quote: 'She sat on her narrow wooden bed.', paragraph: 'P0001' },
    { id: 'desk', label: { en: 'desk' }, look: '', where: 'far', basis: 'guess' },
  ],
  opensOnto: [{ id: 'front', label: { en: 'front door' }, kind: 'door', to: 'X_HALL', toLabel: { en: 'corridor' }, opens: 'out', basis: 'guess' }],
  pictures: [picture('in'), picture('back')],
};
const HALL: PlaceSummary = {
  ...STUDIO, place: 'X_HALL', workedOut: true, label: { en: 'corridor' }, things: [],
  opensOnto: [{ ...STUDIO.opensOnto[0], to: 'L1', toLabel: { en: 'Studio' }, opens: 'in' }],
};
const draws = ['L1', 'X_HALL'].flatMap((room) => [{ room, view: 'in' as const }, { room, view: 'back' as const }]);
const view = (patch: Partial<PlacePlanView> = {}): PlacePlanView => ({
  plan: null, pictures: null, open: [], planUsd: 0.2, pictureUsd: 0.07,
  groups: [{ group: ['L1'], version: 1, places: [STUDIO, HALL], toDraw: draws }], ...patch,
});

const fetchMock = vi.fn();
const answer = (data: unknown, status = 200) => ({ ok: status < 400, status, json: async () => data });
const calls = (method: string) => fetchMock.mock.calls.filter(([, init]) => (init?.method ?? 'GET') === method);
const bodyOf = (call: unknown[]) => JSON.parse((call[1] as RequestInit).body as string);

function Page({ place = 'L1', on = true }: { place?: string; on?: boolean }) {
  const plan = useRc3PlacePlan('p1', on, 'r1');
  return <PlacePlanCard place={place} plan={plan} />;
}
const show = (props = {}) => render(<LanguageProvider><Page {...props} /></LanguageProvider>);

beforeEach(() => {
  localStorage.setItem('language_override', 'en');
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe('PlacePlanCard', () => {
  it('lists what is here by wall, says what the story states, and opens its sentence', async () => {
    fetchMock.mockResolvedValue(answer(view()));
    show();
    expect(await screen.findByText('bed')).toBeTruthy();
    expect(screen.getByText(t('rc3_pplan_where_left'))).toBeTruthy();
    expect(screen.getByText(t('rc3_pplan_opens_out', { name: 'front door', place: 'corridor' }))).toBeTruthy();
    expect(screen.queryByText(STUDIO.things[0].quote!)).toBeNull();
    fireEvent.click(screen.getByText(t('rc3_pplan_story')));
    expect(screen.getByText(STUDIO.things[0].quote!)).toBeTruthy();
    // the space behind the door is folded under its place, and nothing on the page is an ID or a measure
    expect(screen.getByText(t('rc3_pplan_behind', { name: 'corridor' }))).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/X_HALL|L1\b|\d+(\.\d+)? ?m\b/);
  });

  it('shows the picture a place had until its own are drawn, then offers to draw them again at their price', async () => {
    fetchMock.mockResolvedValue(answer(view({ pictureUsd: 0.1 })));
    function Before() {
      const plan = useRc3PlacePlan('p1', true, 'r1', 'flat webtoon');
      return <PlacePlanCard place="L1" plan={plan} before="https://old/place.png" />;
    }
    render(<LanguageProvider><Before /></LanguageProvider>);
    expect(await screen.findByText(t('rc3_pplan_before'))).toBeTruthy();
    expect(screen.queryByText(t('rc3_pplan_no_picture'))).toBeNull();
    cleanup();
    const drawn = (room: PlaceSummary) => ({ ...room, pictures: [picture('in', 'https://new/in.png'), picture('back', 'https://new/back.png')] });
    fetchMock.mockResolvedValue(answer(view({ pictureUsd: 0.1, groups: [{ group: ['L1'], version: 1, places: [drawn(STUDIO), drawn(HALL)], toDraw: [] }] })));
    render(<LanguageProvider><Before /></LanguageProvider>);
    fireEvent.click(await screen.findByText(t('rc3_pplan_draw_again', { count: '4', cost: '0.40' })));
    expect(screen.queryByText(t('rc3_pplan_before'))).toBeNull();
    await waitFor(() => expect(calls('POST')).toHaveLength(1));
    expect(bodyOf(calls('POST')[0])).toMatchObject({ place: 'L1', rooms: ['L1', 'X_HALL'], count: 4, estimateUsd: 0.4, projectStyle: 'flat webtoon' });
  });

  it('approves the place as it stands, once its pictures are there', async () => {
    const at = (approval: PlaceSummary['approval']) => ({ group: ['L1'], version: 2, places: [{ ...STUDIO, approval }, HALL], toDraw: [] });
    fetchMock.mockResolvedValue(answer(view({ groups: [at('not_drawn')] })));
    show();
    expect(await screen.findByText(t('rc3_pplan_approve_after'))).toBeTruthy();
    expect(screen.queryByText(t('rc3_pplan_approve'))).toBeNull();
    cleanup();
    fetchMock.mockImplementation(async (_url, init) => answer(init?.method === 'POST' ? at('approved') : view({ groups: [at('waiting')] })));
    show();
    fireEvent.click(await screen.findByText(t('rc3_pplan_approve')));
    expect(await screen.findByText(t('rc3_pplan_approved'))).toBeTruthy();
    expect(String(calls('POST')[0][0])).toMatch(/\/approve$/);
    expect(bodyOf(calls('POST')[0])).toEqual({ projectId: 'p1', place: 'L1' });
  });

  describe('what a look at a picture found', () => {
    const drawn = (checks: Array<PlacePicture['check']>, outOfDate = false, more: Partial<PlacePlanView> = {}) =>
      view({
        groups: [{ group: ['L1'], version: 2, toDraw: [], places: [
          { ...STUDIO, opensOnto: [], approval: 'waiting', pictures: [
            { ...picture('in', 'https://new/in.png', outOfDate), check: checks[0] }, { ...picture('back', 'https://new/back.png', outOfDate), check: checks[1] },
          ] },
        ] }],
        ...more,
      });
    const bed = STUDIO.things[0].label;

    it.each(['en', 'ko'] as const)('says in plain words what differs, and says it again beside the approval (%s)', async (language) => {
      localStorage.setItem('language_override', language);
      const said = (key: Parameters<typeof translate>[0], values: Record<string, string> = {}) => interpolate(translate(key, language), values);
      fetchMock.mockResolvedValue(answer(drawn([
        { status: 'differs', findings: [
          { kind: 'front', thing: bed, unsure: false }, { kind: 'more_doors', thing: null, unsure: false },
          { kind: 'straight', thing: bed, unsure: true }, { kind: 'more_things', thing: null, unsure: true },
        ] },
        { status: 'ok', findings: [] },
      ])));
      show();
      const name = language === 'ko' ? 'bed-ko' : 'bed';
      expect(await screen.findByText(said('rc3_pplan_found_front', { name }))).toBeTruthy();
      expect(screen.getByText(said('rc3_pplan_found_more_doors'))).toBeTruthy();
      expect(screen.getByText(said('rc3_pplan_found_unsure', { name }))).toBeTruthy();
      expect(screen.getByText(said('rc3_pplan_found_unsure', { name: said('rc3_pplan_whole_things') }))).toBeTruthy();
      expect(screen.getByText(said('rc3_pplan_check_differs'))).toBeTruthy();
      expect(screen.getByText(said('rc3_pplan_check_ok'))).toBeTruthy();
      // it is said before the yes, and the yes can still be given
      expect(screen.getByText(said('rc3_pplan_approve_differs'))).toBeTruthy();
      expect((screen.getByText(said('rc3_pplan_approve')).closest('button') as HTMLButtonElement).disabled).toBe(false);
      expect(document.body.textContent).not.toMatch(/\{name\}|more_|unsure/);
    });

    it('says which picture nobody looked at, and which has another angle', async () => {
      fetchMock.mockResolvedValue(answer(drawn([{ status: 'unchecked', findings: [] }, { status: 'missed', findings: [] }])));
      show();
      expect(await screen.findByText(t('rc3_pplan_check_none'))).toBeTruthy();
      expect(screen.getByText(t('rc3_pplan_check_missed'))).toBeTruthy();
      cleanup();
      // drawn before pictures were looked at: said only where they are looked at now
      fetchMock.mockResolvedValue(answer(drawn([undefined, undefined], false, { looksAtPictures: true })));
      show();
      expect(await screen.findAllByText(t('rc3_pplan_check_none'))).toHaveLength(2);
      expect(screen.getByText(t('rc3_pplan_approve_hint'))).toBeTruthy();
      cleanup();
      fetchMock.mockResolvedValue(answer(drawn([undefined, undefined])));
      show();
      expect(await screen.findByText(t('rc3_pplan_approve_hint'))).toBeTruthy();
      expect(screen.queryByText(t('rc3_pplan_check_none'))).toBeNull();
    });

    it('says nothing of a picture whose list changed since: it is out of date', async () => {
      fetchMock.mockResolvedValue(answer(drawn([{ status: 'differs', findings: [{ kind: 'front', thing: bed, unsure: false }] }, { status: 'ok', findings: [] }], true)));
      show();
      expect(await screen.findAllByText(t('rc3_pplan_out_of_date'))).toHaveLength(2);
      expect(screen.queryByText(t('rc3_pplan_check_differs'))).toBeNull();
      expect(screen.queryByText(t('rc3_pplan_found_front', { name: 'bed' }))).toBeNull();
    });
  });

  it('asks for nothing and shows nothing while off, or for a place it does not know', async () => {
    show({ on: false });
    expect(fetchMock).not.toHaveBeenCalled();
    cleanup();
    fetchMock.mockResolvedValue(answer(view()));
    const { container } = show({ place: 'L9' });
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(container.querySelector('section')).toBeNull();
  });

  it('works the places out on a press, then follows it until it is done', async () => {
    vi.useFakeTimers();
    let now = view({ groups: [], open: ['L1'] });
    fetchMock.mockImplementation(async (_url: string, init?: RequestInit) => {
      if (init?.method !== 'POST') return answer(now);
      now = view({ groups: [], open: ['L1'], plan: { status: 'running' } });
      return answer({ outcome: 'started' });
    });
    show();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByText(t('rc3_pplan_empty'))).toBeTruthy();
    fireEvent.click(screen.getByText(t('rc3_pplan_make', { cost: '0.20' })));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(bodyOf(calls('POST')[0])).toEqual({ projectId: 'p1', runId: 'r1', estimateUsd: 0.2 });
    expect(screen.getByText(t('rc3_pplan_working'))).toBeTruthy();
    now = view({ plan: { status: 'done' } });
    await act(async () => { await vi.advanceTimersByTimeAsync(PLACE_PLAN_POLL_MS); });
    expect(screen.getByText('bed')).toBeTruthy();
    const reads = calls('GET').length;
    await act(async () => { await vi.advanceTimersByTimeAsync(PLACE_PLAN_POLL_MS * 3); });
    expect(calls('GET').length).toBe(reads);
  });

  it('changes one thing in place, keeping its name in the other language', async () => {
    const changed = { ...view().groups[0], places: [{ ...STUDIO, things: [{ ...STUDIO.things[0], label: { en: 'bunk', ko: 'bed-ko' } }] }, HALL] };
    fetchMock.mockImplementation(async (_url: string, init?: RequestInit) => answer(init?.method === 'PATCH' ? changed : view()));
    show();
    fireEvent.click(await screen.findByLabelText(t('rc3_pplan_edit', { name: 'bed' })));
    fireEvent.change(screen.getByLabelText(t('rc3_pplan_name')), { target: { value: 'bunk' } });
    fireEvent.click(screen.getByLabelText(t('rc3_pplan_save')));
    expect(await screen.findByText('bunk')).toBeTruthy();
    expect(bodyOf(calls('PATCH')[0])).toEqual({ projectId: 'p1', place: 'L1', op: 'edit', target: 'bed', values: { label: { en: 'bunk', ko: 'bed-ko' } } });
  });

  it('turns a door the other way and takes a thing out; a refusal is told in plain words', async () => {
    fetchMock.mockImplementation(async (_url: string, init?: RequestInit) =>
      init?.method === 'PATCH' ? answer({ code: 'does_not_fit' }, 409) : answer(view()));
    show();
    fireEvent.click((await screen.findAllByText(t('rc3_pplan_other_way')))[0]);
    expect((await screen.findByRole('alert')).textContent).toBe(t('rc3_pplan_fail_fit'));
    expect(bodyOf(calls('PATCH')[0])).toMatchObject({ op: 'edit', target: 'front', values: { opens: 'in' } });
    fireEvent.click(screen.getByLabelText(t('rc3_pplan_remove', { name: 'desk' })));
    await waitFor(() => expect(calls('PATCH').length).toBe(2));
    expect(bodyOf(calls('PATCH')[1])).toMatchObject({ op: 'remove', target: 'desk' });
  });

  it('draws only this place and the spaces behind its doors, for the count it says', async () => {
    const other = { room: 'L2', view: 'in' as const };
    const old = { ...STUDIO, pictures: [picture('in', 'https://in.png', true), picture('back', 'https://back.png', true)] };
    fetchMock.mockImplementation(async (_url: string, init?: RequestInit) =>
      init?.method === 'POST' ? answer({ code: 'paid_action_cancelled' }, 409)
        : answer(view({ groups: [{ group: ['L1', 'L2'], version: 2, places: [old, HALL], toDraw: [...draws, other] }] })));
    show();
    const redraw = await screen.findByText(t('rc3_pplan_redraw', { count: '4', cost: '0.28' }));
    expect(screen.getAllByText(t('rc3_pplan_out_of_date')).length).toBe(2);
    await act(async () => { fireEvent.click(redraw); });
    expect(calls('POST')[0][0]).toBe('/api/rc3-place-plan/pictures');
    expect(bodyOf(calls('POST')[0])).toEqual({ projectId: 'p1', place: 'L1', rooms: ['L1', 'X_HALL'], count: 4, estimateUsd: 0.28 });
    expect(screen.queryByRole('alert')).toBeNull(); // they said no to the price: nothing failed
  });

  it('says how far the drawing is and that drawn pictures are kept when it stops', async () => {
    fetchMock.mockResolvedValue(answer(view({ pictures: { status: 'running', done: 1, count: 4, places: ['L1', 'X_HALL'] } })));
    show();
    expect(await screen.findByText(t('rc3_pplan_drawing', { done: '1', count: '4' }))).toBeTruthy();
    expect((screen.getByLabelText(t('rc3_pplan_edit', { name: 'bed' })) as HTMLButtonElement).disabled).toBe(true);
    cleanup();
    fetchMock.mockResolvedValue(answer(view({ pictures: { status: 'failed', places: ['L1'] } })));
    show();
    expect((await screen.findByRole('alert')).textContent).toBe(t('rc3_pplan_fail_draw'));
  });
});
