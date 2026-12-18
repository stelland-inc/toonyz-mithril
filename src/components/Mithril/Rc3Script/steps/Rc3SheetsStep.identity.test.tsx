// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { ProjectProvider } from '@/contexts/ProjectContext';
import { translate } from '@/lib/i18n';
import type { Rc3IdentityList, Rc3IdentityRecord } from '@/lib/rc3/rc3Identity';
import { resetRc3ConfigForTests, type Rc3ServerConfig } from '@/lib/rc3/useRc3Config';
import type { ProjectMetadata } from '../../services/firestore/types';
import { installFakeIntersectionObserver } from '../components/fakeIntersectionObserver';
import type { Rc3DrawIdentity } from '../hooks/useRc3Identity';
import type { Rc3SheetRow } from '../utils/sheets';

/**
 * Step 3 M0 (S3-005): the identity panels in the real Step 3 composition. The real sheets step (`Rc3SheetsStep`),
 * placed directly as the child of the real project loader (`MithrilProjectLoader`), under the real `ProjectProvider`
 * and `LanguageProvider`, with the real `useRc3Step`, `useRc3Config`, `useRc3Identity`, identity panels and identity
 * client (`rc3Identity.ts`). The studio shell is not rendered: in the studio the loader's child is `<Mithril />`, whose
 * `MithrilContent` renders the step as `StageComponent` in a desktop or a mobile tree; the wrapper below only swaps
 * the step for another stage's placeholder. Stand-ins: the network (`fetch`, every request held until the test answers
 * it), the studio's own contexts (app state and sign-in), the router, the project read (Firestore) and the
 * Firestore-backed hooks that feed the sheet rows, the run and the style profile.
 *
 * What the step does, and so what these tests hold it to:
 * - The server's switches come from `/api/rc3-config`, read once per page load; each mount of the step starts with no
 *   config (identity assets off) and turns them on when the config arrives. Within one mount they never turn off.
 * - The step calls the identity hook for the whole step; a card's panel is rendered only while identity assets are on,
 *   for a character card with a sheet entry, and shows nothing until a list has been read.
 * - Leaving the step for another stage and coming back mounts a new step (a new hook, new panels); the config is not
 *   asked again in that page load (the wrapper stands in for the shell's stage switch).
 * - Another project: the UI opens one from another page, which unmounts the whole studio. Test G simulates the other
 *   path, an in-place `?project=` change (no control does this today), where the loader shows its loading screen in
 *   place of the step while it reads the project; whether the step remounts there depends on timing.
 * - Both M0 switches stay off: every config this file serves says so, and none can be turned on from a test.
 */

const app = vi.hoisted(() => ({
  setCurrentStage: vi.fn(),
  setRc3Selection: vi.fn(),
  selection: { partIndex: null, runId: null, directionId: null, storyboardId: null },
}));
vi.mock('../../MithrilContext', () => ({
  useMithril: () => ({
    projectType: 'text-to-video-rc3',
    setCurrentStage: app.setCurrentStage,
    rc3Selection: app.selection,
    setRc3Selection: app.setRc3Selection,
    storySourceDigests: null,
    storySourceState: null,
  }),
}));
const auth = vi.hoisted(() => ({ user: { id: 'u1', displayName: 'PD', email: 'pd@example.test', role: 'admin' } }));
vi.mock('../../auth/MithrilAuthContext', () => ({ useMithrilAuth: () => ({ user: auth.user }) }));
const router = vi.hoisted(() => ({ replace: vi.fn(), push: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => router }));
// The loader reads the project from Firestore.
const projects = vi.hoisted(() => ({ getProject: vi.fn() }));
vi.mock('../../services/firestore', () => ({ getProject: projects.getProject }));
// The approved script run (Firestore).
const upstream = vi.hoisted(() => ({ value: null as unknown }));
vi.mock('../hooks/useRc3Upstream', () => ({ useRc3Upstream: () => upstream.value }));
// The sheet rows (Firestore). A store, so a test can redraw a sheet and the page re-renders as it would.
const sheetStore = vi.hoisted(() => {
  let rows: Record<string, unknown[]> = {};
  const listeners = new Set<() => void>();
  return {
    get: () => rows,
    set(next: Record<string, unknown[]>) {
      rows = next;
      for (const listener of listeners) listener();
    },
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    draw: vi.fn(async () => {}),
  };
});
vi.mock('../hooks/useRc3Sheets', async () => {
  const { useSyncExternalStore } = await import('react');
  const noop = async () => {};
  return {
    MAX_REFERENCES: 4,
    rowKey: (r: { kind: string; id: string }) => `${r.kind}:${r.id}`,
    useRc3Sheets: (projectId: string | null) => {
      const all = useSyncExternalStore(sheetStore.subscribe, sheetStore.get);
      return {
        rows: (projectId ? all[projectId] : null) ?? [],
        loading: false,
        creating: false,
        error: null,
        states: {},
        styleText: 'webtoon style',
        refresh: noop,
        createEntries: noop,
        draw: sheetStore.draw,
        defaultPrompt: () => 'default prompt',
        // M0 CP1.2: the next draw as the card shows it; no identity anchor from this stand-in (the sheets hook's own
        // tests cover the anchor).
        nextDrawing: (row: { referenceImageRefs: string[] }) => ({
          promptText: 'default prompt', edited: false, prompt: 'default prompt', references: row.referenceImageRefs, anchor: null,
          identity: { status: 'none' }, notSent: [],
        }),
        saveDescription: noop,
        savePrompt: noop,
        rebuildPrompt: noop,
        addReferences: noop,
        removeAndDraw: noop,
        removeReference: noop,
        restore: noop,
        restoring: null,
        restoreError: null,
        linkOrphan: noop,
        // A glossary group of one person's versions. The real hook returns one only with the Step 3 switch on; it is
        // here so that the page's own gate (`step3On`) is what keeps the versions block away.
        sameEntity: [{ entityName: 'Pia', memberIds: ['C_P', 'C_T', 'C_C'] }],
      };
    },
  };
});
// The story's glossary and the voice picks (not about identity): none, and no Firestore read or listener.
vi.mock('../hooks/useRc3Glossary', () => ({ useRc3Glossary: () => null }));
vi.mock('../../services/firestore/propDesigner', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  subscribeRc3Voices: (_projectId: string, onPicks: (picks: Record<string, string>) => void) => {
    onPicks({});
    return () => {};
  },
}));
vi.mock('../hooks/useRc3StyleProfile', () => ({ useRc3StyleProfile: () => ({ profile: null, save: async () => {} }) }));
const noProfiles = vi.hoisted(() => [] as unknown[]);
vi.mock('../hooks/useRc3VoiceProfiles', () => ({ useRc3VoiceProfiles: () => noProfiles }));
vi.mock('../components/VoiceCastPanel', () => ({ VoiceCastPanel: () => <div data-testid="voice-cast" /> }));
// RC4 E2-3: the room review panel reads its own data; only where it is mounted matters here.
vi.mock('../components/RoomReviewPanel', () => ({
  RoomReviewPanel: (p: { backgroundId: string }) => <div data-testid={`room-review-${p.backgroundId}`} />,
}));

