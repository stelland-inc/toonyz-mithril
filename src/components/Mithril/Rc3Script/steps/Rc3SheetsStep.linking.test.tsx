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
  // The prompt, its Korean and its basis are one write (R-2); shown to the tests as the prompt write.
  updateProp: (pid: string, id: string, patch: Record<string, unknown>) =>
    'designSheetPrompt' in patch ? fs.updatePrompt(pid, id, patch.designSheetPrompt, patch.designSheetPromptSourceKo || null) : fs.updateProp(pid, id, patch),
  // The voice picks (not about linking): none, and no Firestore listener.
  subscribeRc3Voices: (_projectId: string, onPicks: (picks: Record<string, string>) => void) => {
    onPicks({});
    return () => {};
  },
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
  writeDescriptionEn: vi.fn(async () => undefined),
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
  subscribeToProjectBgJobs: () => () => {},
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
const nextDecision = () => nextCall((c) => c.method === 'POST' && c.url === '/api/rc3-identity/decision', 'crop decision');
/** No request of this kind is waiting (unclaimed and unanswered). */
const nonePending = (match: (c: Call) => boolean) => !calls.some((c) => !c.claimed && !c.answered && match(c));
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

const cardOf = (id: string) => allByRowId(document, id).find((el) => el.tagName === 'SPAN')?.closest('article') as HTMLElement;
const inCard = (id = 'C_MINA_CHILD') => within(cardOf(id));
/** The producer opens a card from the list beside the cards. */
const openCard = (id = 'C_MINA_CHILD') =>
  fireEvent.click(oneByRowId(screen.getByRole('navigation', { name: t('rc3_sheets_title') }), id));
/** The card's Draw button ("Redraw" once the card has a sheet). */
const drawButton = (id = 'C_MINA_CHILD') =>
  (inCard(id).queryByText(t('rc3_sheets_redraw')) ?? inCard(id).getByText(t('rc3_sheets_draw'))).closest('button') as HTMLButtonElement;
const openEdit = (id = 'C_MINA_CHILD') => fireEvent.click(inCard(id).getByRole('button', { name: new RegExp(t('rc3_sheets_edit')) }));
const statusOf = (id = 'C_MINA_CHILD') => inCard(id).queryByTestId(`sheet-identity-status-${id}`);
const noticeOf = (id = 'C_MINA_CHILD') => inCard(id).queryByTestId(`sheet-identity-notice-${id}`);
const summaryOf = (id = 'C_MINA_CHILD') => inCard(id).queryByTestId(`sheet-identity-${id}`);
const tileOf = (id = 'C_MINA_CHILD') => inCard(id).queryByTestId(`sheet-ref-identity-${id}`);
const sentMarks = (id = 'C_MINA_CHILD') => inCard(id).queryAllByTestId(`sheet-ref-${id}`).map((li) => li.getAttribute('data-sent'));
/** How the page names adult Mina: told apart from the child, in the PD's language. */
const baseName = () => `Mina (${t('rc3_label_variant_present')})`;
/** S3-005 final pass: the child already has a sheet, so its button reads Redraw. */
const CHILD_SHEET = (pid: string) => `https://cdn.test/${pid}/child-0.png`;
const drawnChildPropsOf = (pid: string, childRefs: string[] = []) =>
  propsOf(pid, childRefs).map((p) =>
    p.id === 'docC' ? ({ ...p, designSheetImageRef: CHILD_SHEET(pid), sheetDrawnAt: 2000 } as PropDocument) : p
  );
