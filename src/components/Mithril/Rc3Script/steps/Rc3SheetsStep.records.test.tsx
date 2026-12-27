// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- Korean names stand in for story glossary data (QA-S1 synthetic cast), not UI copy */
import fs from 'fs';
import path from 'path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ToastProvider } from '@/hooks/use-toast';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { installFakeIntersectionObserver } from '../components/fakeIntersectionObserver';
import type { Rc3SheetRow } from '../utils/sheets';
import { FakeStep3Store, ageState, fact, person } from '../utils/step3RecordsFake.testkit';

/**
 * Stream G wave 1 (S3-201, M1-9): the page switch. The server sends `step3Records` (its switch ANDed with the
 * foundation switch). Off, whatever every other switch says, the records hook is asked for nothing, nothing is read and
 * no records section is drawn, so the existing card page is as it was (its equality with the page of the base commit is
 * checked once, outside this file: the X-F packet's switch-off evidence). On, each character's record is the card beside
 * its picture (owner, 2026-12-19: one card per character, never a second list of them), with what comes next above.
 *
 * The page harness is the M1-8 page tests' own (`Rc3SheetsStep.glossaryFields.test.tsx`), with QA-S1's synthetic cast.
 */

const records = vi.hoisted(() => ({ calls: [] as Array<[string | null, boolean]> }));
vi.mock('../hooks/useRc3Step3Records', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../hooks/useRc3Step3Records')>();
  return {
    ...actual,
    useRc3Step3Records: (projectId: string | null, enabled: boolean) => {
      records.calls.push([projectId, enabled]);
      return actual.useRc3Step3Records(projectId, enabled);
    },
  };
});

const page = vi.hoisted(() => ({
  draws: [] as string[],
  rows: [] as unknown[],
  sameEntity: undefined as unknown,
  glossary: null as unknown,
  config: null as Record<string, unknown> | null,
  identityList: null as unknown,
  identityArgs: [] as unknown[][],
  upstream: {} as Record<string, unknown>,
  voiceBible: false,
  voiceProfiles: [] as unknown[],
}));
vi.mock('@/lib/rc3/useRc3Config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/useRc3Config')>();
  return { ...actual, useRc3Config: () => page.config, useRc3ProjectConfig: () => page.config };
});
vi.mock('../hooks/useRc3Identity', () => ({
  useRc3Identity: (...args: unknown[]) => (page.identityArgs.push(args), {
    list: page.identityList,
    busy: [],
    error: null,
    cut: async () => {},
    decide: async () => {},
    saveRecord: async () => {},
  }),
}));
vi.mock('./useRc3Step', () => ({
  useRc3Step: () => ({
    projectId: 'proj1',
    enabled: true,
    approver: { id: 'u1', name: 'PD' },
    stageIdOf: (key: string) => ({ 'rc3-script': 40, 'rc3-sheets': 41, 'rc3-direction': 42, 'rc3-storyboard': 43 })[key],
    goToStage: () => {},
    rc3Selection: { partIndex: null, runId: null, directionId: null, storyboardId: null },
    setRc3Selection: () => {},
  }),
}));
vi.mock('../hooks/useRc3Upstream', () => ({ useRc3Upstream: () => page.upstream }));
vi.mock('../hooks/useRc3Sheets', () => ({
  MAX_REFERENCES: 4,
  rowKey: (r: { kind: string; id: string }) => `${r.kind}:${r.id}`,
  useRc3Sheets: () => ({
    rows: page.rows,
    loading: false,
    creating: false,
    error: null,
    states: {},
    styleText: 'webtoon style',
    refresh: async () => {},
    createEntries: async () => {},
    draw: async (r: { id: string }) => void page.draws.push(r.id),
    defaultPrompt: () => 'default prompt',
    nextDrawing: (row: { referenceImageRefs: string[] }) => ({
      promptText: 'default prompt', edited: false, prompt: 'default prompt', references: row.referenceImageRefs, anchor: null,
      identity: { status: 'none' }, notSent: [],
    }),
    saveDescription: async () => {},
    descriptionUnchanged: () => true,
    savePrompt: async () => {},
    rebuildPrompt: async () => {},
    unsavedPrompt: () => null,
    addReferences: async () => {},
    removeReference: async () => {},
    removeAndDraw: async () => {},
    restore: async () => {},
    restoring: null,
    restoreError: null,
    linkOrphan: async () => {},
    ...(page.sameEntity !== undefined ? { sameEntity: page.sameEntity } : {}),
  }),
}));
vi.mock('../hooks/useRc3Glossary', () => ({ useRc3Glossary: () => page.glossary }));
vi.mock('../hooks/useRc3Voices', () => ({
  useRc3Voices: () => ({
    picks: {},
    loaded: true,
    voiceFor: (id: string) => ({ voiceId: `auto-${id}`, picked: false }),
    pick: () => {},
  }),
}));
vi.mock('../hooks/useRc3StyleProfile', () => ({ useRc3StyleProfile: () => ({ profile: null, save: async () => {} }) }));
vi.mock('../hooks/useRc3SeriesAssets', () => ({
  useRc3SeriesAssets: () => ({ assets: null, busy: null, error: null, offerFor: () => null, reuseFor: () => null, referenceFor: () => null, apply: async () => false }),
}));
vi.mock('@/lib/rc3/rc3VoiceBible', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/rc3VoiceBible')>();
  return { ...actual, isRc3VoiceBibleEnabled: () => page.voiceBible };
});
vi.mock('../hooks/useRc3VoiceProfiles', () => ({ useRc3VoiceProfiles: () => page.voiceProfiles }));
vi.mock('../components/VoiceCastPanel', () => ({ VoiceCastPanel: () => <div data-testid="voice-cast" /> }));
vi.mock('../components/RoomReviewPanel', () => ({
  RoomReviewPanel: (p: { backgroundId: string }) => <div data-testid={`room-review-${p.backgroundId}`} />,
}));