import MithrilProjectLoader from '../../MithrilProjectLoader';
import Rc3SheetsStep from './Rc3SheetsStep';

type Lang = 'ko' | 'en';
const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const SHEETS_STAGE = 41;

// ---------------------------------------------------------------------------------------------------------------------
// The network: every request is recorded and held until the test answers it.

interface Deferred<T> {
  promise: Promise<T>;
  resolve: (value: T) => void;
  reject: (reason: unknown) => void;
}
function deferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}
interface FakeResponse {
  ok: boolean;
  status: number;
  json: () => Promise<unknown>;
}
interface Call {
  method: string;
  url: string;
  body: unknown;
  contentType: string | null;
  reply: Deferred<FakeResponse>;
  /** Handed to a test step by `nextCall`, so the next `nextCall` finds the request after it. */
  claimed: boolean;
  answered: boolean;
}
let calls: Call[] = [];
function fakeFetch(input: RequestInfo | URL, init?: RequestInit): Promise<FakeResponse> {
  const headers = (init?.headers ?? {}) as Record<string, string>;
  const call: Call = {
    method: (init?.method ?? 'GET').toUpperCase(),
    url: String(input),
    body: init?.body == null ? undefined : JSON.parse(String(init.body)),
    contentType: headers['Content-Type'] ?? null,
    reply: deferred<FakeResponse>(),
    claimed: false,
    answered: false,
  };
  calls.push(call);
  return call.reply.promise;
}
const isConfig = (c: Call) => c.url === '/api/rc3-config';
const isIdentity = (c: Call) => c.url.startsWith('/api/rc3-identity');
const configCalls = () => calls.filter(isConfig);
const identityCalls = () => calls.filter(isIdentity);
/** Every identity request so far, as `METHOD url` with the body sent (if any). */
const identityLog = () => identityCalls().map((c) => [`${c.method} ${c.url}`, ...(c.body === undefined ? [] : [c.body])]);
const READ = (projectId: string) => [`GET /api/rc3-identity?projectId=${projectId}`];
const SAVE = (body: unknown) => ['PUT /api/rc3-identity/record', body];

/** Lets every promise already settled run its handlers: one zero-delay macrotask turn, inside act. No wall-clock wait. */
const settle = () => act(() => new Promise<void>((resolve) => setTimeout(resolve, 0)));
async function nextCall(match: (c: Call) => boolean, what: string): Promise<Call> {
  let found: Call | undefined;
  await waitFor(() => {
    found = calls.find((c) => !c.claimed && !c.answered && match(c));
    expect(found, `a pending ${what}`).toBeTruthy();
  });
  (found as Call).claimed = true;
  return found as Call;
}
const nextConfig = () => nextCall(isConfig, 'config read');
const nextRead = (projectId = 'p1') =>
  nextCall((c) => c.method === 'GET' && c.url === `/api/rc3-identity?projectId=${projectId}`, `identity read of ${projectId}`);
const nextSave = () => nextCall((c) => c.method === 'PUT' && c.url === '/api/rc3-identity/record', 'identity save');
async function answer(call: Call, status: number, body: unknown) {
  expect(call.answered).toBe(false);
  call.answered = true;
  await act(async () => call.reply.resolve({ ok: status >= 200 && status < 300, status, json: async () => body }));
  await settle();
}
/**
 * N5 (Low, open): when a save lands after its step has unmounted, the unmounted hook may read its project's list once
 * more. Not required by any test: each such read still waiting (none that no test step took) is answered with `list`,
 * and the number is returned so a request log can be built either way (0 once N5 is fixed).
 */
async function answerLeftoverReads(projectId: string, list: Rc3IdentityList): Promise<number> {
  await settle();
  const waiting = calls.filter(
    (c) => !c.claimed && !c.answered && c.method === 'GET' && c.url === `/api/rc3-identity?projectId=${projectId}`
  );
  for (const c of waiting) {
    c.claimed = true;
    await answer(c, 200, list);
  }
  return waiting.length;
}
/** The request never reached the server (the browser's fetch rejects). */
async function cutOff(call: Call) {
  expect(call.answered).toBe(false);
  call.answered = true;
  await act(async () => call.reply.reject(new TypeError('Failed to fetch')));
  await settle();
}

// ---------------------------------------------------------------------------------------------------------------------
// Fixtures.

type Switches = Omit<Partial<Rc3ServerConfig>, 'step3Foundation' | 'step3SheetPromptGuard'>;
/** The server's config as the backend shapes it. Both M0 switches are off, after the spread, so no test turns them on. */
const serverConfig = (switches: Switches) => ({
  qualityProfile: 'rc3.v4',
  reviewOverride: false,
  workflowContract: false,
  exportContract: false,
  providerReadiness: false,
  fidelityContract: false,
  shotSpec: false,
  identityAssets: false,
  placeSets: false,
  durationPlanner: false,
  voiceIdentity: false,
  voiceStages: false,
  seriesAssets: false,
  voiceDelivery: false,
  stateReview: { enabled: false, accept: false, notAcceptable: [] },
  sequentialKeyframes: false,
  neighbourRedraw: false,
  ...switches,
  step3Foundation: false,
  step3SheetPromptGuard: false,
});
const IDENTITY_ON: Switches = { identityAssets: true };
const IDENTITY_OFF: Switches = { identityAssets: false };

