// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { ProjectProvider } from '@/contexts/ProjectContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import type { Rc3IdentityList } from '@/lib/rc3/rc3Identity';
import { resetRc3ConfigForTests } from '@/lib/rc3/useRc3Config';
import type { ProjectMetadata, PropDocument } from '../../services/firestore/types';
import { installFakeIntersectionObserver } from '../components/fakeIntersectionObserver';

/**
 * M0 CP1.4 (S3-005): Character Linking in the real Step 3 composition. The real sheets step (`Rc3SheetsStep`) under the
 * real project loader, `ProjectProvider` and `LanguageProvider`, with the real sheets hook (`useRc3Sheets`), identity
 * hook (`useRc3Identity`), config hook (`useRc3Config`), identity client, card (`SheetEditArea`), name wiring and Draw
 * button. Stand-ins only at the edges: the network (`fetch`; every request is held until the test answers it), the
 * Firestore services the sheets hook reads and writes, the run snapshot (a store the test fills), the studio's own
 * contexts, the router, and the panels this page has that are not about linking.
 *
 * The story: Mina (C_MINA_PRESENT, drawn, with a face crop) and Mina as a child (C_MINA_CHILD), linked to her, age 8.
 * Both are named "Mina" in the story pack, so the page tells them apart ("Mina (현재)"), while the same-person sentence
 * Draw sends uses the sheet's own label ("Mina").
 */

const app = vi.hoisted(() => ({
  setCurrentStage: vi.fn(),
  setRc3Selection: vi.fn(),
  selection: { partIndex: null, runId: null, directionId: null, storyboardId: null },
  settings: { genreHint: 'romance_fantasy' },
}));
vi.mock('../../MithrilContext', () => ({
  useMithril: () => ({
    projectType: 'text-to-video-rc3',
    setCurrentStage: app.setCurrentStage,
    rc3Selection: app.selection,
    setRc3Selection: app.setRc3Selection,
    storySourceDigests: null,
    storySourceState: null,
    customApiKey: '',
    pipelineSettings: app.settings,
  }),
}));
const auth = vi.hoisted(() => ({ user: { id: 'u1', displayName: 'PD', email: 'pd@example.test', role: 'admin' } }));
vi.mock('../../auth/MithrilAuthContext', () => ({ useMithrilAuth: () => ({ user: auth.user }) }));
const router = vi.hoisted(() => ({ replace: vi.fn(), push: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => router }));
const projects = vi.hoisted(() => ({ getProject: vi.fn() }));
vi.mock('../../services/firestore', () => ({ getProject: projects.getProject, recordPromptProvenance: vi.fn() }));

// The approved run, as a snapshot the test delivers (before the server's config, in these tests).
const upstream = vi.hoisted(() => {
  let value: unknown = null;
  const listeners = new Set<() => void>();
  return {
    get: () => value,
    set(next: unknown) {
      value = next;
      for (const listener of listeners) listener();
    },
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
});
vi.mock('../hooks/useRc3Upstream', async () => {
  const { useSyncExternalStore } = await import('react');
  return { useRc3Upstream: () => useSyncExternalStore(upstream.subscribe, upstream.get) };
});

// The Firestore services the real sheets hook uses: sheet entries, the job snapshot, the draw records, the prompt save.
const fs = vi.hoisted(() => ({
  props: {} as Record<string, unknown[]>,
  jobs: new Map<string, (jobs: unknown[]) => void>(),
  getProps: vi.fn(),
  getBackgrounds: vi.fn(),
  getIdConverter: vi.fn(),
  markPending: vi.fn(),
  applyDraw: vi.fn(),
  updateProp: vi.fn(),
  updatePrompt: vi.fn(),
  translate: vi.fn(),
}));
vi.mock('../../services/firestore/propDesigner', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  getProps: fs.getProps,
  updateProp: fs.updateProp,
  updatePropDesignSheetPrompt: fs.updatePrompt,
}));
vi.mock('../../services/firestore/bgSheet', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  getBackgrounds: fs.getBackgrounds,
}));
vi.mock('../../services/firestore/idConverter', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  getIdConverter: fs.getIdConverter,
}));
vi.mock('../../services/firestore/rc3Sheets', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  markPropSheetDrawPending: fs.markPending,
  applyPropSheetDraw: fs.applyDraw,
}));
vi.mock('../../services/firestore/jobQueue', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  subscribeToProjectPropDesignJobs: (projectId: string, onJobs: (jobs: unknown[]) => void) => {
    fs.jobs.set(projectId, onJobs);
    return () => {
      if (fs.jobs.get(projectId) === onJobs) fs.jobs.delete(projectId);
    };
  },
}));
vi.mock('../../hooks/useTranslateOnSave', () => ({ useTranslateOnSave: () => ({ save: fs.translate }) }));
// Panels of this page that are not about linking.
vi.mock('../hooks/useRc3StyleProfile', () => ({ useRc3StyleProfile: () => ({ profile: null, save: async () => {} }) }));
const noProfiles = vi.hoisted(() => [] as unknown[]);
vi.mock('../hooks/useRc3VoiceProfiles', () => ({ useRc3VoiceProfiles: () => noProfiles }));
vi.mock('../components/VoiceCastPanel', () => ({ VoiceCastPanel: () => <div data-testid="voice-cast" /> }));
vi.mock('../components/RoomReviewPanel', () => ({
  RoomReviewPanel: (p: { backgroundId: string }) => <div data-testid={`room-review-${p.backgroundId}`} />,
}));