import Rc3SheetsStep from './Rc3SheetsStep';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'en');

function row(kind: Rc3SheetRow['kind'], id: string, label: string): Rc3SheetRow {
  return {
    kind, id, label, description: '', glossaryDescription: null, prompt: null, promptSourceKo: null, promptBasis: null,
    referenceImageRefs: [], sheetDrawnAt: null, docId: `doc_${id}`, imageRef: null, inGlossary: true, currentDraw: null,
    history: [],
  };
}
const ROWS = [row('character', 'C_HAYUN_PRESENT', '하윤'), row('character', 'C_MIRA_PRESENT', '미라'), row('background', 'L_SCHOOL', '학교')];

/** Every boolean switch the page can read from the server config, read from the type's own source. */
function serverConfig(on: boolean, step3Records: boolean): Record<string, unknown> {
  const source = fs.readFileSync(path.join(process.cwd(), 'src/lib/rc3/useRc3Config.ts'), 'utf8');
  const body = source.slice(source.indexOf('export interface Rc3ServerConfig'), source.indexOf('let cached'));
  const keys = Array.from(body.matchAll(/^\s+(\w+)\??:\s*boolean;/gm), (m) => m[1]);
  expect(keys).toContain('step3Records');
  return {
    qualityProfile: 'rc3.v4',
    ...Object.fromEntries(keys.map((key) => [key, on])),
    step3Records,
    stateReview: { enabled: on, accept: on, notAcceptable: [] },
  };
}

const run = { id: 'run00001' };
let fetchMock: ReturnType<typeof vi.fn>;

function show(config: Record<string, unknown> | null, rows: Rc3SheetRow[] = ROWS) {
  page.rows = rows;
  page.config = config;
  page.identityList = { rows: [], records: {}, findings: [] };
  page.upstream = { runs: [run], run, runTags: {}, directions: [], direction: null, storyboards: [], storyboard: null, frames: [] };
  window.localStorage.setItem('language_override', 'en');
  return render(
    <LanguageProvider>
      <ToastProvider>
        <Rc3SheetsStep />
      </ToastProvider>
    </LanguageProvider>
  );
}

const recordReads = () => fetchMock.mock.calls.filter(([url]) => String(url).includes('rc3-step3-records'));