const FACE = { kind: 'face_hidden' as const };
const rec = (inheritsFrom: string | null, version: number, ageNote = '', face = false): Rc3IdentityRecord => ({
  inheritsFrom,
  ageNote,
  constraints: face ? [FACE] : [],
  version,
});
const listOf = (records: Record<string, Rc3IdentityRecord>): Rc3IdentityList => ({
  rows: Object.entries(records).map(([entityId, record]) => ({
    entityId,
    name: entityId,
    sheetImageRef: `https://cdn.test/${entityId}.png`,
    crops: null,
    usable: false,
    record,
  })),
  records,
  findings: [],
});
/** A save request's body as the real client sends it. */
const saveBody = (projectId: string, entityId: string, inheritsFrom: string | null, ageNote: string, face: boolean, baseVersion: number) => ({
  projectId,
  entityId,
  inheritsFrom,
  ageNote,
  constraints: face ? [FACE] : [],
  baseVersion,
});

const RUN = { id: 'run00001' };
const WITH_RUN = { runs: [RUN], run: RUN, runTags: {}, directions: [], direction: null, storyboards: [], storyboard: null, frames: [] };
const NO_RUN = { ...WITH_RUN, runs: [], run: null };
const project = (id: string) =>
  ({ id, name: `Project ${id}`, projectType: 'text-to-video-rc3', currentStage: SHEETS_STAGE, ownerId: 'u1' }) as unknown as ProjectMetadata;
const sheetRow = (kind: Rc3SheetRow['kind'], id: string, label: string, docId: string | null, imageRef: string | null = null) => ({
  kind,
  id,
  label,
  docId,
  imageRef,
  description: 'a description',
  glossaryDescription: null,
  prompt: null,
  promptSourceKo: null,
  promptBasis: null,
  referenceImageRefs: [] as string[],
  sheetDrawnAt: null,
  inGlossary: true,
});
/**
 * One project's sheets: three drawn characters with entries, a character with an entry but no sheet yet, a character
 * with no entry yet, a place and a prop.
 */
const rowsOf = (projectId: string) => [
  sheetRow('character', 'C_P', 'Pia', 'docP', `https://cdn.test/${projectId}/C_P.png`),
  sheetRow('character', 'C_T', 'Pia (teen)', 'docT', `https://cdn.test/${projectId}/C_T.png`),
  sheetRow('character', 'C_C', 'Pia (child)', 'docC', `https://cdn.test/${projectId}/C_C.png`),
  sheetRow('character', 'C_U', 'Uma', 'docU'),
  sheetRow('character', 'C_N', 'Noor', null),
  sheetRow('background', 'L_CAFE', 'Cafe', 'docL'),
  sheetRow('item', 'I_SWORD', 'Moon Sword', 'docI'),
];
const CARDS = ['C_P', 'C_T', 'C_C', 'C_U'];
let redraws = 0;
/** A character's sheet was drawn again: the page's refresh key changes, and the hook reads the list in the background. */
async function sheetRedrawn(projectId = 'p1', id = 'C_C') {
  redraws += 1;
  const all = sheetStore.get() as Record<string, ReturnType<typeof sheetRow>[]>;
  await act(async () =>
    sheetStore.set({
      ...all,
      [projectId]: all[projectId].map((r) => (r.id === id ? { ...r, imageRef: `https://cdn.test/${projectId}/${id}-${redraws}.png` } : r)),
    })
  );
}

// ---------------------------------------------------------------------------------------------------------------------
// The page.

/**
 * The real project loader with the step directly as its child, or another stage's placeholder in its place (Step 3 is
 * stage 41). Not the studio shell: `Mithril.tsx` is not rendered.
 */
function App({ projectId, stage }: { projectId: string; stage: number }) {
  return (
    <LanguageProvider>
      <ProjectProvider>
        <MithrilProjectLoader projectId={projectId}>
          {stage === SHEETS_STAGE ? <Rc3SheetsStep /> : <div data-testid="other-stage" />}
        </MithrilProjectLoader>
      </ProjectProvider>
    </LanguageProvider>
  );
}
let at = { projectId: 'p1', stage: SHEETS_STAGE };
let view: ReturnType<typeof render>;
const show = (next: Partial<typeof at> = {}) => {
  at = { ...at, ...next };
  return <App {...at} />;
};
/** The step is mounted and RC3 is on: its title is on screen (with or without an approved script). */
const stepShown = () => screen.queryByText(t('rc3_sheets_title')) !== null;
const loadingProject = () => screen.queryByText(t('mithril_studio_loading_project')) !== null;

/** A page load: a new page (so the config is read again), the project read by the loader, the server's switches. */
async function loadPage(switches: Switches, projectId = 'p1') {
  resetRc3ConfigForTests();
  at = { projectId, stage: SHEETS_STAGE };
  view = render(show());
  await waitFor(() => expect(stepShown()).toBe(true));
  const config = await nextConfig();
  expect(config.method).toBe('GET');
  await answer(config, 200, serverConfig(switches));
}

// The cards.
const card = (id = 'C_P') => within(screen.getByTestId(`identity-${id}`));
/** Every identity panel on the page, whatever kind of card it is on (character `C_*`, place `L_*`, prop `I_*`). */
const panelsShown = () => screen.queryAllByTestId(/^identity-[A-Z]+_[A-Z]+$/).map((el) => el.getAttribute('data-testid'));
const selectOf = (id = 'C_P') => screen.getByTestId(`identity-variant-${id}`) as HTMLSelectElement;
const ageOf = (id = 'C_P') => screen.queryByTestId(`identity-age-${id}`) as HTMLInputElement | null;
const faceOf = (id = 'C_P') => screen.getByTestId(`identity-face-hidden-${id}`) as HTMLInputElement;
const saveOf = (id = 'C_P') => card(id).getByText(t('rc3_identity_save')).closest('button') as HTMLButtonElement;
const choose = (base: string, id = 'C_P') => fireEvent.change(selectOf(id), { target: { value: base } });
const typeAge = (value: string, id = 'C_P') => fireEvent.change(ageOf(id) as HTMLInputElement, { target: { value } });
const unsavedOn = (id = 'C_P') => card(id).queryByText(t('studio_form_unsaved')) !== null;
const conflictOn = (id = 'C_P') => screen.queryByTestId(`identity-conflict-${id}`);
const staleOn = (id = 'C_P') => screen.queryByTestId(`identity-stale-${id}`);
const errorOn = (id = 'C_P') => screen.queryByTestId(`identity-error-${id}`)?.textContent ?? null;
const readAgain = (id = 'C_P') => screen.getByTestId(`identity-reload-${id}`);
const keep = (id = 'C_P') => fireEvent.click(screen.getByTestId(`identity-conflict-keep-${id}`));
const useSaved = (id = 'C_P') => fireEvent.click(screen.getByTestId(`identity-conflict-discard-${id}`));
/** The form shown on a card: base, age note (only shown with a base) and the face rule. */
const formOf = (id = 'C_P') => ({ base: selectOf(id).value || null, age: ageOf(id)?.value ?? null, face: faceOf(id).checked });
const expectForm = (id: string, base: string | null, age: string | null, face: boolean) => expect(formOf(id)).toEqual({ base, age, face });