import MithrilProjectLoader from '../../MithrilProjectLoader';
import Rc3SheetsStep from './Rc3SheetsStep';

type Lang = 'ko' | 'en';
let lang: Lang = 'ko';
const t = (key: TranslationKey) => translate(key, lang);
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
  body: Record<string, unknown> | undefined;
  reply: Deferred<FakeResponse>;
  claimed: boolean;
  answered: boolean;
}
let calls: Call[] = [];
function fakeFetch(input: RequestInfo | URL, init?: RequestInit): Promise<FakeResponse> {
  const call: Call = {
    method: (init?.method ?? 'GET').toUpperCase(),
    url: String(input),
    body: init?.body == null ? undefined : JSON.parse(String(init.body)),
    reply: deferred<FakeResponse>(),
    claimed: false,
    answered: false,
  };
  calls.push(call);
  return call.reply.promise;
}
const SUBMIT = '/api/prop-design/orchestrator/submit';
const isIdentity = (c: Call) => c.url.startsWith('/api/rc3-identity');
const identityLog = () => calls.filter(isIdentity).map((c) => `${c.method} ${c.url}`);
const READ = (projectId: string) => `GET /api/rc3-identity?projectId=${projectId}`;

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
const nextConfig = () => nextCall((c) => c.url === '/api/rc3-config', 'config read');
const nextRead = (projectId = 'p1') => nextCall((c) => c.method === 'GET' && c.url === `/api/rc3-identity?projectId=${projectId}`, `identity read of ${projectId}`);
const nextSubmit = () => nextCall((c) => c.method === 'POST' && c.url === SUBMIT, 'draw request');
async function answer(call: Call, status: number, body: unknown) {
  expect(call.answered).toBe(false);
  call.answered = true;
  await act(async () => call.reply.resolve({ ok: status >= 200 && status < 300, status, json: async () => body }));
  await settle();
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

const serverConfig = (identityAssets: boolean) => ({
  qualityProfile: 'rc3.v4',
  reviewOverride: false,
  workflowContract: false,
  exportContract: false,
  providerReadiness: false,
  fidelityContract: false,
  shotSpec: false,
  identityAssets,
  placeSets: false,
  durationPlanner: false,
  voiceIdentity: false,
  voiceStages: false,
  seriesAssets: false,
  voiceDelivery: false,
  stateReview: { enabled: false, accept: false, notAcceptable: [] },
  sequentialKeyframes: false,
  neighbourRedraw: false,
  step3Foundation: false,
  step3SheetPromptGuard: false,
});
const RUN = {
  id: 'run00001',
  status: 'ready',
  brief: { style: 'webtoon style' },
  storyPack: {
    entities: [
      { entity_id: 'C_MINA_PRESENT', display_name: 'Mina', facts: 'A tall woman with red hair.' },
      { entity_id: 'C_MINA_CHILD', display_name: 'Mina', facts: 'A small girl.' },
    ],
    locations: [{ location_id: 'L_CAFE', display_name: 'Cafe', facts: 'Small corner cafe.' }],
  },
  script: { scenes: [{ location_ref: 'L_CAFE', beats: [{ actor_refs: ['C_MINA_PRESENT', 'C_MINA_CHILD'] }] }] },
};
const NO_RUN = { runs: [], run: null, runTags: {}, directions: [], direction: null, storyboards: [], storyboard: null, frames: [] };
const WITH_RUN = { ...NO_RUN, runs: [RUN], run: RUN };
const project = (id: string) =>
  ({ id, name: `Project ${id}`, projectType: 'text-to-video-rc3', currentStage: SHEETS_STAGE, ownerId: 'u1' }) as unknown as ProjectMetadata;

const sheetOf = (pid: string) => `https://cdn.test/${pid}/mina.png`;
const faceOf = (pid: string) => `https://cdn.test/${pid}/crops/mina-face.webp`;
const uploadsOf = (pid: string) => [1, 2, 3, 4].map((n) => `https://cdn.test/${pid}/uploads/child-${n}.webp`);
/** The sheet entries: adult Mina drawn; the child with an entry, not drawn yet, and `childRefs` uploaded. */
const propsOf = (pid: string, childRefs: string[] = []) =>
  [
    { id: 'docM', name: 'C_MINA_PRESENT', category: 'character', description: '', designSheetImageRef: sheetOf(pid), sheetDrawnAt: 1000 },
    { id: 'docC', name: 'C_MINA_CHILD', category: 'character', description: '', designSheetImageRef: '', referenceImageRefs: childRefs },
  ] as unknown as PropDocument[];
const LINK = { inheritsFrom: 'C_MINA_PRESENT', ageNote: 'age 8', constraints: [], version: 1 };
/** The server's identity list: adult Mina with a face crop (or, `face` false, crops rejected), the child linked or not. */
const identityList = (pid: string, { face = true, link = true } = {}): Rc3IdentityList => ({
  rows: [
    {
      entityId: 'C_MINA_PRESENT',
      name: 'Mina',
      sheetImageRef: sheetOf(pid),
      usable: face,
      record: null,
      crops: { key: 'k1', status: face ? 'auto' : 'rejected', crops: { face: faceOf(pid) } },
    },
  ],
  records: link ? { C_MINA_CHILD: LINK } : {},
  findings: [],
});
const SENTENCE =
  "This is the same person as Mina, age 8. Keep the identity anchor's hair colour, eye colour and face shape; change only what the age changes.";
const ANCHOR_CLAUSE = 'Use the supplied identity anchor image as the PRIMARY reference';

// ---------------------------------------------------------------------------------------------------------------------
// The page.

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
const stepShown = () => screen.queryByText(t('rc3_sheets_title')) !== null;
const loadingProject = () => screen.queryByText(t('mithril_studio_loading_project')) !== null;

/** A character's card (every card stays mounted; only the open one is shown). */
const cardOf = (id: string) => screen.getAllByTitle(id).find((el) => el.tagName === 'SPAN')?.closest('article') as HTMLElement;
const inCard = (id = 'C_MINA_CHILD') => within(cardOf(id));
/** The producer opens a card from the list beside the cards. */
const openCard = (id = 'C_MINA_CHILD') =>
  fireEvent.click(within(screen.getByRole('navigation', { name: t('rc3_sheets_title') })).getByTitle(id));
/** The card's Draw button ("Redraw" once the card has a sheet). */
const drawButton = (id = 'C_MINA_CHILD') =>
  (inCard(id).queryByText(t('rc3_sheets_redraw')) ?? inCard(id).getByText(t('rc3_sheets_draw'))).closest('button') as HTMLButtonElement;
const openEdit = (id = 'C_MINA_CHILD') => fireEvent.click(inCard(id).getByRole('button', { name: new RegExp(t('rc3_sheets_edit')) }));
const promptBox = (id = 'C_MINA_CHILD') => inCard(id).getByLabelText(t('rc3_sheets_prompt')) as HTMLTextAreaElement;
const statusOf = (id = 'C_MINA_CHILD') => inCard(id).queryByTestId(`sheet-identity-status-${id}`);
const noticeOf = (id = 'C_MINA_CHILD') => inCard(id).queryByTestId(`sheet-identity-notice-${id}`);
const summaryOf = (id = 'C_MINA_CHILD') => inCard(id).queryByTestId(`sheet-identity-${id}`);
const tileOf = (id = 'C_MINA_CHILD') => inCard(id).queryByTestId(`sheet-ref-identity-${id}`);
const sentMarks = (id = 'C_MINA_CHILD') => inCard(id).queryAllByTestId(`sheet-ref-${id}`).map((li) => li.getAttribute('data-sent'));
/** How the page names adult Mina: told apart from the child, in the PD's language. */
const baseName = () => `Mina (${t('rc3_label_variant_present')})`;

/**
 * Step 3 opens: the loader reads the project, the step asks for the server's config, the run snapshot arrives first,
 * then the config (identity assets on), and the page asks for the identity list. Returns that read, not answered.
 */
async function openPage(projectId = 'p1') {
  resetRc3ConfigForTests();
  at = { projectId, stage: SHEETS_STAGE };
  view = render(show());
  await waitFor(() => expect(stepShown()).toBe(true));
  const config = await nextConfig();
  act(() => upstream.set(WITH_RUN));
  await waitFor(() => expect(cardOf('C_MINA_CHILD')).toBeTruthy());
  // Before the config, identity assets are off: no identity read, nothing about identity on the card.
  expect(identityLog()).toEqual([]);
  expect(summaryOf()).toBeNull();
  expect(statusOf()).toBeNull();
  await answer(config, 200, serverConfig(true));
  return nextRead(projectId);
}

beforeEach(() => {
  calls = [];
  lang = 'ko';
  localStorage.clear();
  vi.stubGlobal('fetch', vi.fn(fakeFetch));
  vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', 'true');
  installFakeIntersectionObserver();
  resetRc3ConfigForTests();
  projects.getProject.mockReset().mockImplementation(async (id: string) => project(id));
  upstream.set(NO_RUN);
  fs.props = { p1: propsOf('p1'), p2: propsOf('p2') };
  fs.jobs.clear();
  fs.getProps.mockReset().mockImplementation(async (pid: string) => fs.props[pid] ?? []);
  fs.getBackgrounds.mockReset().mockResolvedValue([]);
  fs.getIdConverter.mockReset().mockResolvedValue(null);
  fs.markPending.mockReset().mockResolvedValue(undefined);
  fs.applyDraw.mockReset();
  fs.updateProp.mockReset().mockResolvedValue(undefined);
  fs.updatePrompt.mockReset().mockResolvedValue(undefined);
  fs.translate.mockReset().mockImplementation(async (value: string) => ({ finalValue: value, sourceKo: null }));
});
afterEach(() => {
  cleanup();
  const unhandled = calls.filter((c) => !c.claimed && !c.answered).map((c) => `${c.method} ${c.url}`);
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  resetRc3ConfigForTests();
  // Every request the page made was taken by a test step.
  expect(unhandled).toEqual([]);
});

// ---------------------------------------------------------------------------------------------------------------------

describe('M0 CP1.4: Character Linking on the real Step 3 page', () => {
  for (const which of ['ko', 'en'] as const) {
    it(`1 (${which}). run first, config later, then the list: the child's card and its Draw use the same base identity`, async () => {
      lang = which;
      if (which === 'en') localStorage.setItem('language_override', 'en');
      const read = await openPage();
      // While the list is on its way, the card says it is checking.
      await waitFor(() => expect(statusOf()?.getAttribute('data-state')).toBe('loading'));
      await answer(read, 200, identityList('p1'));
      openCard();

      // The card: whose identity, which picture, named as the page names adult Mina.
      const summary = await inCard().findByTestId('sheet-identity-C_MINA_CHILD');
      expect(statusOf()).toBeNull();
      expect(summary.getAttribute('data-source')).toBe('face');
      expect(summary.textContent).toContain(interpolate(t('rc3_sheets_identity_next'), { base: baseName() }));
      expect(inCard().getByTestId('sheet-identity-source-C_MINA_CHILD').textContent).toBe(
        interpolate(t('rc3_sheets_identity_face'), { base: baseName() })
      );
      expect(inCard().getByTestId('sheet-identity-image-C_MINA_CHILD').getAttribute('src')).toBe(faceOf('p1'));
      openEdit();
      const box = promptBox().value;
      const sentence = inCard().getByTestId('sheet-identity-sentence-C_MINA_CHILD').textContent;
      expect(sentence).toBe(SENTENCE);
      expect(box).toContain(ANCHOR_CLAUSE);
      expect(box).toContain('A small girl.');
      expect(inCard().getByTestId('sheet-ref-identity-C_MINA_CHILD').querySelector('img')!.getAttribute('src')).toBe(faceOf('p1'));

      // The producer presses Draw: exactly what the card shows is sent, from the list the card shows (no read of its own).
      fireEvent.click(drawButton());
      const submit = await nextSubmit();
      expect(submit.body).toMatchObject({
        projectId: 'p1',
        propId: 'docC',
        category: 'character',
        prompt: `${box} ${sentence}`,
        identityAnchorImages: [faceOf('p1')],
      });
      expect(identityLog()).toEqual([READ('p1')]);
      await answer(submit, 200, { jobId: 'job-1' });
      expect(fs.markPending).toHaveBeenCalledWith('p1', 'docC', expect.objectContaining({ jobId: 'job-1', references: [faceOf('p1')] }));
      // The card showed it before the click: no notice afterwards.
      expect(noticeOf()).toBeNull();
    });
  }

  it('2a. list still loading: Draw reads it itself and sends the face; the card shows that, then follows the page list when it arrives', async () => {
    const U = uploadsOf('p1');
    fs.props = { p1: propsOf('p1', U) };
    const pageRead = await openPage();
    openCard();
    openEdit();
    await waitFor(() => expect(statusOf()?.getAttribute('data-state')).toBe('loading'));
    expect(sentMarks()).toEqual(['true', 'true', 'true', 'true']);
    expect(tileOf()).toBeNull();

    fireEvent.click(drawButton());
    // Draw's own read (the page's is still on its way) finds the link and the face.
    await answer(await nextRead(), 200, identityList('p1'));
    const submit = await nextSubmit();
    expect(submit.body?.identityAnchorImages).toEqual([faceOf('p1'), U[0], U[1], U[2]]);
    expect(submit.body?.prompt).toContain(SENTENCE);
    await answer(submit, 200, { jobId: 'job-1' });

    // The card shows what that request sent: the face first, the fourth upload not sent, and why.
    await waitFor(() => expect(noticeOf()?.getAttribute('data-kind')).toBe('used'));
    expect(noticeOf()!.textContent).toBe(
      interpolate(t('rc3_sheets_identity_notice_used'), { base: baseName() }) +
        interpolate(t('rc3_sheets_identity_notice_used_not_sent'), { n: 1, max: 4 })
    );
    expect(statusOf()).toBeNull();
    expect(tileOf()!.querySelector('img')!.getAttribute('src')).toBe(faceOf('p1'));
    expect(sentMarks()).toEqual(['true', 'true', 'true', 'false']);

    // The page's own read arrives: the link was removed meanwhile. The card follows the page list: no identity
    // reference, no "Not sent" mark, every upload sent next time. The notice still tells what the last drawing did.
    await answer(pageRead, 200, identityList('p1', { link: false }));
    await waitFor(() => expect(tileOf()).toBeNull());
    expect(summaryOf()).toBeNull();
    expect(statusOf()).toBeNull();
    expect(sentMarks()).toEqual(['true', 'true', 'true', 'true']);
    expect(noticeOf()?.getAttribute('data-kind')).toBe('used');
    expect(identityLog()).toEqual([READ('p1'), READ('p1')]);
    // The uploads are all still there.
    expect(inCard().getAllByTestId('sheet-ref-C_MINA_CHILD').map((li) => li.querySelector('img')!.getAttribute('src'))).toEqual(U);
  });

  it('2b. first read failed: Draw finds the face; the drawing lands, the page reads the list again and the card follows it', async () => {
    const U = uploadsOf('p1');
    fs.props = { p1: propsOf('p1', U) };
    await cutOff(await openPage());
    openCard();
    openEdit();
    await waitFor(() => expect(statusOf()?.getAttribute('data-state')).toBe('failed'));

    fireEvent.click(drawButton());
    await answer(await nextRead(), 200, identityList('p1'));
    const submit = await nextSubmit();
    expect(submit.body?.identityAnchorImages).toEqual([faceOf('p1'), U[0], U[1], U[2]]);
    await answer(submit, 200, { jobId: 'job-1' });
    await waitFor(() => expect(noticeOf()?.getAttribute('data-kind')).toBe('used'));
    // No "could not check" once Draw has found the reference.
    expect(statusOf()).toBeNull();
    expect(sentMarks()).toEqual(['true', 'true', 'true', 'false']);

    // The drawing lands (the job snapshot), the child now has a sheet, and the page reads the list again: adult Mina's
    // face crop was rejected meanwhile, so the next drawing goes with her whole sheet. The card follows the page list.
    const drawn = 'https://cdn.test/p1/child-1.png';
    fs.applyDraw.mockResolvedValue({
      imageRef: drawn,
      prompt: String(submit.body?.prompt),
      promptSourceKo: null,
      promptBasis: null,
      sheetDrawnAt: Date.parse('2026-11-23T10:02:00Z'),
      currentDraw: null,
      history: [],
    });
    act(() =>
      fs.jobs.get('p1')!([
        {
          id: 'job-1',
          type: 'prop_design_sheet',
          prop_id: 'docC',
          prompt: submit.body?.prompt,
          status: 'completed',
          image_url: drawn,
          created_at: '2026-11-23T10:00:00Z',
          completed_at: '2026-11-23T10:02:00Z',
        },
      ])
    );
    const reread = await nextRead();
    await answer(reread, 200, identityList('p1', { face: false }));
    await waitFor(() => expect(summaryOf()?.getAttribute('data-source')).toBe('sheet'));
    expect(statusOf()).toBeNull();
    expect(tileOf()!.querySelector('img')!.getAttribute('src')).toBe(sheetOf('p1'));
    // The next drawing still has four uploads and a reference: the fourth is still left out, now from the page list.
    expect(sentMarks()).toEqual(['true', 'true', 'true', 'false']);
    expect(inCard().getByTestId('sheet-identity-not-sent-C_MINA_CHILD')).toBeTruthy();
    expect(identityLog()).toEqual([READ('p1'), READ('p1'), READ('p1')]);
  });

  it('3. a prompt being edited is kept when the identity list arrives; leaving the box saves it, and Draw sends it', async () => {
    const pageRead = await openPage();
    openCard();
    openEdit();
    const before = promptBox().value;
    expect(before).not.toContain(ANCHOR_CLAUSE);
    const typed = 'A small girl in a red coat, in my own words.';
    promptBox().focus();
    fireEvent.change(promptBox(), { target: { value: typed } });

    // The list arrives while the producer is still in the box: the card learns the identity, the box keeps the text.
    await answer(pageRead, 200, identityList('p1'));
    await inCard().findByTestId('sheet-identity-C_MINA_CHILD');
    expect(promptBox().value).toBe(typed);
    expect(document.activeElement).toBe(promptBox());
    expect(fs.updatePrompt).not.toHaveBeenCalled();

    // Leaving the box saves the edit as written; the box then shows the saved edit.
    fireEvent.blur(promptBox());
    await waitFor(() => expect(fs.updatePrompt).toHaveBeenCalledWith('p1', 'docC', typed, null));
    await waitFor(() => expect(inCard().getByText(t('rc3_sheets_prompt_edited'))).toBeTruthy());
    expect(promptBox().value).toBe(typed);

    // Draw sends the edit as written, plus the same-person sentence the card shows, with the face first.
    fireEvent.click(drawButton());
    const submit = await nextSubmit();
    expect(submit.body?.prompt).toBe(`${typed} ${SENTENCE}`);
    expect(inCard().getByTestId('sheet-identity-sentence-C_MINA_CHILD').textContent).toBe(SENTENCE);
    expect(submit.body?.identityAnchorImages).toEqual([faceOf('p1')]);
    await answer(submit, 200, { jobId: 'job-1' });
  });

  it('3 (control). with no edit in progress the box follows: the identity clause appears when the list arrives', async () => {
    const pageRead = await openPage();
    openCard();
    openEdit();
    expect(promptBox().value).not.toContain(ANCHOR_CLAUSE);
    await answer(pageRead, 200, identityList('p1'));
    await waitFor(() => expect(promptBox().value).toContain(ANCHOR_CLAUSE));
    // A box left unchanged saves nothing.
    fireEvent.blur(promptBox());
    await settle();
    expect(fs.updatePrompt).not.toHaveBeenCalled();
  });

  it('4. another project: A\'s notices and late draw stay out of B; B shows its own loading and its own list', async () => {
    fs.props = { p1: propsOf('p1', uploadsOf('p1')), p2: propsOf('p2', uploadsOf('p2')) };
    // Project A: the first read failed; Draw on the child finds the face and leaves a notice on A's card.
    await cutOff(await openPage('p1'));
    openCard();
    fireEvent.click(drawButton());
    await answer(await nextRead('p1'), 200, identityList('p1'));
    await answer(await nextSubmit(), 200, { jobId: 'job-a1' });
    await waitFor(() => expect(noticeOf()?.getAttribute('data-kind')).toBe('used'));
    // A second Draw on A (adult Mina's card) is on its way when the producer opens project B.
    openCard('C_MINA_PRESENT');
    fireEvent.click(drawButton('C_MINA_PRESENT'));
    const lateRead = await nextRead('p1');

    const loadingB = deferred<ProjectMetadata>();
    projects.getProject.mockReturnValueOnce(loadingB.promise);
    view.rerender(show({ projectId: 'p2' }));
    await waitFor(() => expect(loadingProject()).toBe(true));
    await act(async () => loadingB.resolve(project('p2')));
    await waitFor(() => expect(stepShown()).toBe(true));
    await waitFor(() => expect(cardOf('C_MINA_CHILD')).toBeTruthy());
    const readB = await nextRead('p2');
    // B: its own list is on its way; nothing of A shows on B's cards.
    await waitFor(() => expect(statusOf()?.getAttribute('data-state')).toBe('loading'));
    for (const id of ['C_MINA_CHILD', 'C_MINA_PRESENT']) expect(noticeOf(id)).toBeNull();
    expect(tileOf()).toBeNull();

    // A's late Draw finishes after the switch (its read fails, its request is answered): still nothing on B.
    await cutOff(lateRead);
    const lateSubmit = await nextSubmit();
    expect(lateSubmit.body?.projectId).toBe('p1');
    await answer(lateSubmit, 200, { jobId: 'job-a2' });
    for (const id of ['C_MINA_CHILD', 'C_MINA_PRESENT']) expect(noticeOf(id)).toBeNull();

    // B's list arrives: B's own face, B's own uploads; the card follows it, with no notice.
    await answer(readB, 200, identityList('p2'));
    openCard();
    await waitFor(() => expect(summaryOf()?.getAttribute('data-source')).toBe('face'));
    expect(inCard().getByTestId('sheet-identity-image-C_MINA_CHILD').getAttribute('src')).toBe(faceOf('p2'));
    expect(noticeOf()).toBeNull();
    expect(statusOf()).toBeNull();
    // B's Draw sends B's face and B's uploads, from B's list.
    fireEvent.click(drawButton());
    const submitB = await nextSubmit();
    expect(submitB.body).toMatchObject({ projectId: 'p2', identityAnchorImages: [faceOf('p2'), ...uploadsOf('p2').slice(0, 3)] });
    await answer(submitB, 200, { jobId: 'job-b1' });
    expect(identityLog()).toEqual([READ('p1'), READ('p1'), READ('p1'), READ('p2')]);
  });
});