beforeEach(() => {
  installFakeIntersectionObserver();
  records.calls = [];
  window.localStorage.clear();
  fetchMock = vi.fn(async (url: RequestInfo | URL) =>
    String(url).includes('rc3-step3-records')
      ? new Response(JSON.stringify({ records: [], more: false, questions: [], available: { read: true, change: true, approve: false, answer: false } }), { status: 200 })
      : new Response('{}', { status: 200 })
  );
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('the page switch (step3Records)', () => {
  it.each([
    ['every other switch off', false],
    ['every other switch on', true],
  ])('off, with %s: nothing is read and no records section is drawn', async (_name, others) => {
    show(serverConfig(others, false));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(records.calls.length).toBeGreaterThan(0);
    expect(records.calls.every(([, enabled]) => enabled === false)).toBe(true);
    expect(recordReads()).toEqual([]);
    expect(screen.queryByTestId('step3-records')).toBeNull();
    expect(screen.queryByText(t('rc3_s3rec_title'))).toBeNull();
    expect(screen.getAllByText('하윤').length).toBeGreaterThan(0); // the existing cards are there
  });

  it('a config the page could not read counts as off', async () => {
    show(null);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(records.calls.every(([, enabled]) => enabled === false)).toBe(true);
    expect(recordReads()).toEqual([]);
    expect(screen.queryByTestId('step3-records')).toBeNull();
  });

  it('on: the next step is said above the characters, for the project of the page', async () => {
    show(serverConfig(false, true));
    const bar = await screen.findByTestId('character-cards-bar');
    expect(records.calls.some(([project, enabled]) => project === 'proj1' && enabled)).toBe(true);
    expect(recordReads().map(([url]) => String(url))).toContain('/api/rc3-step3-records?projectId=proj1');
    const list = screen.getByRole('navigation', { name: t('rc3_sheets_title') });
    expect(bar.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getAllByText('하윤').length).toBeGreaterThan(0);
  });

  it('on: the Places tab shows nothing of the character cards', async () => {
    show(serverConfig(false, true));
    await screen.findByTestId('character-cards-bar');
    act(() => screen.getByRole('button', { name: new RegExp(t('rc3_sheets_backgrounds')) }).click());
    expect(screen.queryByTestId('character-cards-bar')).toBeNull();
  });

  it('the art style and voices have no tab of their own', async () => {
    show(serverConfig(false, true));
    const bar = await screen.findByTestId('character-cards-bar');
    const tabs = screen.getByRole('button', { name: new RegExp(t('rc3_sheets_backgrounds')) }).parentElement as HTMLElement;
    expect(bar).toBeTruthy();
    expect(tabs.textContent).not.toContain(t('rc3_step3_guide_art_style'));
    expect(tabs.textContent).not.toContain(t('rc3_step3_guide_voices_label'));
  });
});

describe('cards before drawings (owner, 19 Dec 2026)', () => {
  const full = Object.fromEntries(
    ['apparentAge', 'hairColour', 'hairStyle', 'eyes', 'build', 'outfit'].map((field) => [field, fact('design', { en: field }, { by: 'owner:u1' })])
  );
  let store: FakeStep3Store;
  const submits = () => fetchMock.mock.calls.filter(([url]) => String(url).includes('prop-design/orchestrator/submit'));
  beforeEach(() => {
    page.draws.length = 0;
    store = new FakeStep3Store('u1');
    store.startAllowed = false;
    store.add(person('chr_hayun', { en: 'Hayun' }, [ageState('st_h', 'teenager', full)]));
    store.add(person('chr_mira', { en: 'Mira' }, [ageState('st_m', 'teenager', {})]));
    store.uses = { chr_hayun: { st_h: ['C_HAYUN_PRESENT'] }, chr_mira: { st_m: ['C_MIRA_PRESENT'] } };
    fetchMock.mockImplementation(async (url: RequestInfo | URL, init?: RequestInit) =>
      String(url).startsWith('/api/rc3-step3-records') ? store.fetch(url, init) : new Response('{}', { status: 200 })
    );
  });
  const drawButton = (id: string) =>
    within(document.querySelector(`[data-fix-id="sheet:${id}"]`) as HTMLElement).getByRole('button', { name: t('rc3_sheets_draw') }) as HTMLButtonElement;

  it('each character has one card, beside its picture; nobody is drawn before their card is approved', async () => {
    show(serverConfig(false, true));
    await waitFor(() => expect(screen.getAllByTestId('character-card')).toHaveLength(2));
    expect(screen.queryByTestId('step3-person')).toBeNull(); // never the same person a second time
    expect(screen.queryByTestId('step3-cast')).toBeNull();
    expect(drawButton('C_HAYUN_PRESENT').disabled).toBe(true);
    expect(drawButton('C_HAYUN_PRESENT').title).toBe(t('rc3_card_draw_locked'));
    fireEvent.click(within(document.querySelector('[data-fix-id="sheet:C_HAYUN_PRESENT"]') as HTMLElement).getByTestId('character-card-approve'));
    await waitFor(() => expect(drawButton('C_HAYUN_PRESENT').disabled).toBe(false));
    expect(page.draws).toEqual([]); // the other card is still open
  });

  it('a picture that is there already can still be drawn again', async () => {
    const rows = [{ ...ROWS[0], imageRef: 'https://cdn/h.png' }, ...ROWS.slice(1)];
    show(serverConfig(false, true), rows);
    await waitFor(() => expect(screen.getAllByTestId('character-card')).toHaveLength(2));
    const article = document.querySelector('[data-fix-id="sheet:C_HAYUN_PRESENT"]') as HTMLElement;
    expect((within(article).getByRole('button', { name: t('rc3_sheets_redraw') }) as HTMLButtonElement).disabled).toBe(false);
  });

  it('the last approval draws everyone without a picture', async () => {
    store.records.get('chr_mira')!.content.states![0].appearance = full;
    show(serverConfig(false, true));
    fireEvent.click(await screen.findByTestId('character-cards-approve-all'));
    await waitFor(() => expect(page.draws).toEqual(['C_HAYUN_PRESENT', 'C_MIRA_PRESENT']));
    expect(store.approvals).toHaveLength(2);
    expect(submits()).toEqual([]); // each drawing goes through the page's own draw
  });

  it('a picture drawn before its card is offered to be drawn again from it; one drawn from it is left alone', async () => {
    store.records.get('chr_mira')!.content.states![0].appearance = full;
    const drawn = (row: Rc3SheetRow, source: object | null): Rc3SheetRow =>
      ({ ...row, imageRef: `https://cdn/${row.id}.png`, currentDraw: { imageRef: 'x', prompt: null, promptSourceKo: null, promptBasis: null, drawnAt: null, references: [], description: null, ...(source && { fromRecord: { schema: 's', source, fallback: null } }) } }) as unknown as Rc3SheetRow;
    const rows = [
      drawn(ROWS[0], null),
      drawn(ROWS[1], { recordKey: 'chr_mira', stateKey: 'st_m', version: 99, digest: null, faceHiddenBy: [] }),
      ...ROWS.slice(2),
    ];
    show({ ...serverConfig(false, true), sheetFromRecord: true }, rows);
    fireEvent.click(await screen.findByTestId('character-cards-approve-all'));
    await waitFor(() => expect(page.draws).toEqual(['C_HAYUN_PRESENT']));
  });

  it('with no guess kept, what is left can still be given to AI, for a cost', async () => {
    store.fill = { status: 'done', guesses: {} } as never;
    show(serverConfig(false, true));
    fireEvent.click(await screen.findByTestId('character-cards-guess'));
    await waitFor(() => expect(store.requests.find((r) => r.path.endsWith('/fill'))?.body).toMatchObject({ guess: true }));
  });

  it('someone who may not fill the cards in is not stopped by them', async () => {
    fetchMock.mockImplementation(async (url: RequestInfo | URL) =>
      new Response(JSON.stringify(String(url).startsWith('/api/rc3-step3-records') ? { ...store.list(), available: { read: true, change: false, approve: false, answer: false, start: false } } : {}), { status: 200 })
    );
    show(serverConfig(false, true));
    await screen.findByTestId('character-cards-bar');
    expect(drawButton('C_MIRA_PRESENT').disabled).toBe(false);
  });

  it('a project the records are not for (403) shows its drawings alone', async () => {
    fetchMock.mockImplementation(async (url: RequestInfo | URL) =>
      String(url).includes('rc3-step3-records') ? new Response(JSON.stringify({ detail: 'forbidden' }), { status: 403 }) : new Response('{}', { status: 200 })
    );
    show(serverConfig(false, true));
    await waitFor(() => expect(screen.queryByTestId('character-cards-bar')).toBeNull());
    expect(screen.getByRole('navigation', { name: t('rc3_sheets_title') })).toBeTruthy();
  });
});

describe('the first time (owner, 19 Dec 2026)', () => {
  it('the cards are made by themselves, an earlier episode\'s are brought in, then the story is read into them once', async () => {
    const store = new FakeStep3Store('u1');
    store.toStart = { records: [person('chr_hayun', { en: 'Hayun' }, [ageState('st_h', 'teenager', {})])], questions: [] };
    store.uses = { chr_hayun: { st_h: ['C_HAYUN_PRESENT'] } };
    store.carryOffers = [{ recordKey: 'chr_hayun', fromProjectId: 'p0', title: 'One', episodeNumber: 1 }];
    fetchMock.mockImplementation(async (url: RequestInfo | URL, init?: RequestInit) =>
      String(url).startsWith('/api/rc3-step3-records') ? store.fetch(url, init) : new Response('{}', { status: 200 })
    );
    show(serverConfig(false, true));
    const posts = () => store.requests.filter((r) => r.method === 'POST').map((r) => r.path.split('/').pop());
    await waitFor(() => expect(posts()).toEqual(['start', 'carry', 'fill']));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 50));
    });
    expect(posts()).toEqual(['start', 'carry', 'fill']);
    expect(store.requests.find((r) => r.path.endsWith('/fill'))!.body).toMatchObject({ guess: false });
  });

  it('a project that has its cards already starts nothing by itself', async () => {
    const store = new FakeStep3Store('u1');
    store.add(person('chr_hayun', { en: 'Hayun' }, [ageState('st_h', 'teenager', {})]));
    store.uses = { chr_hayun: { st_h: ['C_HAYUN_PRESENT'] } };
    fetchMock.mockImplementation(async (url: RequestInfo | URL, init?: RequestInit) =>
      String(url).startsWith('/api/rc3-step3-records') ? store.fetch(url, init) : new Response('{}', { status: 200 })
    );
    show(serverConfig(false, true));
    expect(await screen.findByTestId('character-cards-read')).toBeTruthy();
    expect(store.requests.filter((r) => r.method === 'POST')).toEqual([]);
  });
});