/** The child's drawing lands (its job snapshot completes): the child's sheet changes, so the page reads the list again. */
function childDrawLands(pid: string, jobId: string, prompt: unknown) {
  const drawn = `https://cdn.test/${pid}/${jobId}.png`;
  fs.applyDraw.mockResolvedValue({
    imageRef: drawn,
    prompt: String(prompt),
    promptSourceKo: null,
    promptBasis: null,
    sheetDrawnAt: Date.parse('2026-11-23T10:02:00Z'),
    currentDraw: null,
    history: [],
  });
  act(() =>
    fs.jobs.get(pid)!([
      {
        id: jobId,
        type: 'prop_design_sheet',
        prop_id: 'docC',
        prompt,
        status: 'completed',
        image_url: drawn,
        created_at: '2026-11-23T10:00:00Z',
        completed_at: '2026-11-23T10:02:00Z',
      },
    ])
  );
}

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
      // #1097: no prompt box and no sentence on the card; a notice names the base.
      expect(inCard().queryByTestId('sheet-identity-sentence-C_MINA_CHILD')).toBeNull();
      expect(inCard().getByTestId('sheet-identity-added-notice-C_MINA_CHILD').textContent).toBe(
        interpolate(t('rc3_sheets_identity_notice'), { name: baseName() })
      );
      expect(inCard().getByTestId('sheet-ref-identity-C_MINA_CHILD').querySelector('img')!.getAttribute('src')).toBe(faceOf('p1'));

      // The producer presses Draw: exactly what the card shows is sent, from the list the card shows (no read of its own).
      fireEvent.click(drawButton());
      const submit = await nextSubmit();
      expect(submit.body).toMatchObject({
        projectId: 'p1',
        propId: 'docC',
        category: 'character',
        prompt: expect.stringContaining('A small girl.'),
        identityAnchorImages: [faceOf('p1')],
      });
      expect(submit.body?.prompt).toContain(ANCHOR_CLAUSE);
      expect((submit.body?.prompt as string).endsWith(SENTENCE)).toBe(true);
      expect(identityLog()).toEqual([READ('p1')]);
      await answer(submit, 200, { jobId: 'job-1' });
      expect(fs.markPending).toHaveBeenCalledWith('p1', 'docC', expect.objectContaining({ jobId: 'job-1', references: [faceOf('p1')] }));
      // The card showed it before the click: no notice afterwards.
      expect(noticeOf()).toBeNull();
    });
  }

  it('2a. list still loading: Draw joins the page\'s read (no second request), sends the face, and the card shows that list', async () => {
    const U = uploadsOf('p1');
    fs.props = { p1: propsOf('p1', U) };
    const pageRead = await openPage();
    openCard();
    openEdit();
    await waitFor(() => expect(statusOf()?.getAttribute('data-state')).toBe('loading'));
    expect(sentMarks()).toEqual(['true', 'true', 'true', 'true']);
    expect(tileOf()).toBeNull();

    // S3-005 final pass: Draw waits for the read the card is showing; it makes none of its own, and sends nothing yet.
    fireEvent.click(drawButton());
    await settle();
    expect(nonePending((c) => c.url === SUBMIT)).toBe(true);
    expect(identityLog()).toEqual([READ('p1')]);
    await answer(pageRead, 200, identityList('p1'));
    const submit = await nextSubmit();
    expect(submit.body?.identityAnchorImages).toEqual([faceOf('p1'), U[0], U[1], U[2]]);
    expect(submit.body?.prompt).toContain(SENTENCE);
    await answer(submit, 200, { jobId: 'job-1' });

    // The card shows the same list Draw went by: the face first, the fourth upload not sent next time either, and the
    // last drawing's notice (the card could not show it before the press). The upload it left out is the one the next
    // drawing leaves out too, which the card's own line says: the notice does not say it again.
    expect(statusOf()).toBeNull();
    expect(summaryOf()?.getAttribute('data-source')).toBe('face');
    expect(tileOf()!.querySelector('img')!.getAttribute('src')).toBe((submit.body?.identityAnchorImages as string[])[0]);
    expect(sentMarks()).toEqual(['true', 'true', 'true', 'false']);
    expect(inCard().getByTestId('sheet-identity-not-sent-C_MINA_CHILD').textContent).toBe(
      interpolate(t('rc3_sheets_identity_not_sent'), { n: 1, max: 4 })
    );
    await waitFor(() => expect(noticeOf()?.getAttribute('data-kind')).toBe('used'));
    expect(noticeOf()!.textContent).toBe(interpolate(t('rc3_sheets_identity_notice_used'), { base: baseName() }));
    expect(identityLog()).toEqual([READ('p1')]);
    // The uploads are all still there.
    expect(inCard().getAllByTestId('sheet-ref-C_MINA_CHILD').map((li) => li.querySelector('img')!.getAttribute('src'))).toEqual(U);
  });

  it('2a (link removed meanwhile). the read Draw joins says unlinked: no reference sent, none shown, no notice', async () => {
    const U = uploadsOf('p1');
    fs.props = { p1: propsOf('p1', U) };
    const pageRead = await openPage();
    openCard();
    openEdit();
    fireEvent.click(drawButton());
    await answer(pageRead, 200, identityList('p1', { link: false }));
    const submit = await nextSubmit();
    expect(submit.body?.identityAnchorImages).toEqual(U);
    expect(submit.body?.prompt).not.toContain('This is the same person as');
    await answer(submit, 200, { jobId: 'job-1' });
    expect(tileOf()).toBeNull();
    expect(summaryOf()).toBeNull();
    expect(noticeOf()).toBeNull();
    expect(sentMarks()).toEqual(['true', 'true', 'true', 'true']);
  });

  it('2b. first read failed: Draw reads it once more, as the card shows; the drawing lands, and the card follows the next read', async () => {
    const U = uploadsOf('p1');
    fs.props = { p1: propsOf('p1', U) };
    await cutOff(await openPage());
    openCard();
    openEdit();
    await waitFor(() => expect(statusOf()?.getAttribute('data-state')).toBe('failed'));
    expect(statusOf()!.textContent).toBe(interpolate(t('rc3_sheets_identity_list_failed'), { action: t('rc3_sheets_draw') }));

    fireEvent.click(drawButton());
    // The page's own read, again: while it is on its way the card says it is checking.
    const again = await nextRead();
    await waitFor(() => expect(statusOf()?.getAttribute('data-state')).toBe('loading'));
    await answer(again, 200, identityList('p1'));
    const submit = await nextSubmit();
    expect(submit.body?.identityAnchorImages).toEqual([faceOf('p1'), U[0], U[1], U[2]]);
    await answer(submit, 200, { jobId: 'job-1' });
    await waitFor(() => expect(noticeOf()?.getAttribute('data-kind')).toBe('used'));
    expect(statusOf()).toBeNull();
    expect(sentMarks()).toEqual(['true', 'true', 'true', 'false']);

    // The drawing lands, the child now has a sheet, and the page reads the list again: adult Mina's face crop was
    // rejected meanwhile, so the next drawing goes with her whole sheet. The card follows the page list.
    childDrawLands('p1', 'job-1', submit.body?.prompt);
    const reread = await nextRead();
    await answer(reread, 200, identityList('p1', { face: false }));
    await waitFor(() => expect(summaryOf()?.getAttribute('data-source')).toBe('sheet'));
    expect(statusOf()).toBeNull();
    expect(tileOf()!.querySelector('img')!.getAttribute('src')).toBe(sheetOf('p1'));
    expect(sentMarks()).toEqual(['true', 'true', 'true', 'false']);
    expect(inCard().getByTestId('sheet-identity-not-sent-C_MINA_CHILD')).toBeTruthy();
    // B: the child has a sheet now; its button and every line naming it say Redraw.
    expect(drawButton().textContent).toBe(t('rc3_sheets_redraw'));
    expect(identityLog()).toEqual([READ('p1'), READ('p1'), READ('p1')]);
  });

  it('3 (control). the card has no prompt box; the identity notice appears when the list arrives, and Draw sends the clause', async () => {
    const pageRead = await openPage();
    openCard();
    openEdit();
    expect(inCard().queryByLabelText(/Drawing instructions|그림 지시문/)).toBeNull();
    expect(inCard().queryByTestId('sheet-identity-added-notice-C_MINA_CHILD')).toBeNull();
    await answer(pageRead, 200, identityList('p1'));
    await waitFor(() => expect(inCard().getByTestId('sheet-identity-added-notice-C_MINA_CHILD')).toBeTruthy());
    expect(fs.updatePrompt).not.toHaveBeenCalled();
  });

  it('4. another project: A\'s notices and late draw stay out of B; B shows its own loading and its own list', async () => {
    fs.props = { p1: propsOf('p1', uploadsOf('p1')), p2: propsOf('p2', uploadsOf('p2')) };
    // Project A: the first read failed; Draw on the child reads it once more, finds the face, and leaves a notice.
    await cutOff(await openPage('p1'));
    openCard();
    fireEvent.click(drawButton());
    await answer(await nextRead('p1'), 200, identityList('p1'));
    const submitA = await nextSubmit();
    await answer(submitA, 200, { jobId: 'job-a1' });
    await waitFor(() => expect(noticeOf()?.getAttribute('data-kind')).toBe('used'));
    // The drawing lands and the page reads A's list again; a second Draw of A's linked child waits for that read when the
    // producer opens project B.
    childDrawLands('p1', 'job-a1', submitA.body?.prompt);
    const lateRead = await nextRead('p1');
    fireEvent.click(drawButton());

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

    // A's read answers after the switch: A's late Draw goes for A, with the reference that read confirms for A (never
    // B's, never an earlier one), and makes no further read; still nothing on B.
    await answer(lateRead, 200, identityList('p1'));
    const lateSubmit = await nextSubmit();
    expect(lateSubmit.body?.projectId).toBe('p1');
    expect(lateSubmit.body?.prompt).toContain(SENTENCE);
    expect((lateSubmit.body?.identityAnchorImages as string[])[0]).toBe(faceOf('p1'));
    await answer(lateSubmit, 200, { jobId: 'job-a2' });
    for (const id of ['C_MINA_CHILD', 'C_MINA_PRESENT']) expect(noticeOf(id)).toBeNull();

    // B's list arrives: B's own face, B's own uploads; the card follows it, with no notice.
    await answer(readB, 200, identityList('p2'));
    openCard();
    await waitFor(() => expect(summaryOf()?.getAttribute('data-source')).toBe('face'));
    expect(inCard().getByTestId('sheet-identity-image-C_MINA_CHILD').getAttribute('src')).toBe(faceOf('p2'));
    expect(noticeOf()).toBeNull();
    expect(statusOf()).toBeNull();
    // B's Draw sends B's face and B's uploads, from B's confirmed list (no read of its own).
    fireEvent.click(drawButton());
    const submitB = await nextSubmit();
    expect(submitB.body).toMatchObject({ projectId: 'p2', identityAnchorImages: [faceOf('p2'), ...uploadsOf('p2').slice(0, 3)] });
    await answer(submitB, 200, { jobId: 'job-b1' });
    expect(noticeOf()).toBeNull();
    expect(identityLog()).toEqual([READ('p1'), READ('p1'), READ('p1'), READ('p2')]);
  });
});