/** What the open conflict box says: the ordinary text or the same-values text, and the saved summary inside it. */
function boxWords(id = 'C_P', lang: Lang = 'ko') {
  const text = conflictOn(id)?.querySelector('p')?.textContent;
  if (text == null) return null;
  for (const [kind, key] of [
    ['normal', 'rc3_identity_conflict'],
    ['same', 'rc3_identity_conflict_same'],
  ] as const) {
    const [head, tail] = translate(key, lang).split('{saved}');
    if (text.startsWith(head) && text.endsWith(tail) && text.length >= head.length + tail.length) {
      return { kind, saved: text.slice(head.length, text.length - tail.length) };
    }
  }
  return { kind: 'neither' as const, saved: text };
}
const LABELS: Record<string, string> = { C_P: 'Pia', C_T: 'Pia (teen)', C_C: 'Pia (child)' };
/** The saved record as the box names it (the panel's own wording). */
const summary = (base: string | null, ageNote = '', face = false, lang: Lang = 'ko') =>
  [
    // S3-005 final pass: the panel names each character as the page does, with no ID.
    `${translate('rc3_identity_variant_of', lang)}: ${base ? LABELS[base] : translate('rc3_identity_variant_none', lang)}`,
    `${translate('rc3_identity_age_label', lang)}: ${ageNote.trim() || '—'}`,
    ...(face ? [translate('rc3_identity_face_hidden', lang)] : []),
  ].join(' · ');
const choicesShown = (id = 'C_P') => {
  const k = screen.queryByTestId(`identity-conflict-keep-${id}`) as HTMLButtonElement | null;
  const d = screen.queryByTestId(`identity-conflict-discard-${id}`) as HTMLButtonElement | null;
  return Boolean(
    k && d && !k.disabled && !d.disabled && k.textContent === t('rc3_identity_conflict_keep') && d.textContent === t('rc3_identity_conflict_discard')
  );
};

/** Each card shows its saved record (or an empty form), with nothing unsaved and no box. */
async function ready(records: Record<string, Rc3IdentityRecord>) {
  await waitFor(() => {
    expect(panelsShown()).toEqual(CARDS.map((id) => `identity-${id}`));
    for (const id of CARDS) {
      const r = records[id];
      expectForm(id, r?.inheritsFrom ?? null, r?.inheritsFrom ? r.ageNote : null, Boolean(r?.constraints.some((c) => c.kind === 'face_hidden')));
      expect(unsavedOn(id)).toBe(false);
      expect(conflictOn(id)).toBeNull();
    }
  });
}
/** The page's first identity read, answered with `records`. */
async function loadList(records: Record<string, Rc3IdentityRecord>, projectId = 'p1') {
  await answer(await nextRead(projectId), 200, listOf(records));
  await ready(records);
}

const V3 = { C_P: rec('C_T', 3, 'teen', true) };
/**
 * The F9-1 case on the real page: saved v3 (Pia teen, "teen", face hidden); the PD chooses Pia (child) and presses
 * Save; while the save is on its way the PD chooses Pia (teen) again; the server refuses with 409; the read the hook
 * makes after the 409 never reaches the server; the PD presses Read again, which brings v4 (Pia child, "tab 2").
 */
async function conflictOpen() {
  await loadPage(IDENTITY_ON);
  await loadList(V3);
  choose('C_C');
  expect(unsavedOn()).toBe(true);
  fireEvent.click(saveOf());
  const save = await nextSave();
  expect(save.contentType).toBe('application/json');
  expect(save.body).toEqual(saveBody('p1', 'C_P', 'C_C', 'teen', true, 3));
  expect(saveOf().disabled).toBe(true);
  choose('C_T');
  // The proxy relays the backend's refusal as `{ error: message, code }` (route.ts; rc3_identity.py `_refused`).
  await answer(save, 409, { error: 'RECORD_CHANGED', code: 'record_changed' });
  expect(errorOn()).toBe(t('rc3_identity_error_changed'));
  await cutOff(await nextRead());
  await waitFor(() => expect(staleOn()).not.toBeNull());
  expect(staleOn()?.textContent).toContain(t('rc3_identity_list_stale'));
  expectForm('C_P', 'C_T', 'teen', true);
  expect(conflictOn()).toBeNull();
  fireEvent.click(readAgain());
  await answer(await nextRead(), 200, listOf({ C_P: rec('C_C', 4, 'tab 2') }));
  await waitFor(() => expect(staleOn()).toBeNull());
}
/** The requests `conflictOpen` makes: the first read, the refused save, the read lost after it, Read again. */
const CONFLICT_LOG = [READ('p1'), SAVE(saveBody('p1', 'C_P', 'C_C', 'teen', true, 3)), READ('p1'), READ('p1')];

beforeEach(() => {
  calls = [];
  vi.stubGlobal('fetch', vi.fn(fakeFetch));
  vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', 'true');
  installFakeIntersectionObserver();
  resetRc3ConfigForTests();
  projects.getProject.mockReset().mockImplementation(async (id: string) => project(id));
  app.setCurrentStage.mockReset();
  sheetStore.draw.mockReset();
  upstream.value = WITH_RUN;
  sheetStore.set({ p1: rowsOf('p1'), p2: rowsOf('p2') });
  redraws = 0;
});
afterEach(() => {
  cleanup();
  const unexpected = calls.filter((c) => !isConfig(c) && !isIdentity(c)).map((c) => `${c.method} ${c.url}`);
  const unhandled = calls.filter((c) => isIdentity(c) && !c.claimed && !c.answered).map((c) => `${c.method} ${c.url}`);
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  resetRc3ConfigForTests();
  // Nothing but the config and the identity API is asked for on this page in these tests, and every identity request
  // made was handled by a test step (answered, or taken and left on its way on purpose).
  expect(unexpected).toEqual([]);
  expect(unhandled).toEqual([]);
});

// ---------------------------------------------------------------------------------------------------------------------

/**
 * Step 3 raw-ID follow-up (owner decision Q3): the page no longer shows a card's ID on hover. Its list entry and its name
 * carry the ID in `data-row-id` (never shown), which these find, as strictly as `getByTitle` / `getAllByTitle` did.
 */