describe('who looks too much alike (S3-207, G-03), on the same switch', () => {
  const HAYUN = {
    recordKey: 'chr_hayun', readable: true, changeable: true, approvedVersion: null, pendingVersion: 1, decisions: 1,
    waiting: ['record', 'state_st_now'], approvedParts: [],
    content: {
      recordKey: 'chr_hayun', kind: 'person', names: { display: { ko: '하윤', en: 'Hayun' }, aliases: [] }, role: null,
      shared: {}, visualReference: null, behaviour: {},
      states: [{ stateKey: 'st_now', kind: 'age', label: { en: 'now' }, ageCategory: 'teenager', modifies: null, appearance: {}, appliesTo: 'ids', sheet: null }],
    },
  };
  const castReads = () => recordReads().filter(([url]) => String(url).includes('/cast'));

  it('off: no cast is read', async () => {
    show(serverConfig(true, false));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(castReads()).toEqual([]);
  });

  it('on: the scenes of the run the page shows are read once the records are there', async () => {
    fetchMock.mockImplementation(async (url: RequestInfo | URL) => {
      const address = String(url);
      if (address.includes('rc3-step3-records/cast')) {
        return new Response(JSON.stringify({ scenes: [{ sceneId: 'S01', number: 1, cast: [{ recordKey: 'chr_hayun', stateKeys: ['st_now'] }] }] }), { status: 200 });
      }
      if (address.includes('rc3-step3-records')) {
        return new Response(JSON.stringify({ records: [HAYUN], more: false, questions: [], available: { read: true, change: true, approve: false, answer: false } }), { status: 200 });
      }
      return new Response('{}', { status: 200 });
    });
    show(serverConfig(false, true));
    await screen.findByTestId('character-cards-bar');
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(castReads().map(([url]) => String(url))).toEqual(['/api/rc3-step3-records/cast?projectId=proj1&runId=run00001']);
  });

  it('S207-R-L3: after an answer is taken, the page reads the cast again, though no record changed shape', async () => {
    const question = {
      name: '하윤', type: 'CHARACTER', role: 'main', from: 'glossary',
      ids: [{ id: 'C_HAYUN_2', ageCategory: 'teenager', why: 'SAME_ID_OTHER_NAME', candidates: [{ recordKey: 'chr_hayun', stateKey: 'st_now', why: 'same_name' }] }],
    };
    let answered = false;
    fetchMock.mockImplementation(async (url: RequestInfo | URL, init?: RequestInit) => {
      const address = String(url);
      if (address.includes('rc3-step3-records/answer') && init?.method === 'POST') {
        answered = true;
        return new Response(JSON.stringify({ outcome: 'written' }), { status: 200 });
      }
      if (address.includes('rc3-step3-records/cast')) return new Response(JSON.stringify({ scenes: [] }), { status: 200 });
      if (address.includes('rc3-step3-records')) {
        return new Response(
          JSON.stringify({ records: [HAYUN], more: false, questions: answered ? [] : [question], available: { read: true, change: true, approve: true, answer: true } }),
          { status: 200 }
        );
      }
      return new Response('{}', { status: 200 });
    });
    show(serverConfig(false, true));
    const panel = await screen.findByTestId('step3-questions');
    await waitFor(() => expect(castReads()).toHaveLength(1));
    act(() => {
      within(panel).getByRole('button', { name: t('rc3_s3rec_q_yes') }).click();
    });
    await waitFor(() => expect(answered).toBe(true));
    await waitFor(() => expect(castReads()).toHaveLength(2));
  });
});