// S3-005 final pass: Redraw while the identity list is being refreshed never sends a reference about to be replaced.
describe('S3-005 final pass: Draw during an identity refresh, on the real Step 3 page', () => {
  async function linkedAndDrawn(pid = 'p1') {
    fs.props = { [pid]: drawnChildPropsOf(pid) };
    const read = await openPage(pid);
    await answer(read, 200, identityList(pid));
    openCard();
    await waitFor(() => expect(summaryOf()?.getAttribute('data-source')).toBe('face'));
  }
  /** The producer rejects adult Mina's crops on her card; the request is held until the test answers it. */
  async function rejectAdultFace() {
    openCard('C_MINA_PRESENT');
    fireEvent.click(inCard('C_MINA_PRESENT').getByText(t('rc3_identity_reject')).closest('button') as HTMLButtonElement);
    const decision = await nextDecision();
    expect(decision.body).toMatchObject({ projectId: 'p1', entityId: 'C_MINA_PRESENT', decision: 'rejected' });
    openCard();
    return decision;
  }

  for (const which of ['ko', 'en'] as const) {
    it(`D (${which}). face rejected, Redraw pressed at once: Draw waits, then sends the whole sheet the refresh brings; card agrees`, async () => {
      lang = which;
      if (which === 'en') localStorage.setItem('language_override', 'en');
      await linkedAndDrawn();
      const decision = await rejectAdultFace();
      // The card still shows the face (nothing new is known yet); the producer presses Redraw.
      expect(summaryOf()?.getAttribute('data-source')).toBe('face');
      expect(drawButton().textContent).toBe(t('rc3_sheets_redraw'));
      fireEvent.click(drawButton());
      await settle();
      // Nothing is sent with the face about to be rejected.
      expect(nonePending((c) => c.url === SUBMIT)).toBe(true);
      await answer(decision, 200, { crops: { key: 'k1', status: 'rejected', crops: { face: faceOf('p1') } }, usable: false });
      // The read after the decision is the one Draw goes by.
      const refresh = await nextRead();
      await waitFor(() => expect(inCard().queryByTestId('sheet-identity-updating-C_MINA_CHILD')).not.toBeNull());
      expect(inCard().getByTestId('sheet-identity-updating-C_MINA_CHILD').textContent).toBe(t('rc3_sheets_identity_updating'));
      expect(nonePending((c) => c.url === SUBMIT)).toBe(true);
      await answer(refresh, 200, identityList('p1', { face: false }));
      const submit = await nextSubmit();
      expect(submit.body?.identityAnchorImages).toEqual([sheetOf('p1')]);
      expect(submit.body?.identityAnchorImages).not.toContain(faceOf('p1'));
      expect(submit.body?.prompt).toContain(SENTENCE);
      await answer(submit, 200, { jobId: 'job-1' });
      // Card and Draw agree: the card shows the whole sheet it went with, and says what the last drawing sent.
      expect(summaryOf()?.getAttribute('data-source')).toBe('sheet');
      expect(inCard().getByTestId('sheet-identity-image-C_MINA_CHILD').getAttribute('src')).toBe(sheetOf('p1'));
      expect(inCard().queryByTestId('sheet-identity-updating-C_MINA_CHILD')).toBeNull();
      await waitFor(() => expect(noticeOf()?.getAttribute('data-kind')).toBe('used'));
      // Which picture went: the whole sheet, not the face the card showed before the press.
      expect(noticeOf()!.textContent).toBe(interpolate(t('rc3_sheets_identity_notice_used_sheet'), { base: baseName() }));
      expect(identityLog()).toEqual([READ('p1'), 'POST /api/rc3-identity/decision', READ('p1')]);
    });
  }

  it('D (refresh fails). the read after the decision fails, and the one Draw asks for too: no reference sent, and the card says so', async () => {
    await linkedAndDrawn();
    const decision = await rejectAdultFace();
    fireEvent.click(drawButton());
    await answer(decision, 200, { crops: { key: 'k1', status: 'rejected', crops: { face: faceOf('p1') } }, usable: false });
    await cutOff(await nextRead());
    // Draw reads once more before it would send from the earlier list; that fails too.
    await cutOff(await nextRead());
    const submit = await nextSubmit();
    // The ordinary prompt and no identity reference: never the face from the earlier read.
    expect(submit.body?.identityAnchorImages).toBeUndefined();
    expect(submit.body?.prompt).not.toContain('This is the same person as');
    await answer(submit, 200, { jobId: 'job-1' });
    await waitFor(() => expect(noticeOf()?.getAttribute('data-kind')).toBe('not_refreshed'));
    expect(noticeOf()!.textContent).toBe(interpolate(t('rc3_sheets_identity_notice_not_refreshed'), { base: baseName() }));
    // The card still shows the last read, and says Redraw checks again before using it.
    expect(inCard().getByTestId('sheet-identity-stale-C_MINA_CHILD').textContent).toBe(
      interpolate(t('rc3_sheets_identity_stale'), { action: t('rc3_sheets_redraw') })
    );
    expect(identityLog()).toEqual([READ('p1'), 'POST /api/rc3-identity/decision', READ('p1'), READ('p1')]);
  });

  it('D (stale, then back). a stale list: Redraw reads once more; that read succeeds, and Draw and card go by it', async () => {
    await linkedAndDrawn();
    const decision = await rejectAdultFace();
    await answer(decision, 200, { crops: { key: 'k1', status: 'rejected', crops: { face: faceOf('p1') } }, usable: false });
    await cutOff(await nextRead());
    await waitFor(() => expect(inCard().queryByTestId('sheet-identity-stale-C_MINA_CHILD')).not.toBeNull());
    fireEvent.click(drawButton());
    await answer(await nextRead(), 200, identityList('p1', { face: false }));
    const submit = await nextSubmit();
    expect(submit.body?.identityAnchorImages).toEqual([sheetOf('p1')]);
    await answer(submit, 200, { jobId: 'job-1' });
    expect(summaryOf()?.getAttribute('data-source')).toBe('sheet');
    expect(inCard().queryByTestId('sheet-identity-stale-C_MINA_CHILD')).toBeNull();
  });
});

