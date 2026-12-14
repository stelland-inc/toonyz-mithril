// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- Korean values stand in for record data (synthetic cast), not UI copy */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import type { PicturePin } from '@/lib/rc4/picturePins';
import { NO_EFFECTS, type Step3DirectionState, type Step3Effects } from '@/lib/rc4/step3Impact';
import { useRc3Step3Records } from '../hooks/useRc3Step3Records';
import { usePicturePins } from '../hooks/usePicturePins';
import { useStep3Impact } from '../hooks/useStep3Impact';
import { FakeStep3Store, ageState, fact, person } from '../utils/step3RecordsFake.testkit';
import { Step3CharacterRecords } from './Step3CharacterRecords';

/**
 * CC-14: the Step 3 page says what an approval there changes later. Against the Step 3 routes' fake, a small fake of the
 * pin route, and a fake of the impact route that answers as CC-3 would: the direction was made from version 1 of each
 * person; a person approved again since is "changed".
 */

type Lang = 'en' | 'ko';
const t = (key: TranslationKey, lang: Lang = 'en') => translate(key, lang);
const design = (ko: string) => fact('design', { ko }, { by: 'owner:u1' });
const suggestion = (ko: string) => fact('suggested', { ko });
const look = (outfit = design('앞치마')) => ({
  apparentAge: design('45세'), hairColour: design('검은 머리'), hairStyle: design('단정히 묶은 머리'),
  eyes: design('검은 눈'), build: design('보통 체형'), outfit,
});

let store: FakeStep3Store;
let pins: PicturePin[];
let impactStatus: number;
let used: Record<string, number>;

function Harness({
  effects,
  direction,
  state,
  fixedImpact,
}: {
  effects: Step3Effects;
  direction: string | null;
  state?: Step3DirectionState;
  fixedImpact?: boolean;
}) {
  const records = useRc3Step3Records('proj1', true);
  const picturePins = usePicturePins('proj1', effects.pins, effects.crops);
  const impact = useStep3Impact('proj1', 'run1', direction, effects.staleness, records.decided);
  return (
    <Step3CharacterRecords
      records={records}
      pins={effects.pins ? picturePins : undefined}
      pictureOf={effects.pins ? (cardId) => (cardId === 'card_mira' ? 'https://cdn/mira.png' : null) : undefined}
      effects={effects}
      impact={fixedImpact ? { status: 'changed', changed: ['chr_mira'], used: { chr_mira: 1, chr_dogyeom: 1 } } : impact}
      direction={state ?? (direction !== null ? 'inUse' : 'none')}
    />
  );
}

function show(
  effects: Step3Effects,
  {
    lang = 'en',
    direction = 'dir1',
    state,
    fixedImpact,
  }: { lang?: Lang; direction?: string | null; state?: Step3DirectionState; fixedImpact?: boolean } = {}
) {
  window.localStorage.setItem('language_override', lang);
  return render(
    <LanguageProvider>
      <Harness effects={effects} direction={direction} state={state} fixedImpact={fixedImpact} />
    </LanguageProvider>
  );
}

async function fetchAll(input: RequestInfo | URL, init?: RequestInit) {
  const url = String(input);
  if (url.startsWith('/api/rc4-picture-pins')) return new Response(JSON.stringify({ pins }));
  if (url.startsWith('/api/rc4-step3-impact')) {
    if (impactStatus !== 200) return new Response(JSON.stringify({ code: 'x' }), { status: impactStatus });
    const changed = Object.entries(used)
      .filter(([key, version]) => store.records.get(key)?.approvedVersion !== version)
      .map(([key]) => key);
    return new Response(JSON.stringify({ status: changed.length > 0 ? 'changed' : 'current', changed, used }));
  }
  return store.fetch(url, init);
}