describe('CC-14: what an approval in Step 3 changes later', () => {
  const MIRA = {
    recordKey: 'chr_mira', readable: true, changeable: true, approvedVersion: 1, pendingVersion: null, decisions: 2,
    waiting: [], approvedParts: ['record', 'state_st_now'],
    content: {
      recordKey: 'chr_mira', kind: 'person', names: { display: { ko: '미라', en: 'Mira' }, aliases: [] }, role: null,
      shared: {}, visualReference: null, behaviour: {},
      states: [{ stateKey: 'st_now', kind: 'age', label: { en: 'now' }, ageCategory: 'adult', modifies: null, appearance: {}, appliesTo: 'ids', sheet: null }],
    },
  };
  const impactReads = () => fetchMock.mock.calls.filter(([url]) => String(url).startsWith('/api/rc4-step3-impact'));
  let impactAnswer: Record<string, unknown>;
  let listed: unknown[];
  let answer: ((address: string, init?: RequestInit) => Response | null) | null;
  beforeEach(() => {
    impactAnswer = { status: 'current', changed: [], used: { chr_mira: 1 } };
    listed = [MIRA];
    answer = null;
  });

  function showWith(
    config: Record<string, unknown> | null,
    direction: { id: string } | null,
    more: Partial<typeof page.upstream> = {}
  ) {
    fetchMock.mockImplementation(async (url: RequestInfo | URL, init?: RequestInit) => {
      const address = String(url);
      const own = answer?.(address, init);
      if (own) return own;
      if (address.startsWith('/api/rc4-step3-impact')) {
        return new Response(JSON.stringify(impactAnswer), { status: 200 });
      }
      if (address.includes('rc3-step3-records/cast')) return new Response(JSON.stringify({ scenes: [] }), { status: 200 });
      if (address.includes('rc3-step3-records')) {
        return new Response(
          JSON.stringify({ records: listed, more: false, questions: [], available: { read: true, change: true, approve: true, answer: false } }),
          { status: 200 }
        );
      }
      return new Response('{}', { status: 200 });
    });
    const shown = show(config);
    page.upstream = { ...page.upstream, directions: direction ? [direction] : [], direction, ...more };
    shown.rerender(
      <LanguageProvider>
        <ToastProvider>
          <Rc3SheetsStep />
        </ToastProvider>
      </LanguageProvider>
    );
    return shown;
  }

  it.each([
    ['records on, no CC switch', serverConfig(false, true)],
    ['every boolean switch on, but no step3Effects', serverConfig(true, true)],
    ['CC-3 said, records off', { ...serverConfig(false, false), step3Effects: { staleness: true } }],
  ])('%s: CC-3 is never asked and no direction line is drawn', async (_name, config) => {
    showWith(config, { id: 'dir1' });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 30));
    });
    expect(impactReads()).toEqual([]);
    expect(screen.queryByTestId('step3-fx-direction')).toBeNull();
    expect(screen.queryByTestId('step3-person-impact')).toBeNull();
  });

  it('with CC-3 on and a direction in use: its verdict is asked for this run and direction, and said', async () => {
    showWith({ ...serverConfig(false, true), step3Effects: { staleness: true } }, { id: 'dir1' });
    const line = await screen.findByTestId('step3-fx-direction');
    await waitFor(() => expect(line.dataset.state).toBe('current'));
    expect(impactReads().map(([url]) => String(url))).toContain('/api/rc4-step3-impact?projectId=proj1&runId=run00001&directionId=dir1');
    expect(screen.getByTestId('step3-person-impact').dataset.impact).toBe('used');
  });

  it('with CC-3 on and no direction yet: nothing is asked, and the page says no direction is in use', async () => {
    showWith({ ...serverConfig(false, true), step3Effects: { staleness: true } }, null);
    expect((await screen.findByTestId('step3-fx-direction')).dataset.state).toBe('none');
    expect(impactReads()).toEqual([]);
  });

  it('review M-1: while the directions are not read yet, nothing is said about a direction', async () => {
    showWith({ ...serverConfig(false, true), step3Effects: { staleness: true } }, null, { directionsLoaded: false });
    expect(await screen.findByTestId('step3-downstream')).toBeTruthy();
    expect(screen.queryByTestId('step3-fx-direction')).toBeNull();
    expect(impactReads()).toEqual([]);
  });

  it('a changed record the page cannot read is never named, even when it carries a name', async () => {
    const old = {
      ...MIRA, recordKey: 'chr_old', readable: false, changeable: false,
      content: { ...MIRA.content, recordKey: 'chr_old', names: { display: { ko: '옛', en: 'Old' }, aliases: [] } },
    };
    listed = [MIRA, old];
    impactAnswer = { status: 'changed', changed: ['chr_old'], used: { chr_mira: 1, chr_old: 1 } };
    showWith({ ...serverConfig(false, true), step3Effects: { staleness: true } }, { id: 'dir1' });
    const names = await screen.findByTestId('step3-fx-direction-names');
    expect(names.textContent).toBe(t('rc3_s3fx_direction_changed_someone'));
  });

  it('after an answer or an approval here, the verdict is read again', async () => {
    const question = {
      name: '미라', type: 'CHARACTER', role: 'main', from: 'glossary',
      ids: [{ id: 'C_MIRA_2', ageCategory: 'adult', why: 'SAME_ID_OTHER_NAME', candidates: [{ recordKey: 'chr_mira', stateKey: 'st_now', why: 'same_name' }] }],
    };
    let answered = false;
    answer = (address, init) => {
      if (address.includes('rc3-step3-records/answer') && init?.method === 'POST') {
        answered = true;
        return new Response(JSON.stringify({ outcome: 'written' }), { status: 200 });
      }
      if (address.includes('rc3-step3-records') && !address.includes('/cast')) {
        return new Response(
          JSON.stringify({ records: [MIRA], more: false, questions: answered ? [] : [question], available: { read: true, change: true, approve: true, answer: true } }),
          { status: 200 }
        );
      }
      return null;
    };
    showWith({ ...serverConfig(false, true), step3Effects: { staleness: true } }, { id: 'dir1' });
    await waitFor(() => expect(impactReads().length).toBeGreaterThan(0));
    const before = impactReads().length;
    const panel = await screen.findByTestId('step3-questions');
    act(() => {
      within(panel).getByRole('button', { name: t('rc3_s3rec_q_yes') }).click();
    });
    await waitFor(() => expect(answered).toBe(true));
    await waitFor(() => expect(impactReads().length).toBe(before + 1));
  });

  it('review M-1: an approved direction left out by later steps is said as dropped, and nothing is asked', async () => {
    showWith({ ...serverConfig(false, true), step3Effects: { staleness: true } }, null, {
      directionsLoaded: true,
      unavailableDirections: [{ direction: { id: 'dir_old' } as never, scriptChanged: true, changedSheets: [] }],
    });
    expect((await screen.findByTestId('step3-fx-direction')).dataset.state).toBe('dropped');
    expect(impactReads()).toEqual([]);
  });
});