// S3-005 final pass (A): a base that is not one of this page's cards (renamed, or outside this run's cast).
describe('S3-005 final pass: a linked base that is not a card on this page', () => {
  const OLD_LINK = { inheritsFrom: 'C_MINA_OLD', ageNote: 'age 8', constraints: [], version: 2 };
  const withOldBase = (pid: string, sheet: boolean): Rc3IdentityList => ({
    rows: [
      ...identityList(pid).rows,
      ...(sheet
        ? [{ entityId: 'C_MINA_OLD', name: 'Mina Kim', sheetImageRef: `https://cdn.test/${pid}/mina-old.png`, usable: false, record: null, crops: null }]
        : []),
    ],
    records: { C_MINA_CHILD: OLD_LINK },
    findings: [],
  });

  for (const which of ['ko', 'en'] as const) {
    it(`A (${which}). the project still has its sheet: the card uses it, Draw sends it, and the panel never says it has no sheet`, async () => {
      lang = which;
      if (which === 'en') localStorage.setItem('language_override', 'en');
      fs.props = { p1: propsOf('p1') };
      await answer(await openPage(), 200, withOldBase('p1', true));
      openCard();
      const summary = await inCard().findByTestId('sheet-identity-C_MINA_CHILD');
      expect(summary.getAttribute('data-source')).toBe('sheet');
      expect(summary.textContent).toContain(interpolate(t('rc3_sheets_identity_next'), { base: 'Mina Kim' }));
      const hint = inCard().getByTestId('identity-variant-hint-C_MINA_CHILD').textContent!;
      expect(hint).toBe(interpolate(t('rc3_identity_variant_unavailable'), { base: 'Mina Kim' }));
      expect(hint).not.toContain('C_MINA_OLD');
      expect(hint).not.toMatch(which === 'en' ? /no sheet/ : /시트가 없|설정화가 없/);
      // The form shows the saved base as it is, by name, never as "None" and never by its ID.
      const held = inCard().getByTestId('identity-variant-held-C_MINA_CHILD');
      expect(held.textContent).toBe(interpolate(t('rc3_identity_variant_option_unavailable'), { base: 'Mina Kim' }));
      fireEvent.click(drawButton());
      const submit = await nextSubmit();
      expect(submit.body?.identityAnchorImages).toEqual(['https://cdn.test/p1/mina-old.png']);
      await answer(submit, 200, { jobId: 'job-1' });
      expect(noticeOf()).toBeNull();
    });
  }

  // Step 3 raw-ID follow-up (E2, owner decision Q5): a base outside the page is still spelled out, never shown by its ID,
  // now with its version word in the page's language: "Mina (노년)" / "Mina (old)" (it was "Mina Old").
  const minaOld = () => `Mina (${t('rc3_label_variant_old')})`;

  it('A. no sheet of it in the project: the card says the drawing goes without it (no "draw it first"); names, not IDs', async () => {
    fs.props = { p1: propsOf('p1') };
    await answer(await openPage(), 200, withOldBase('p1', false));
    openCard();
    await waitFor(() => expect(statusOf()?.getAttribute('data-state')).toBe('unavailable'));
    expect(statusOf()!.textContent).toBe(interpolate(t('rc3_sheets_identity_unavailable_elsewhere'), { base: minaOld() }));
    expect(inCard().getByTestId('identity-variant-hint-C_MINA_CHILD').textContent).toBe(
      interpolate(t('rc3_identity_variant_unavailable'), { base: minaOld() })
    );
    expect(cardOf('C_MINA_CHILD').textContent).not.toContain('C_MINA_OLD');
    fireEvent.click(drawButton());
    const submit = await nextSubmit();
    expect(submit.body?.prompt).not.toContain('This is the same person as');
    await answer(submit, 200, { jobId: 'job-1' });
    // The card's line said so before the press, and still does: no second message.
    expect(noticeOf()).toBeNull();
  });

  // S3-005 review R-1: the server names an identity row by the ID its sheet was built from (`rc3_identity.py`), so
  // the list's `name` for a base the page does not name is `C_MINA_OLD` itself, not a display name.
  for (const which of ['ko', 'en'] as const) {
    it(`R-1 (${which}). the list names the base by its ID, as the server does: the card spells it; what is sent is unchanged`, async () => {
      lang = which;
      if (which === 'en') localStorage.setItem('language_override', 'en');
      fs.props = { p1: propsOf('p1') };
      const list = withOldBase('p1', true);
      list.rows = list.rows.map((r) => (r.entityId === 'C_MINA_OLD' ? { ...r, name: 'C_MINA_OLD' } : r));
      await answer(await openPage(), 200, list);
      openCard();
      const summary = await inCard().findByTestId('sheet-identity-C_MINA_CHILD');
      expect(summary.textContent).toContain(interpolate(t('rc3_sheets_identity_next'), { base: minaOld() }));
      expect(summary.textContent).not.toContain('C_MINA_OLD');
      const alt = interpolate(t('rc3_sheets_identity_image_alt'), { base: minaOld() });
      expect(inCard().getByTestId('sheet-identity-image-C_MINA_CHILD').getAttribute('alt')).toBe(alt);
      // The panel names it the same way.
      expect(inCard().getByTestId('identity-variant-hint-C_MINA_CHILD').textContent).toBe(
        interpolate(t('rc3_identity_variant_unavailable'), { base: minaOld() })
      );
      openEdit();
      expect(tileOf()!.querySelector('img')!.getAttribute('alt')).toBe(alt);
      // Display only: the card's notice spells the base the page's way; the sentence the drawing sends still names the
      // base as before (S3-008).
      expect(inCard().getByTestId('sheet-identity-added-notice-C_MINA_CHILD').textContent).toBe(
        interpolate(t('rc3_sheets_identity_notice'), { name: minaOld() })
      );
      expect(inCard().getByTestId('sheet-identity-added-notice-C_MINA_CHILD').textContent).not.toContain('C_MINA_OLD');
      fireEvent.click(drawButton());
      const submit = await nextSubmit();
      expect(submit.body?.prompt).toContain('This is the same person as C_MINA_OLD, age 8.');
      expect(submit.body?.identityAnchorImages).toEqual(['https://cdn.test/p1/mina-old.png']);
      await answer(submit, 200, { jobId: 'job-1' });
    });
  }

  it('the panel names the versions as the page does: no IDs in the base list', async () => {
    fs.props = { p1: drawnChildPropsOf('p1') };
    await answer(await openPage(), 200, identityList('p1'));
    openCard();
    const select = inCard().getByTestId('identity-variant-C_MINA_CHILD') as HTMLSelectElement;
    const names = Array.from(select.options).map((o) => o.textContent);
    expect(names).toEqual([t('rc3_identity_variant_none'), baseName()]);
    expect(inCard().getByTestId('identity-variant-hint-C_MINA_CHILD').textContent).toBe(
      interpolate(t('rc3_identity_variant_hint'), { base: baseName() })
    );
  });
});