const fetched = () => (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls.map((c) => String(c[0]));
const cardOf = async (name: string) => (await screen.findByRole('heading', { name })).closest('article') as HTMLElement;

beforeEach(() => {
  store = new FakeStep3Store('u1');
  store.add(person('chr_mira', { ko: '미라', en: 'Mira' }, [ageState('st_now', 'middle_aged', look(), 'card_mira')]), {
    approved: true,
  });
  store.add(
    person('chr_dogyeom', { ko: '도겸', en: 'Dogyeom' }, [ageState('st_now', 'young_adult', look(suggestion('후드티')), null)]),
    { approved: true }
  );
  pins = [];
  impactStatus = 200;
  used = { chr_mira: 1, chr_dogyeom: 1 };
  vi.stubGlobal('fetch', vi.fn(fetchAll));
  window.localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('CC-14 off: the page is as before', () => {
  it('with no effect on, no panel, no person line, and the impact route is never asked', async () => {
    show(NO_EFFECTS);
    await cardOf('Mira');
    expect(screen.queryByTestId('step3-downstream')).toBeNull();
    expect(screen.queryByTestId('step3-person-impact')).toBeNull();
    expect(fetched().some((u) => u.startsWith('/api/rc4-step3-impact'))).toBe(false);
    expect(screen.getByTestId('step3-records-intro').textContent).toBe(t('rc3_s3rec_intro'));
  });

  it('with an effect on, the intro no longer says approvals change nothing sent', async () => {
    show({ ...NO_EFFECTS, labels: true });
    await cardOf('Mira');
    expect(screen.getByTestId('step3-records-intro').textContent).toBe(t('rc3_s3fx_intro'));
  });

  it('without the effects props at all (an older caller), the same', async () => {
    function Bare() {
      const records = useRc3Step3Records('proj1', true);
      return <Step3CharacterRecords records={records} />;
    }
    window.localStorage.setItem('language_override', 'en');
    render(
      <LanguageProvider>
        <Bare />
      </LanguageProvider>
    );
    await cardOf('Mira');
    expect(screen.queryByTestId('step3-downstream')).toBeNull();
  });
});

describe('CC-14: the direction later steps use (CC-3 on)', () => {
  const staleness = { ...NO_EFFECTS, staleness: true };

  it('a direction made from the people as approved now is said to be up to date, and each person it used says so', async () => {
    show(staleness);
    const line = await screen.findByTestId('step3-fx-direction');
    await waitFor(() => expect(line.dataset.state).toBe('current'));
    expect(line.textContent).toBe(t('rc3_s3fx_direction_current'));
    const mira = await cardOf('Mira');
    expect(within(mira).getByTestId('step3-person-impact').dataset.impact).toBe('used');
    expect(within(mira).getByTestId('step3-person-impact').textContent).toBe(interpolate(t('rc3_s3fx_person_used'), { version: 1 }));
    expect(fetched()).toContain('/api/rc4-step3-impact?projectId=proj1&runId=run1&directionId=dir1');
  });

  it('before approving a change the person is warned; after approving, the direction is out of date and names them', async () => {
    show(staleness);
    const card = await cardOf('Dogyeom');
    await waitFor(() => expect(within(card).getByTestId('step3-person-impact').dataset.impact).toBe('used'));
    fireEvent.click(within(card).getAllByRole('button', { name: t('rc3_s3rec_accept') })[0]);
    await waitFor(() => expect(within(card).getByTestId('step3-person-impact').dataset.impact).toBe('wouldChange'));
    expect(within(card).getByTestId('step3-person-impact').textContent).toBe(
      interpolate(t('rc3_s3fx_person_would_change'), { version: 1 })
    );
    fireEvent.click(within(card).getByRole('button', { name: t('rc3_s3rec_approve_version') }));
    await waitFor(() => expect(screen.getByTestId('step3-fx-direction').dataset.state).toBe('changed'));
    const line = screen.getByTestId('step3-fx-direction');
    expect(line.getAttribute('role')).toBe('alert');
    expect(within(line).getByTestId('step3-fx-direction-names').textContent).toBe(
      interpolate(t('rc3_s3fx_direction_changed_names'), { names: 'Dogyeom' })
    );
    expect(line.textContent).toContain(t('rc3_s3fx_direction_changed_action'));
    expect(within(card).getByTestId('step3-person-impact').textContent).toBe(t('rc3_s3fx_person_changed'));
    // The other person is still said as used.
    expect(within(await cardOf('Mira')).getByTestId('step3-person-impact').dataset.impact).toBe('used');
  });

  it('a changed record the page cannot name (an item) is still said, without a name', async () => {
    used = { chr_mira: 1, obj_lamp: 1 };
    show(staleness);
    const line = await screen.findByTestId('step3-fx-direction');
    await waitFor(() => expect(line.dataset.state).toBe('changed'));
    expect(within(line).getByTestId('step3-fx-direction-names').textContent).toBe(t('rc3_s3fx_direction_changed_someone'));
  });

  it('review L-1: named people and a record the page cannot name are said as the names "and others"', async () => {
    used = { chr_dogyeom: 0, obj_lamp: 1 };
    show(staleness);
    const line = await screen.findByTestId('step3-fx-direction');
    await waitFor(() => expect(line.dataset.state).toBe('changed'));
    expect(within(line).getByTestId('step3-fx-direction-names').textContent).toBe(
      interpolate(t('rc3_s3fx_direction_changed_names_more'), { names: 'Dogyeom' })
    );
  });

  it('review M-1: while the directions are read, nothing is said about them and nothing is asked', async () => {
    show(staleness, { direction: null, state: 'reading' });
    await cardOf('Mira');
    expect(screen.getByTestId('step3-downstream')).toBeTruthy();
    expect(screen.queryByTestId('step3-fx-direction')).toBeNull();
    expect(screen.queryByTestId('step3-person-impact')).toBeNull();
    expect(fetched().some((u) => u.startsWith('/api/rc4-step3-impact'))).toBe(false);
  });

  it('review M-1: an approved direction the later steps leave out is said as such, not as "no direction"', async () => {
    show(staleness, { direction: null, state: 'dropped', fixedImpact: true });
    const line = await screen.findByTestId('step3-fx-direction');
    expect(line.dataset.state).toBe('dropped');
    expect(line.textContent).toBe(t('rc3_s3fx_direction_dropped'));
    expect(screen.queryByTestId('step3-person-impact')).toBeNull();
  });

  it('with no direction in use yet, the page says so and asks nothing', async () => {
    show(staleness, { direction: null });
    expect((await screen.findByTestId('step3-fx-direction')).textContent).toBe(t('rc3_s3fx_direction_none'));
    expect(screen.queryByTestId('step3-person-impact')).toBeNull();
    expect(fetched().some((u) => u.startsWith('/api/rc4-step3-impact'))).toBe(false);
  });

  it('a verdict not known is a quiet line and no person is warned', async () => {
    used = {};
    // The fake says current with nothing used; make it unknown.
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
        String(input).startsWith('/api/rc4-step3-impact')
          ? new Response(JSON.stringify({ status: 'unknown', changed: [], used: {} }))
          : fetchAll(input, init)
      )
    );
    show(staleness);
    const line = await screen.findByTestId('step3-fx-direction');
    await waitFor(() => expect(line.dataset.state).toBe('unknown'));
    expect(line.textContent).toBe(t('rc3_s3fx_direction_unknown'));
    expect(screen.queryByTestId('step3-person-impact')).toBeNull();
  });

  it('a failed read says nothing about the direction (never "up to date")', async () => {
    impactStatus = 500;
    show(staleness);
    await cardOf('Mira');
    await waitFor(() => expect(fetched().some((u) => u.startsWith('/api/rc4-step3-impact'))).toBe(true));
    expect(screen.queryByTestId('step3-fx-direction')).toBeNull();
    expect(screen.queryByTestId('step3-person-impact')).toBeNull();
  });
});

describe('CC-14: approved looks that still need the writer (CC-1, CC-2 on)', () => {
  it('lists each approved look without an approved picture, and says shots wait', async () => {
    show({ ...NO_EFFECTS, pins: true });
    const line = await screen.findByTestId('step3-fx-looks');
    expect(line.dataset.state).toBe('waiting');
    expect(within(line).getByTestId('step3-fx-looks-pictures').textContent).toBe(
      interpolate(t('rc3_s3fx_looks_need_picture'), { looks: 'Dogyeom, Mira' })
    );
    expect(line.textContent).toContain(t('rc3_s3fx_looks_wait'));
    expect(screen.queryByTestId('step3-fx-direction')).toBeNull();
  });

  it('with no look approved yet, no looks line at all (never "every approved look is ready")', async () => {
    store = new FakeStep3Store('u1');
    store.add(person('chr_mira', { ko: '미라', en: 'Mira' }, [ageState('st_now', 'middle_aged', look(), 'card_mira')]));
    show({ ...NO_EFFECTS, pins: true });
    await cardOf('Mira');
    expect(await screen.findByTestId('step3-downstream')).toBeTruthy();
    expect(screen.queryByTestId('step3-fx-looks')).toBeNull();
  });

  it('a pinned picture with crops on still needs crops; with all done the line says ready', async () => {
    pins = [{ recordKey: 'chr_mira', stateKey: 'st_now', version: 1, cardId: 'card_mira', imageRef: 'https://cdn/mira.png' }];
    store.records.delete('chr_dogyeom');
    show({ ...NO_EFFECTS, pins: true, crops: true });
    await waitFor(() => expect(screen.getByTestId('step3-fx-looks-crops').textContent).toBe(
      interpolate(t('rc3_s3fx_looks_need_crops'), { looks: 'Mira' })
    ));
    cleanup();
    pins = [{ ...pins[0], crops: { cut: null, decision: { status: 'whole', cutId: null, imageRef: 'i', refs: {} }, usable: true } }];
    show({ ...NO_EFFECTS, pins: true, crops: true });
    await waitFor(() => expect(screen.getByTestId('step3-fx-looks').dataset.state).toBe('ready'));
    expect(screen.getByTestId('step3-fx-looks').textContent).toBe(t('rc3_s3fx_looks_ready_crops'));
  });
});

describe('CC-14: the fold says one line per effect that runs, and only those', () => {
  it('every effect on: one line each, in order', async () => {
    const all: Step3Effects = { pins: true, crops: true, staleness: true, voices: true, videoPlanLook: true, labels: true, castIntegrity: true };
    show(all);
    const fold = await screen.findByTestId('step3-fx-details');
    expect(within(fold).getAllByRole('listitem').map((li) => li.dataset.testid)).toEqual([
      'step3-fx-effect-staleness', 'step3-fx-effect-pins', 'step3-fx-effect-crops', 'step3-fx-effect-castIntegrity',
      'step3-fx-effect-labels', 'step3-fx-effect-videoPlanLook', 'step3-fx-effect-voices',
    ]);
    expect(fold.tagName).toBe('DETAILS');
    expect((fold as HTMLDetailsElement).open).toBe(false);
  });

  it('one effect on (voices): its line alone, no direction or looks line', async () => {
    show({ ...NO_EFFECTS, voices: true });
    const fold = await screen.findByTestId('step3-fx-details');
    expect(within(fold).getAllByRole('listitem').map((li) => li.textContent)).toEqual([t('rc3_s3fx_effect_voices')]);
    expect(screen.queryByTestId('step3-fx-direction')).toBeNull();
    expect(screen.queryByTestId('step3-fx-looks')).toBeNull();
  });

  it('with CC-3 off, no direction line in any direction state, and no person line', async () => {
    for (const state of ['none', 'dropped', 'inUse'] as const) {
      show({ ...NO_EFFECTS, voices: true }, { direction: state === 'inUse' ? 'dir1' : null, state, fixedImpact: true });
      await screen.findByTestId('step3-fx-details');
      expect(screen.queryByTestId('step3-fx-direction')).toBeNull();
      expect(screen.queryByTestId('step3-person-impact')).toBeNull();
      cleanup();
    }
  });

  it('in Korean, the panel, the direction line and the person line are in Korean', async () => {
    show({ ...NO_EFFECTS, staleness: true, voices: true }, { lang: 'ko' });
    const panel = await screen.findByTestId('step3-downstream');
    expect(within(panel).getByRole('heading', { name: t('rc3_s3fx_title', 'ko') })).toBeTruthy();
    await waitFor(() => expect(within(panel).getByTestId('step3-fx-direction').textContent).toBe(t('rc3_s3fx_direction_current', 'ko')));
    expect(within(panel).getByText(t('rc3_s3fx_details', 'ko'))).toBeTruthy();
    expect(within(await cardOf('미라')).getByTestId('step3-person-impact').textContent).toBe(
      interpolate(t('rc3_s3fx_person_used', 'ko'), { version: 1 })
    );
  });
});