describe('CC-5: the outfit switch (outfitStates) reaches the character page', () => {
  const RECORD = {
    recordKey: 'chr_hayun', readable: true, changeable: true, approvedVersion: null, pendingVersion: 1, decisions: 1,
    waiting: ['record', 'state_st_now'], approvedParts: [],
    content: {
      recordKey: 'chr_hayun', kind: 'person', names: { display: { ko: '하윤', en: 'Hayun' }, aliases: [] }, role: null,
      shared: {}, visualReference: null, behaviour: {},
      states: [{ stateKey: 'st_now', kind: 'age', label: { en: 'now' }, ageCategory: 'teenager', modifies: null, appearance: {}, appliesTo: 'ids', sheet: null }],
    },
  };

  it.each([
    ['on', true],
    ['off', false],
    ['missing', undefined],
  ])('outfitStates %s', async (_name, outfitStates) => {
    fetchMock.mockImplementation(async (url: RequestInfo | URL) =>
      String(url).includes('rc3-step3-records/cast')
        ? new Response(JSON.stringify({ scenes: [] }), { status: 200 })
        : String(url).includes('rc3-step3-records')
          ? new Response(JSON.stringify({ records: [RECORD], more: false, questions: [], available: { read: true, change: true, approve: true, answer: false } }), { status: 200 })
          : new Response('{}', { status: 200 })
    );
    const config = serverConfig(false, true);
    if (outfitStates === undefined) delete config.outfitStates;
    else config.outfitStates = outfitStates;
    show(config);
    const card = (await screen.findAllByTestId('step3-person'))[0];
    expect(Boolean(within(card).queryByTestId('step3-outfit-add'))).toBe(outfitStates === true);
    // the version lacks every required field: on, it cannot be approved yet, and the page says why
    expect(Boolean(within(card).queryByTestId('step3-approve-needs-information'))).toBe(outfitStates === true);
  });

  it('with the records page off, outfitStates alone draws nothing', async () => {
    const config = serverConfig(false, false);
    config.outfitStates = true;
    show(config);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(screen.queryByTestId('step3-outfit-add')).toBeNull();
  });
});