function allByRowId(root: ParentNode, id: string): HTMLElement[] {
  const found = Array.from(root.querySelectorAll<HTMLElement>(`[data-row-id="${id}"]`));
  if (found.length === 0) throw new Error(`no element with data-row-id ${id}`);
  return found;
}
function oneByRowId(root: ParentNode, id: string): HTMLElement {
  const found = allByRowId(root, id);
  if (found.length !== 1) throw new Error(`${found.length} elements with data-row-id ${id}`);
  return found[0];
}

describe('Step 3 page wiring: the real sheets step, identity hook and identity panels', () => {
  it('A. first load: the project, then the switches, then one identity read; the panels show the saved record', async () => {
    const loading = deferred<ProjectMetadata>();
    projects.getProject.mockReturnValueOnce(loading.promise);
    view = render(show({ projectId: 'p1', stage: SHEETS_STAGE }));
    // The loader reads the project first; nothing of the step, and no request, before it is known.
    expect(loadingProject()).toBe(true);
    expect(stepShown()).toBe(false);
    expect(projects.getProject).toHaveBeenCalledWith('p1', { id: 'u1', role: 'admin' });
    expect(calls).toEqual([]);
    await act(async () => loading.resolve(project('p1')));
    await waitFor(() => expect(stepShown()).toBe(true));
    // The step asks the server for its switches; until they arrive identity assets are off: no read, no panel.
    expect(configCalls()).toHaveLength(1);
    expect(identityCalls()).toEqual([]);
    expect(panelsShown()).toEqual([]);
    await answer(await nextConfig(), 200, serverConfig(IDENTITY_ON));
    const read = await nextRead('p1');
    expect([read.method, read.url, read.body]).toEqual(['GET', '/api/rc3-identity?projectId=p1', undefined]);
    // While the list is on its way, no panel: a card never shows a form before a list has been read.
    expect(panelsShown()).toEqual([]);
    await answer(read, 200, listOf(V3));
    await ready(V3);
    // One panel on each character card with an entry (drawn or not), and none anywhere else: not on the character card
    // with no entry, and not on the place or the prop card, though both are on the page with entries of their own.
    expect(panelsShown()).toEqual(['identity-C_P', 'identity-C_T', 'identity-C_C', 'identity-C_U']);
    for (const id of ['C_N', 'L_CAFE', 'I_SWORD']) {
      expect(allByRowId(document, id).length).toBeGreaterThan(0);
      expect(screen.queryByTestId(`identity-${id}`)).toBeNull();
    }
    expect(saveOf().disabled).toBe(true);
    expect(staleOn()).toBeNull();
    // Only drawn characters are offered as a base, never the card itself; a card without a sheet has no crop tools.
    const offered = (id: string) => Array.from(selectOf(id).options).map((o) => o.value);
    expect(offered('C_P')).toEqual(['', 'C_T', 'C_C']);
    expect(offered('C_U')).toEqual(['', 'C_P', 'C_T', 'C_C']);
    expect(card('C_P').queryByText(t('rc3_identity_cut'))).not.toBeNull();
    expect(card('C_U').queryByText(t('rc3_identity_cut'))).toBeNull();
    // The M0 switches are off: no "No look stated" mark and no versions block, though the glossary has a group.
    expect(screen.queryAllByTestId(/^row-no-look-/)).toEqual([]);
    expect(screen.queryAllByTestId(/^identity-same-person-/)).toEqual([]);
    expect(identityLog()).toEqual([READ('p1')]);
    // The page reads the list again when a character's sheet changes, and only then: a prop drawn again is not read for.
    await sheetRedrawn('p1', 'I_SWORD');
    await settle();
    expect(identityLog()).toEqual([READ('p1')]);
    await sheetRedrawn('p1', 'C_T');
    await answer(await nextRead(), 200, listOf(V3));
    expect(identityLog()).toEqual([READ('p1'), READ('p1')]);
    expect(configCalls()).toHaveLength(1);
  });

  describe('B. identity assets on → off → on', () => {
    it('B1. a page load each: off, the step works with no panel and no identity request; on again, a fresh form from the saved record', async () => {
      await loadPage(IDENTITY_ON);
      await loadList(V3);
      typeAge('young');
      choose('C_C');
      expect(unsavedOn()).toBe(true);
      // A new page load, and the server now runs without identity assets.
      view.unmount();
      await loadPage(IDENTITY_OFF);
      await settle();
      expect(panelsShown()).toEqual([]);
      expect(identityCalls()).toHaveLength(1);
      // The rest of the step is there: every row with its Draw button.
      expect(screen.getAllByText(t('rc3_sheets_redraw'))).toHaveLength(3);
      expect(screen.getAllByText(t('rc3_sheets_draw'))).toHaveLength(4);
      // Another page load with identity assets on: one new read, and the form starts from the saved record.
      view.unmount();
      await loadPage(IDENTITY_ON);
      await loadList(V3);
      expect(identityLog()).toEqual([READ('p1'), READ('p1')]);
      expect(configCalls()).toHaveLength(3);
    });

    it('B2. leaving Step 3 and coming back: a new hook and panels, no new config read, the draft dropped; the earlier save lands without touching them', async () => {
      await loadPage(IDENTITY_ON);
      await loadList(V3);
      choose('C_C');
      fireEvent.click(saveOf());
      const save = await nextSave();
      expect(save.body).toEqual(saveBody('p1', 'C_P', 'C_C', 'teen', true, 3));
      // Another stage: the step is unmounted, panels and all.
      view.rerender(show({ stage: 42 }));
      expect(screen.getByTestId('other-stage')).toBeTruthy();
      expect(panelsShown()).toEqual([]);
      // Back to Step 3: a new step. The config is this page load's (not read again); the list is read again.
      view.rerender(show({ stage: SHEETS_STAGE }));
      await waitFor(() => expect(stepShown()).toBe(true));
      await loadList(V3);
      expect(configCalls()).toHaveLength(1);
      // The earlier visit's save lands. Its hook is gone: the new visit's form, box, unsaved mark, error and stale note
      // do not change. That hook may still read the list once (N5); not required, and its answer (v4, which the new
      // visit's untouched form would follow if it reached it) must go nowhere.
      await answer(save, 200, { record: rec('C_C', 4, 'teen', true) });
      const leftover = await answerLeftoverReads('p1', listOf({ C_P: rec('C_C', 4, 'teen', true) }));
      expect(leftover).toBeLessThanOrEqual(1);
      expectForm('C_P', 'C_T', 'teen', true);
      expect(unsavedOn()).toBe(false);
      expect(conflictOn()).toBeNull();
      expect(errorOn()).toBeNull();
      expect(staleOn()).toBeNull();
      // The new visit learns of v4 with its next read; an untouched form follows it.
      await sheetRedrawn();
      await answer(await nextRead(), 200, listOf({ C_P: rec('C_C', 4, 'teen', true) }));
      await waitFor(() => expectForm('C_P', 'C_C', 'teen', true));
      expect(conflictOn()).toBeNull();
      expect(identityLog()).toEqual([
        READ('p1'),
        SAVE(saveBody('p1', 'C_P', 'C_C', 'teen', true, 3)),
        READ('p1'),
        ...Array.from({ length: leftover }, () => READ('p1')),
        READ('p1'),
      ]);
    });
  });

  describe('C. Save from the page', () => {
    it('C1. an edit is sent as the form with its version; the stored record (cleaned by the server) becomes the form and the next base', async () => {
      await loadPage(IDENTITY_ON);
      await loadList(V3);
      typeAge('  young adult  ');
      expect(unsavedOn()).toBe(true);
      expect(saveOf().disabled).toBe(false);
      fireEvent.click(saveOf());
      const save = await nextSave();
      expect([save.method, save.url, save.contentType]).toEqual(['PUT', '/api/rc3-identity/record', 'application/json']);
      expect(save.body).toEqual(saveBody('p1', 'C_P', 'C_T', '  young adult  ', true, 3));
      expect(saveOf().disabled).toBe(true);
      // The server stores the cleaned note as v4; the card shows it at once, before the list is read again.
      await answer(save, 200, { record: rec('C_T', 4, 'young adult', true) });
      const reread = await nextRead();
      expectForm('C_P', 'C_T', 'young adult', true);
      expect(unsavedOn()).toBe(false);
      expect(conflictOn()).toBeNull();
      expect(screen.getByTestId('identity-variant-hint-C_P').textContent).toContain('Pia (teen)');
      expect(screen.getByTestId('identity-variant-hint-C_P').textContent).not.toContain('C_T');
      await answer(reread, 200, listOf({ C_P: rec('C_T', 4, 'young adult', true) }));
      expectForm('C_P', 'C_T', 'young adult', true);
      expect(unsavedOn()).toBe(false);
      expect(saveOf().disabled).toBe(true);
      // The next save is based on v4.
      fireEvent.click(faceOf());
      fireEvent.click(saveOf());
      const next = await nextSave();
      expect(next.body).toEqual(saveBody('p1', 'C_P', 'C_T', 'young adult', false, 4));
      await answer(next, 200, { record: rec('C_T', 5, 'young adult') });
      await answer(await nextRead(), 200, listOf({ C_P: rec('C_T', 5, 'young adult') }));
      expectForm('C_P', 'C_T', 'young adult', false);
      expect(unsavedOn()).toBe(false);
      expect(identityLog()).toEqual([
        READ('p1'),
        SAVE(saveBody('p1', 'C_P', 'C_T', '  young adult  ', true, 3)),
        READ('p1'),
        SAVE(saveBody('p1', 'C_P', 'C_T', 'young adult', false, 4)),
        READ('p1'),
      ]);
    });

    it('C2. a save the server fails (500) shows its error on that card only, keeps the form, and reads nothing', async () => {
      await loadPage(IDENTITY_ON);
      await loadList(V3);
      choose('C_C');
      fireEvent.click(saveOf());
      await answer(await nextSave(), 500, { error: 'Could not save the identity assets' });
      expect(errorOn()).toBe('Could not save the identity assets');
      expect(errorOn('C_T')).toBeNull();
      expectForm('C_P', 'C_C', 'teen', true);
      expect(unsavedOn()).toBe(true);
      expect(saveOf().disabled).toBe(false);
      expect(identityLog()).toEqual([READ('p1'), SAVE(saveBody('p1', 'C_P', 'C_C', 'teen', true, 3))]);
    });
  });

  it('D. a 409, the read after it lost, then Read again: the PD\'s form stays and the conflict box shows v4', async () => {
    await conflictOpen();
    expectForm('C_P', 'C_T', 'teen', true);
    expect(unsavedOn()).toBe(true);
    expect(boxWords()).toEqual({ kind: 'normal', saved: summary('C_C', 'tab 2') });
    expect(choicesShown()).toBe(true);
    expect(saveOf().disabled).toBe(true);
    expect(identityLog()).toEqual(CONFLICT_LOG);
  });

  it('E. later records while the box is open (one equal to the form, one not), then Keep: the form never changes and Save is based on the latest', async () => {
    await conflictOpen();
    // A sheet is drawn again; the background read brings v5, which has the form's own values.
    await sheetRedrawn();
    await answer(await nextRead(), 200, listOf({ C_P: rec('C_T', 5, 'teen', true) }));
    await waitFor(() => expect(boxWords()).toEqual({ kind: 'same', saved: summary('C_T', 'teen', true) }));
    expect(conflictOn()?.textContent).not.toContain(translate('rc3_identity_conflict', 'ko').split('{saved}')[1]);
    expect(unsavedOn()).toBe(false);
    expect(choicesShown()).toBe(true);
    expectForm('C_P', 'C_T', 'teen', true);
    // Another one brings v6, which differs: the ordinary text, now naming v6.
    await sheetRedrawn();
    await answer(await nextRead(), 200, listOf({ C_P: rec('C_C', 6, 'tab 6') }));
    await waitFor(() => expect(boxWords()).toEqual({ kind: 'normal', saved: summary('C_C', 'tab 6') }));
    expectForm('C_P', 'C_T', 'teen', true);
    expect(unsavedOn()).toBe(true);
    expect(saveOf().disabled).toBe(true);
    // Keep: the box closes and Save sends the whole form, based on v6.
    keep();
    expect(conflictOn()).toBeNull();
    expect(saveOf().disabled).toBe(false);
    fireEvent.click(saveOf());
    const save = await nextSave();
    expect(save.body).toEqual(saveBody('p1', 'C_P', 'C_T', 'teen', true, 6));
    await answer(save, 200, { record: rec('C_T', 7, 'teen', true) });
    await answer(await nextRead(), 200, listOf({ C_P: rec('C_T', 7, 'teen', true) }));
    expectForm('C_P', 'C_T', 'teen', true);
    expect(unsavedOn()).toBe(false);
    expect(conflictOn()).toBeNull();
    expect(identityLog()).toEqual([
      ...CONFLICT_LOG,
      READ('p1'),
      READ('p1'),
      SAVE(saveBody('p1', 'C_P', 'C_T', 'teen', true, 6)),
      READ('p1'),
    ]);
  });

  it('F. Use the saved settings after several newer records takes the latest; an older read answering late changes nothing', async () => {
    await conflictOpen();
    // A background read that will answer late, then two that answer in turn (v5, v6).
    await sheetRedrawn();
    const late = await nextRead();
    await sheetRedrawn();
    await answer(await nextRead(), 200, listOf({ C_P: rec('C_C', 5, 'tab 5') }));
    await waitFor(() => expect(boxWords()).toEqual({ kind: 'normal', saved: summary('C_C', 'tab 5') }));
    await sheetRedrawn();
    await answer(await nextRead(), 200, listOf({ C_P: rec(null, 6, '', false) }));
    await waitFor(() => expect(boxWords()).toEqual({ kind: 'normal', saved: summary(null) }));
    expectForm('C_P', 'C_T', 'teen', true);
    useSaved();
    expectForm('C_P', null, null, false);
    expect(conflictOn()).toBeNull();
    expect(unsavedOn()).toBe(false);
    // The earlier read answers now, with v4: not applied (a later read was asked), so no form change and no box.
    await answer(late, 200, listOf({ C_P: rec('C_C', 4, 'tab 2') }));
    expectForm('C_P', null, null, false);
    expect(conflictOn()).toBeNull();
    expect(unsavedOn()).toBe(false);
    // The next save is based on v6, the record taken.
    choose('C_T');
    fireEvent.click(saveOf());
    expect((await nextSave()).body).toEqual(saveBody('p1', 'C_P', 'C_T', '', false, 6));
    expect(identityLog()).toEqual([
      ...CONFLICT_LOG,
      READ('p1'),
      READ('p1'),
      READ('p1'),
      SAVE(saveBody('p1', 'C_P', 'C_T', '', false, 6)),
    ]);
  });

  it('F2. an older read that fails late changes nothing: no stale note over the latest list, the box and form stay', async () => {
    await conflictOpen();
    // A background read that will fail late, then a later one that answers v5.
    await sheetRedrawn();
    const late = await nextRead();
    await sheetRedrawn();
    await answer(await nextRead(), 200, listOf({ C_P: rec('C_C', 5, 'tab 5') }));
    await waitFor(() => expect(boxWords()).toEqual({ kind: 'normal', saved: summary('C_C', 'tab 5') }));
    // The earlier read now fails: the list shown is the latest read, so nothing says it could not be read again.
    await cutOff(late);
    expect(staleOn()).toBeNull();
    expect(boxWords()).toEqual({ kind: 'normal', saved: summary('C_C', 'tab 5') });
    expectForm('C_P', 'C_T', 'teen', true);
    expect(unsavedOn()).toBe(true);
    expect(identityLog()).toEqual([...CONFLICT_LOG, READ('p1'), READ('p1')]);
  });

  it('G. another project through the loader: nothing of project A shows in project B, and A\'s late answers change nothing', async () => {
    await conflictOpen();
    // On another card, a save on its way; and a background read of project A on its way.
    choose('C_C', 'C_T');
    fireEvent.click(saveOf('C_T'));
    const saveT = await nextSave();
    expect(saveT.body).toEqual(saveBody('p1', 'C_T', 'C_C', '', false, 0));
    await sheetRedrawn();
    const lateRead = await nextRead('p1');
    // The PD opens project B: the loader shows its loading screen in place of the step.
    const loadingB = deferred<ProjectMetadata>();
    projects.getProject.mockReturnValueOnce(loadingB.promise);
    view.rerender(show({ projectId: 'p2' }));
    await waitFor(() => expect(loadingProject()).toBe(true));
    expect(stepShown()).toBe(false);
    expect(panelsShown()).toEqual([]);
    await act(async () => loadingB.resolve(project('p2')));
    await waitFor(() => expect(stepShown()).toBe(true));
    // The step for B: the config is this page load's; B's list is read and shown, with no box, error or stale note.
    const B = { C_P: rec('C_C', 9, 'p2 note'), C_T: rec(null, 2, '', true) };
    await loadList(B, 'p2');
    expect(configCalls()).toHaveLength(1);
    for (const id of CARDS) {
      expect(errorOn(id)).toBeNull();
      expect(staleOn(id)).toBeNull();
    }
    // Project A's answers arrive late: its save stored and its background read. A's hook may also read A's list once
    // more after the save (N5); not required, and answered if made. None of it may reach B's cards.
    const lateA = listOf({ C_P: rec('C_T', 5, 'teen', true), C_T: rec('C_C', 1) });
    await answer(saveT, 200, { record: rec('C_C', 1) });
    await answer(lateRead, 200, lateA);
    const leftover = await answerLeftoverReads('p1', lateA);
    expect(leftover).toBeLessThanOrEqual(1);
    expectForm('C_P', 'C_C', 'p2 note', false);
    expectForm('C_T', null, null, true);
    for (const id of CARDS) {
      expect(conflictOn(id)).toBeNull();
      expect(unsavedOn(id)).toBe(false);
      expect(errorOn(id)).toBeNull();
      expect(staleOn(id)).toBeNull();
    }
    // B's form saves against B's version.
    typeAge('p2 note, later');
    fireEvent.click(saveOf());
    expect((await nextSave()).body).toEqual(saveBody('p2', 'C_P', 'C_C', 'p2 note, later', false, 9));
    expect(identityLog()).toEqual([
      ...CONFLICT_LOG,
      SAVE(saveBody('p1', 'C_T', 'C_C', '', false, 0)),
      READ('p1'),
      READ('p2'),
      ...Array.from({ length: leftover }, () => READ('p1')),
      SAVE(saveBody('p2', 'C_P', 'C_C', 'p2 note, later', false, 9)),
    ]);
  });

  describe('H. the rest of Step 3, and where no identity request is made', () => {
    it('H1. identity assets off: the sheet controls, tabs and list work; no panel; no identity request', async () => {
      await loadPage(IDENTITY_OFF);
      await settle();
      expect(panelsShown()).toEqual([]);
      expect(identityCalls()).toEqual([]);
      // Draw on a character card goes to the sheets hook with that row.
      const article = allByRowId(document, 'C_P').find((el) => el.tagName === 'SPAN')?.closest('article') as HTMLElement;
      fireEvent.click(within(article).getByText(t('rc3_sheets_redraw')));
      // M0 CP1.3, S3-005 final pass: with identity assets off the page has no identity list to hand Draw.
      expect(sheetStore.draw).toHaveBeenCalledWith(expect.objectContaining({ id: 'C_P', docId: 'docP' }), undefined);
      // The tabs and the list: the props tab lists the prop; picking a character in the list opens it.
      const tabs = within(screen.getByRole('group', { name: t('rc3_sheets_title') }));
      const list = () => within(screen.getByRole('navigation', { name: t('rc3_sheets_title') }));
      fireEvent.click(tabs.getByText(t('rc3_sheets_items')).closest('button') as HTMLButtonElement);
      expect(list().getAllByRole('button').map((b) => b.getAttribute('data-row-id'))).toEqual(['I_SWORD']);
      fireEvent.click(tabs.getByText(t('rc3_sheets_characters')).closest('button') as HTMLButtonElement);
      fireEvent.click(oneByRowId(screen.getByRole('navigation', { name: t('rc3_sheets_title') }), 'C_T'));
      expect(oneByRowId(screen.getByRole('navigation', { name: t('rc3_sheets_title') }), 'C_T').getAttribute('aria-pressed')).toBe('true');
      expect(oneByRowId(screen.getByRole('navigation', { name: t('rc3_sheets_title') }), 'C_P').getAttribute('aria-pressed')).toBe('false');
      // No M0 mark either.
      expect(screen.queryAllByTestId(/^row-no-look-/)).toEqual([]);
      expect(identityCalls()).toEqual([]);
    });

    it('H2. the server cannot say (config 500): identity assets stay off, no identity request', async () => {
      view = render(show({ projectId: 'p1', stage: SHEETS_STAGE }));
      await waitFor(() => expect(stepShown()).toBe(true));
      await answer(await nextConfig(), 500, { error: 'Config unavailable' });
      expect(panelsShown()).toEqual([]);
      expect(identityCalls()).toEqual([]);
      expect(screen.getAllByText(t('rc3_sheets_redraw'))).toHaveLength(3);
    });

    it('H3. RC3 off: the step says so, and no identity request is made even with identity assets on', async () => {
      vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', '');
      view = render(show({ projectId: 'p1', stage: SHEETS_STAGE }));
      await waitFor(() => expect(screen.getByText(t('rc3_script_disabled'))).toBeTruthy());
      await answer(await nextConfig(), 200, serverConfig(IDENTITY_ON));
      expect(screen.getByText(t('rc3_script_disabled'))).toBeTruthy();
      expect(panelsShown()).toEqual([]);
      expect(identityCalls()).toEqual([]);
    });

    it('H4. no approved script: the step points to Step 2 and no card shows; the page still reads the identity list once', async () => {
      upstream.value = NO_RUN;
      await loadPage(IDENTITY_ON);
      expect(screen.getByText(t('rc3_step_approve_script_first'))).toBeTruthy();
      fireEvent.click(screen.getByText(t('rc3_go_approve_script')).closest('button') as HTMLButtonElement);
      expect(app.setCurrentStage).toHaveBeenCalledWith(40);
      await answer(await nextRead(), 200, listOf(V3));
      expect(panelsShown()).toEqual([]);
      expect(identityLog()).toEqual([READ('p1')]);
    });
  });

  // M0 CP1.3, S3-005 final pass: the card's identity reference and Draw come from one list, the page's: Draw gets the
  // page's `forDraw`, which goes by that list once confirmed. The card's own wording is tested with the real sheets hook
  // (SheetEditArea.identity.test.tsx), as this page's sheets hook is a stand-in.
  describe('I. Draw goes by the identity list the page shows, once confirmed', () => {
    const lookupOf = () => {
      const lookup = (sheetStore.draw.mock.lastCall as unknown[] | undefined)?.[1] as Rc3DrawIdentity | undefined;
      expect(typeof lookup).toBe('function');
      return lookup!;
    };
    const article = () => allByRowId(document, 'C_P').find((el) => el.tagName === 'SPAN')?.closest('article') as HTMLElement;

    it('I1. pressed before the list is read: joins that read (no second request); after, the confirmed list, no read', async () => {
      await loadPage(IDENTITY_ON);
      const read = await nextRead('p1');
      fireEvent.click(within(article()).getByText(t('rc3_sheets_redraw')));
      expect(sheetStore.draw).toHaveBeenLastCalledWith(expect.objectContaining({ id: 'C_P', docId: 'docP' }), expect.any(Function));
      let first!: Promise<unknown>;
      act(() => {
        first = lookupOf()('p1');
      });
      await answer(read, 200, listOf(V3));
      await expect(first).resolves.toEqual({ status: 'current', list: listOf(V3), shown: false });
      await ready(V3);
      fireEvent.click(within(article()).getByText(t('rc3_sheets_redraw')));
      let second: unknown;
      await act(async () => {
        second = await lookupOf()('p1');
      });
      expect(second).toEqual({ status: 'current', list: listOf(V3), shown: true });
      expect(identityLog()).toEqual([READ('p1')]);
    });

    it('I2. a failed read is read once more; if that fails, no list to send from (the last one only as shown)', async () => {
      await loadPage(IDENTITY_ON);
      await cutOff(await nextRead('p1'));
      fireEvent.click(within(article()).getByText(t('rc3_sheets_redraw')));
      let got!: Promise<unknown>;
      act(() => {
        got = lookupOf()('p1');
      });
      await cutOff(await nextRead('p1'));
      await expect(got).resolves.toEqual({ status: 'unchecked', previous: null });
      // A sheet change reads the list again and it arrives; a read after the next change fails: the last list stays
      // shown (the card says it is the last read), and Draw reads once more before it would send from it.
      await sheetRedrawn('p1', 'C_C');
      await answer(await nextRead('p1'), 200, listOf(V3));
      await ready(V3);
      await sheetRedrawn('p1', 'C_T');
      await cutOff(await nextRead('p1'));
      await waitFor(() => expect(staleOn()).not.toBeNull());
      fireEvent.click(within(article()).getByText(t('rc3_sheets_redraw')));
      act(() => {
        got = lookupOf()('p1');
      });
      await cutOff(await nextRead('p1'));
      await expect(got).resolves.toEqual({ status: 'unchecked', previous: listOf(V3) });
      // The page's list was read once more, and it shows that too.
      expect(staleOn()).not.toBeNull();
    });
  });
});