// ---------------------------------------------------------------------------------------------------------------------

describe('S3-004b CP4.2 and CP4.3 on the real Step 3 page (the guard switched on in this test only)', () => {
  // The child's story text: a look, a personality clause and a hidden-face rule. Written from the rules: unconfirmed,
  // only the personality clause is suggested; with the face-hidden constraint saved, the rule is suggested too.
  // eslint-disable-next-line mithril/no-raw-hangul -- story text the guard reads, not UI copy
  const [HAIR, CALM, RULE] = ['긴 흑발', '차분한 성격', '얼굴이 보이지 않음'];
  const STORY = `${HAIR}, ${CALM}, ${RULE}`;
  const runWith = (story: string) => ({
    ...RUN,
    storyPack: { ...RUN.storyPack, entities: [RUN.storyPack.entities[0], { entity_id: 'C_MINA_CHILD', display_name: 'Mina', facts: story }] },
  });
  const HIDDEN = { inheritsFrom: null, ageNote: '', constraints: [{ kind: 'face_hidden' }], version: 1 };

  const GUARD_ON: Record<string, unknown> = { ...serverConfig(true), step3Foundation: true, step3SheetPromptGuard: true };
  async function openGuardPage(records: Record<string, unknown> = {}, story = STORY, switches = GUARD_ON) {
    const RUN_G = runWith(story);
    resetRc3ConfigForTests();
    at = { projectId: 'p1', stage: SHEETS_STAGE };
    view = render(show());
    await waitFor(() => expect(stepShown()).toBe(true));
    const config = await nextConfig();
    act(() => upstream.set({ ...NO_RUN, runs: [RUN_G], run: RUN_G }));
    await waitFor(() => expect(cardOf('C_MINA_CHILD')).toBeTruthy());
    await answer(config, 200, switches);
    await answer(await nextRead('p1'), 200, { ...identityList('p1', { link: false }), records });
    openCard();
  }
  const box = () => inCard().queryByTestId('look-suggestion-C_MINA_CHILD');
  const struck = () =>
    [...(box()?.querySelectorAll('del') ?? [])].map((d) => d.textContent?.replace(t('rc3_sheets_look_suggestion_marked'), '').trim());
  const faceSuggestion = () => inCard().queryByTestId('identity-face-hidden-suggest-C_MINA_CHILD');

  for (const which of ['ko', 'en'] as const) {
    it(`G1 (${which}). the card suggests, and Draw sends the whole story text: exactly what the prompt box shows`, async () => {
      lang = which;
      if (which === 'en') localStorage.setItem('language_override', 'en');
      await openGuardPage();
      await waitFor(() => expect(box()).toBeTruthy());
      expect(struck()).toEqual([CALM]);
      expect(within(box()!).getByRole('heading').textContent).toBe(t('rc3_sheets_look_suggestion_title'));
      // O-12: the story says the face is hidden, so the identity panel suggests the box; nothing is ticked.
      expect(faceSuggestion()?.textContent).toContain(t('rc3_identity_face_hidden_suggest'));
      expect((inCard().getByTestId('identity-face-hidden-C_MINA_CHILD') as HTMLInputElement).checked).toBe(false);
      openEdit();
      fireEvent.click(drawButton());
      const submit = await nextSubmit();
      // Nothing accepted: the request carries the story text whole, and nothing was saved.
      expect(submit.body?.prompt).toContain(`${STORY}.`);
      expect(fs.updateProp).not.toHaveBeenCalled();
      await answer(submit, 200, { jobId: 'job-g1' });
    });
  }

  it('G2. Accept saves the description without the part, as the PD\'s own edit; the box and the request follow it', async () => {
    await openGuardPage();
    await waitFor(() => expect(box()).toBeTruthy());
    fireEvent.click(inCard().getByTestId('look-suggestion-accept-C_MINA_CHILD'));
    await waitFor(() => expect(fs.updateProp).toHaveBeenCalledWith('p1', 'docC', { description: `${HAIR}, ${RULE}` }));
    expect(fs.updateProp).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(box()).toBeNull());
    openEdit();
    // The original story text stays visible under Edit details.
    expect(inCard().getByText(STORY)).toBeTruthy();
    fireEvent.click(drawButton());
    const submit = await nextSubmit();
    expect(submit.body?.prompt).toContain(`${HAIR}, ${RULE}.`);
    expect(submit.body?.prompt).not.toContain(CALM);
    await answer(submit, 200, { jobId: 'job-g2' });
  });

  // S3-004b fix pass B1, on the real page: the PD types in the description box, then presses Leave them out (the box
  // saves on blur, as the button takes the focus). The first description write is held until the test releases it.
  function holdDescriptionWrite() {
    let release!: () => void;
    let fail!: (err: Error) => void;
    fs.updateProp.mockImplementationOnce(() => new Promise<void>((resolve, reject) => ((release = resolve), (fail = reject))));
    return { release: () => release(), fail: (err: Error) => fail(err) };
  }
  const descriptionWrites = () =>
    fs.updateProp.mock.calls.map((c) => (c[2] as { description?: string }).description).filter((d) => d !== undefined);
  // eslint-disable-next-line mithril/no-raw-hangul -- the PD's typed description, not UI copy
  const TYPED = '긴 흑발, 파란 리본';

  it('G4. B1: Accept waits for the typed description to land, and never writes the older suggestion over it', async () => {
    await openGuardPage();
    await waitFor(() => expect(box()).toBeTruthy());
    openEdit();
    const description = inCard().getByLabelText(t('rc3_sheets_description')) as HTMLTextAreaElement;
    const held = holdDescriptionWrite();
    fireEvent.change(description, { target: { value: TYPED } });
    fireEvent.blur(description);
    const accept = inCard().getByTestId('look-suggestion-accept-C_MINA_CHILD') as HTMLButtonElement;
    fireEvent.click(accept);
    await settle();
    // Accept is still waiting: its button shows it, and only the typed text has been sent.
    expect(accept.disabled).toBe(true);
    expect(descriptionWrites()).toEqual([TYPED]);
    held.release();
    await waitFor(() => expect(box()).toBeNull());
    expect(descriptionWrites()).toEqual([TYPED]);
    expect((inCard().getByLabelText(t('rc3_sheets_description')) as HTMLTextAreaElement).value).toBe(TYPED);
    // The draw request carries the PD's text, not the suggestion's.
    fireEvent.click(drawButton());
    const submit = await nextSubmit();
    expect(submit.body?.prompt).toContain(`${TYPED}.`);
    await answer(submit, 200, { jobId: 'job-g4' });
  });

  it('G5. B1: the typed description fails to save: Accept applies nothing, and the typed text stays to retry', async () => {
    await openGuardPage();
    await waitFor(() => expect(box()).toBeTruthy());
    openEdit();
    const description = inCard().getByLabelText(t('rc3_sheets_description')) as HTMLTextAreaElement;
    const held = holdDescriptionWrite();
    fireEvent.change(description, { target: { value: TYPED } });
    fireEvent.blur(description);
    fireEvent.click(inCard().getByTestId('look-suggestion-accept-C_MINA_CHILD'));
    await settle();
    held.fail(new Error('offline'));
    // The save's error is on the card; the suggestion is withdrawn until the PD's text is saved; nothing else written.
    await waitFor(() => expect(inCard().getByText(new RegExp(t('rc3_sheet_err_save_description').slice(0, 12)))).toBeTruthy());
    await waitFor(() => expect(box()).toBeNull());
    expect(descriptionWrites()).toEqual([TYPED]);
    expect((inCard().getByLabelText(t('rc3_sheets_description')) as HTMLTextAreaElement).value).toBe(TYPED);
    // The retry: leaving the box again saves the typed text (the saved description is still the story's); it lands,
    // and it is the PD's own description now, so nothing is suggested for it.
    fireEvent.blur(inCard().getByLabelText(t('rc3_sheets_description')));
    await waitFor(() => expect(descriptionWrites()).toEqual([TYPED, TYPED]));
    await settle();
    expect((inCard().getByLabelText(t('rc3_sheets_description')) as HTMLTextAreaElement).value).toBe(TYPED);
    expect(box()).toBeNull();
    openEdit();
    openEdit();
    expect(inCard().queryByLabelText(/Drawing instructions|그림 지시문/)).toBeNull();
  });

  it('G7. B1: the save already failed before Leave them out is pressed: nothing to press, the typed text survives', async () => {
    await openGuardPage();
    await waitFor(() => expect(box()).toBeTruthy());
    openEdit();
    const description = inCard().getByLabelText(t('rc3_sheets_description')) as HTMLTextAreaElement;
    fs.updateProp.mockImplementationOnce(() => Promise.reject(new Error('offline')));
    fireEvent.change(description, { target: { value: TYPED } });
    fireEvent.blur(description);
    await waitFor(() => expect(inCard().getByText(new RegExp(t('rc3_sheet_err_save_description').slice(0, 12)))).toBeTruthy());
    // The suggestion is withdrawn while the PD's edit is unsaved: no Accept can replace their text.
    await waitFor(() => expect(box()).toBeNull());
    expect(descriptionWrites()).toEqual([TYPED]);
    expect((inCard().getByLabelText(t('rc3_sheets_description')) as HTMLTextAreaElement).value).toBe(TYPED);
  });

  it('G10. B1: the failed edit undone by hand (the box left holding the saved text): the suggestion comes back', async () => {
    await openGuardPage();
    await waitFor(() => expect(box()).toBeTruthy());
    openEdit();
    const description = () => inCard().getByLabelText(t('rc3_sheets_description')) as HTMLTextAreaElement;
    fs.updateProp.mockImplementationOnce(() => Promise.reject(new Error('offline')));
    fireEvent.change(description(), { target: { value: TYPED } });
    fireEvent.blur(description());
    await waitFor(() => expect(box()).toBeNull());
    // The PD types the story text back and leaves the box: nothing to save, nothing unsaved; the suggestion returns.
    fireEvent.change(description(), { target: { value: STORY } });
    fireEvent.blur(description());
    await waitFor(() => expect(box()).toBeTruthy());
    expect(descriptionWrites()).toEqual([TYPED]);
    expect(struck()).toEqual([CALM]);
  });

  it('G8. B1: while Leave them out waits and writes, the description box is locked, so no typing can be lost', async () => {
    await openGuardPage();
    await waitFor(() => expect(box()).toBeTruthy());
    openEdit();
    const description = () => inCard().getByLabelText(t('rc3_sheets_description')) as HTMLTextAreaElement;
    const held = holdDescriptionWrite();
    fireEvent.change(description(), { target: { value: STORY } });
    fireEvent.blur(description());
    // The box held the story text unchanged, so the blur saved nothing: hold the Accept's own write instead.
    expect(descriptionWrites()).toEqual([]);
    fireEvent.click(inCard().getByTestId('look-suggestion-accept-C_MINA_CHILD'));
    await waitFor(() => expect(descriptionWrites()).toEqual([`${HAIR}, ${RULE}`]));
    expect(description().disabled).toBe(true);
    held.release();
    await waitFor(() => expect(description().disabled).toBe(false));
    expect(description().value).toBe(`${HAIR}, ${RULE}`);
  });

  it('G9. B1: Draw pressed while Leave them out runs sends the accepted text, as the card ends', async () => {
    await openGuardPage();
    await waitFor(() => expect(box()).toBeTruthy());
    const held = holdDescriptionWrite();
    fireEvent.click(inCard().getByTestId('look-suggestion-accept-C_MINA_CHILD'));
    await waitFor(() => expect(descriptionWrites()).toEqual([`${HAIR}, ${RULE}`]));
    fireEvent.click(drawButton());
    await settle();
    expect(nonePending((c) => c.url === SUBMIT)).toBe(true);
    held.release();
    const submit = await nextSubmit();
    expect(submit.body?.prompt).toContain(`${HAIR}, ${RULE}.`);
    expect(submit.body?.prompt).not.toContain(CALM);
    await answer(submit, 200, { jobId: 'job-g9' });
  });

  it('G6. hidden face: an oval face shape, a line break and the rule, with the box saved: nothing is suggested (and without it, neither)', async () => {
    // eslint-disable-next-line mithril/no-raw-hangul -- story text the guard reads, not UI copy
    const story = '계란형\n얼굴이 보이지 않음';
    await openGuardPage({ C_MINA_CHILD: HIDDEN }, story);
    // The box is saved (the panel shows it ticked and suggests nothing more), and the look suggestion is absent.
    await waitFor(() => expect((inCard().getByTestId('identity-face-hidden-C_MINA_CHILD') as HTMLInputElement).checked).toBe(true));
    expect(faceSuggestion()).toBeNull();
    expect(box()).toBeNull();
    openEdit();
    fireEvent.click(drawButton());
    expect((await nextSubmit()).body?.prompt).toContain(`${story}.`);
    cleanup();
    calls = [];
    // Control: the box not saved: the panel suggests it, and the guard still suggests nothing.
    await openGuardPage({}, story);
    await waitFor(() => expect(faceSuggestion()).toBeTruthy());
    expect(box()).toBeNull();
  });

  // S3-001 gap (S3 status audit, 2026-11-24): the page shows the guard only on its own switch key. The server sends
  // `step3SheetPromptGuard` as the foundation switch AND the guard switch; a page that read `step3Foundation` instead
  // would show the guard's suggestions with the foundation switch alone. The story has no look, so the foundation
  // switch's own mark ("No look stated", S3-004 a) shows that the foundation switch was read.
  it('G11. the foundation switch alone shows no guard suggestion and no face-hidden suggestion; the guard key does', async () => {
    const story = `${CALM}, ${RULE}`;
    const keyOff = { ...serverConfig(true), step3Foundation: true, step3SheetPromptGuard: false };
    const keyMissing = Object.fromEntries(Object.entries(keyOff).filter(([key]) => key !== 'step3SheetPromptGuard'));
    const sent: string[] = [];
    for (const [which, switches] of [['key off', keyOff], ['key missing', keyMissing], ['guard on', GUARD_ON]] as const) {
      await openGuardPage({}, story, switches);
      await waitFor(() => expect(inCard().queryByTestId('row-no-look-C_MINA_CHILD'), which).toBeTruthy());
      if (which === 'guard on') {
        // Control: the guard's own key, the same story: the card suggests and the panel suggests the box.
        await waitFor(() => expect(struck(), which).toEqual([CALM]));
        expect(faceSuggestion(), which).toBeTruthy();
      } else {
        await settle();
        expect(box(), which).toBeNull();
        expect(faceSuggestion(), which).toBeNull();
        expect(inCard().queryByTestId('look-suggestion-accept-C_MINA_CHILD'), which).toBeNull();
      }
      openEdit();
      fireEvent.click(drawButton());
      const submit = await nextSubmit();
      expect(submit.body?.prompt, which).toContain(`${story}.`);
      sent.push(submit.body?.prompt as string);
      await answer(submit, 200, { jobId: `job-g11-${sent.length}` });
      expect(fs.updateProp, which).not.toHaveBeenCalled();
      cleanup();
      calls = [];
    }
    // The request is the same whichever switches are on: the guard only suggests.
    expect(new Set(sent).size).toBe(1);
  });

  it('G3. the face-hidden suggestion only ticks the form; saved, the hidden-face rule is suggested too; Keep keeps it all', async () => {
    await openGuardPage();
    await waitFor(() => expect(faceSuggestion()).toBeTruthy());
    fireEvent.click(inCard().getByTestId('identity-face-hidden-suggest-tick-C_MINA_CHILD'));
    expect((inCard().getByTestId('identity-face-hidden-C_MINA_CHILD') as HTMLInputElement).checked).toBe(true);
    await settle();
    // Not saved yet: no request, and the guard still does not suggest the rule.
    expect(nonePending((c) => c.url === '/api/rc3-identity/record')).toBe(true);
    expect(struck()).toEqual([CALM]);
    fireEvent.click(inCard().getByText(t('rc3_identity_save')));
    const save = await nextCall((c) => c.method === 'PUT' && c.url === '/api/rc3-identity/record', 'record save');
    expect(save.body).toMatchObject({ projectId: 'p1', entityId: 'C_MINA_CHILD', inheritsFrom: null, constraints: [{ kind: 'face_hidden' }] });
    await answer(save, 200, { record: HIDDEN });
    await answer(await nextRead('p1'), 200, { ...identityList('p1', { link: false }), records: { C_MINA_CHILD: HIDDEN } });
    // Confirmed: the rule is suggested as well, and the panel no longer suggests the box.
    await waitFor(() => expect(struck()).toEqual([CALM, RULE]));
    expect(faceSuggestion()).toBeNull();
    expect(inCard().getByTestId('look-suggestion-parts-C_MINA_CHILD').textContent).toContain(t('rc3_sheets_look_reason_hidden_face'));
    // Keep: the text is untouched, the choice is stored with it, and Draw sends the story text whole.
    fireEvent.click(inCard().getByTestId('look-suggestion-keep-C_MINA_CHILD'));
    await waitFor(() => expect(fs.updateProp).toHaveBeenCalledWith('p1', 'docC', { rc3LookSuggestionKept: STORY }));
    await waitFor(() => expect(box()).toBeNull());
    openEdit();
    fireEvent.click(drawButton());
    const submit = await nextSubmit();
    expect(submit.body?.prompt).toContain(`${STORY}.`);
    await answer(submit, 200, { jobId: 'job-g3' });
  });
});