describe('CC-12: the age switch (ageVariants) asks the identity list for the page run', () => {
  it.each([
    ['on', true, 'run00001'],
    ['off', false, null],
    ['missing', undefined, null],
  ])('ageVariants %s', async (_name, ageVariants, runId) => {
    const config = serverConfig(false, true);
    if (ageVariants === undefined) delete config.ageVariants;
    else config.ageVariants = ageVariants;
    page.identityArgs = [];
    show(config);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    const last = page.identityArgs[page.identityArgs.length - 1];
    expect(last[3]).toBe(runId);
  });
});

// Owner, 2026-12-19: a storyboard is drawn only from what a person approved, objects included.
describe('an object waits for its approval', () => {
  it('says so in the list and at the top, and one press approves it', async () => {
    let approved = false;
    const item = () => ({ recordKey: 'itm_1', readable: true, changeable: true, content: null, approvedVersion: approved ? 1 : null, pendingVersion: approved ? null : 1, decisions: 2, waiting: approved ? [] : ['record'], approvedParts: [], ids: ['I_BAG'] });
    const rows = [{ ...row('item', 'I_BAG', 'Small bag'), imageRef: 'https://cdn/i.png' }];
    const sent: unknown[] = [];
    fetchMock.mockImplementation(async (url: RequestInfo | URL, init?: RequestInit) => {
      const address = String(url);
      if (address.endsWith('/approve')) {
        approved = true;
        sent.push(JSON.parse(String(init?.body)));
        return new Response(JSON.stringify({ outcome: 'written' }), { status: 200 });
      }
      if (address.includes('rc3-step3-records/cast')) return new Response(JSON.stringify({ scenes: [] }), { status: 200 });
      return new Response(
        JSON.stringify(address.includes('rc3-step3-records') ? { records: [], items: [item()], more: false, questions: [], available: { read: true, change: true, approve: true, answer: false } } : {}),
        { status: 200 }
      );
    });
    show(serverConfig(false, true), rows);
    const bar = await screen.findByTestId('item-approval-I_BAG');
    expect(screen.getByTestId('sheets-to-approve').textContent).toContain('1');
    fireEvent.click(within(bar).getByRole('button'));
    await waitFor(() => expect(screen.queryByTestId('sheets-to-approve')).toBeNull());
    expect(sent).toMatchObject([{ projectId: 'proj1', recordKey: 'itm_1', named: ['record'], version: 1 }]);
    expect(within(screen.getByTestId('item-approval-I_BAG')).queryByRole('button')).toBeNull();
  });
});
