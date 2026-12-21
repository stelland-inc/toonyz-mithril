// @vitest-environment jsdom
/**
 * Step 3 raw-ID follow-up, R-P2 (plan STEP3_RAW_ID_FOLLOWUP_PLAN_2026-11-26, section 6; owner decisions Q1 to Q8): with
 * Step 3's readable names, the page sends exactly the requests and makes exactly the Firestore service calls the base
 * code (2a50d410) makes, none of them carries a name or word the follow-up shows, and nothing can leave the test
 * process while it does.
 *
 * The guard, the order probes and the phases are M1-8's (`Rc3SheetsStep.requests.guard.ts`, `.probeFirst.ts`,
 * `.probeLast.ts`; see `Rc3SheetsStep.requests.test.ts`), unchanged. The fixture shows every new name: the PRETEEN,
 * TEEN and ELDER words, the Korean CHILD/YOUNG pair numbered "모습 n", an unknown ending numbered, an old sheet offered
 * by name, and (Voice Bible on) an unlisted voice. The real run, in Korean, presses Draw on a linked version (its
 * request carries the same-person sentence), links the old sheet, saves an identity link chosen by its shown name, and
 * picks a voice on a card.
 *
 * With STEP3_NAMES_P2_AUDIT_OUT set, the run writes its full request log (method, address, body) and service-call log
 * (name, arguments) to that file: run once here and once on the base commit, the two are compared byte for byte (the
 * base-code control). With STEP3_NAMES_P2_BASE_CONTROL=1 (only for that run on the base commit), the assertions that
 * need the follow-up's names are skipped; everything else is asserted.
 */
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';

const env = vi.hoisted(() => {
  const order: string[] = [];
  (globalThis as Record<string, unknown>).__m18p2Order = order;
  // Review L4: the load-order proof needs a fresh test process. Before the guard, no project module other than this
  // file has been evaluated, and no network-capable package of the page's graph (gRPC, Firebase, protobufjs, axios) is
  // in Node's module cache, so none can hold an original transport. Two things are loaded by the test environment
  // before any test file and are not usable signals: Node's http2 module, and the npm `undici` package (jsdom's own
  // network layer, never imported by the page's graph). The self-check shows that undici, loaded before the guard, is
  // still stopped by the socket-level backstop.
  const nodeModule = (process as unknown as { getBuiltinModule: (id: string) => { _cache?: Record<string, unknown> } })
    .getBuiltinModule('module');
  const worker = (globalThis as { __vitest_worker__?: { evaluatedModules?: { idToModuleMap: Map<string, unknown> } } }).__vitest_worker__;
  const fresh = {
    cachePresent: Boolean(nodeModule?._cache),
    networkPackagesBefore: Object.keys(nodeModule?._cache ?? {}).filter((file) =>
      /node_modules\/(?:@grpc|@firebase|firebase|protobufjs|@protobufjs|axios)\//.test(file)
    ),
    environmentUndiciBefore: Object.keys(nodeModule?._cache ?? {}).some((file) => /node_modules\/undici\//.test(file)),
    projectModulesBefore: [...(worker?.evaluatedModules?.idToModuleMap.keys() ?? [])].filter(
      (id) => id.includes('/src/') && !id.includes('Rc3SheetsStep.names.requests.test')
    ),
    evaluatedMapPresent: Boolean(worker?.evaluatedModules),
  };
  return { order, fresh };
});

const guard = await vi.hoisted(async () => {
  const { installGuard } = await import('./Rc3SheetsStep.requests.guard');
  const installed = installGuard();
  (globalThis as { __m18p2Order?: string[] }).__m18p2Order?.push(...installed.order);
  // Review M1: everything from here until the page's graph has loaded is the `load` phase, asserted empty below.
  installed.startPhase('load');
  return installed;
});

const audit = await vi.hoisted(async () => {
  const out = process.env.STEP3_NAMES_P2_AUDIT_OUT;
  const natives: Array<{ specifier: string; url: string; parent: string | undefined }> = [];
  const loadList = (process as unknown as { moduleLoadList: string[] }).moduleLoadList;
  const builtinsBefore = [...loadList];
  if (out) {
    const mod = (await import('node:module')) as unknown as {
      registerHooks?: (hooks: { resolve: (s: string, c: { parentURL?: string }, next: (s: string, c: unknown) => { url: string }) => { url: string } }) => unknown;
    };
    mod.registerHooks?.({
      resolve(specifier, context, next) {
        const result = next(specifier, context);
        natives.push({ specifier, url: result.url, parent: context.parentURL });
        return result;
      },
    });
  }
  return { out, natives, builtinsBefore, loadList, evaluatedAfterGraph: [] as string[], builtinsDuringGraph: [] as string[] };
});

// ---------------------------------------------------------------------------------------------------------------------
// Recording doubles: the Firestore services the page and the real sheets hook use. Every call is logged.

const svc = vi.hoisted(() => {
  const log: Array<{ name: string; args: unknown }> = [];
  const rec = (name: string, args: unknown[]) => log.push({ name, args: JSON.parse(JSON.stringify(args ?? [])) });
  const jobs = new Map<string, (jobs: unknown[]) => void>();
  const variant = (id: string, ageCategory: string, description: string) => ({ id, ageCategory, description });
  const glossary = [
    {
      name: '\uB098\uB9B0', // 나린
      type: 'CHARACTER',
      role: 'main',
      variants: [
        variant('C_NARIN_PRETEEN', 'pre_teen', 'A girl of ten with a red ribbon.'),
        variant('C_NARIN_PRESENT', 'young_adult', 'A young woman with long black hair.'),
        // An earlier script's ID: no card uses it, but a sheet drawn for it is offered on a card with no sheet.
        variant('C_NARIN_CHILD', 'young_child', 'A small child.'),
      ],
    },
    {
      name: '\uB808\uC628', // 레온: CHILD and YOUNG read alike in Korean
      type: 'CHARACTER',
      role: 'supporting',
      variants: [variant('C_LEON_CHILD', 'young_child', 'A small boy.'), variant('C_LEON_YOUNG', 'young_adult', 'A tall young man.')],
    },
    {
      name: '\uC218\uC544', // 수아: TEEN and ELDER
      type: 'CHARACTER',
      role: 'supporting',
      variants: [variant('C_SUA_TEEN', 'teenager', 'A girl in a school uniform.'), variant('C_SUA_ELDER', 'elderly', 'An old woman.')],
    },
    {
      name: '\uD55C\uC5EC\uB984', // 한여름: an ending with no word
      type: 'CHARACTER',
      role: 'extra',
      variants: [variant('C_HAN_BEFORE_ACCIDENT', 'teenager', 'A boy with a bandage.'), variant('C_HAN_PRESENT', 'young_adult', 'A man.')],
    },
    { name: 'Cafe', type: 'LOCATION', variants: [{ id: 'L_CAFE', description: 'Small corner cafe.' }] },
  ];
  const prop = (id: string, name: string, image: string) => ({
    id, name, category: 'character', description: '', designSheetImageRef: image, referenceImageRefs: [], ...(image ? { sheetDrawnAt: 1000 } : {}),
  });
  const props = [
    prop('docNP', 'C_NARIN_PRESENT', 'https://cdn.test/p1/narin.png'),
    prop('docNT', 'C_NARIN_PRETEEN', ''),
    prop('docLC', 'C_LEON_CHILD', 'https://cdn.test/p1/leon-child.png'),
    prop('docLY', 'C_LEON_YOUNG', 'https://cdn.test/p1/leon-young.png'),
    prop('docST', 'C_SUA_TEEN', ''),
    prop('docSE', 'C_SUA_ELDER', ''),
    // The old sheet (C_HAN_* have no sheet entry, so their cards offer it).
    prop('docOld', 'C_NARIN_CHILD', 'https://cdn.test/p1/narin-child-old.png'),
  ];
  const voiceProfiles = [
    {
      docId: 'vp-sua', characterKey: 'name:C_SUA_TEEN', displayName: 'C_SUA_TEEN', variantIds: ['C_SUA_TEEN'], status: 'draft', version: 1,
      voice: { providerVoiceId: 'v-unlisted-sua', origin: 'premade' }, traits: { genderPresentation: 'female' },
    },
  ];
  return { log, rec, jobs, glossary, props, voiceProfiles };
});

vi.mock('../../MithrilContext', () => ({
  useMithril: () => ({
    projectType: 'text-to-video-rc3',
    setCurrentStage: () => {},
    rc3Selection: { partIndex: null, runId: null, directionId: null, storyboardId: null },
    setRc3Selection: () => {},
    storySourceDigests: null,
    storySourceState: null,
    customApiKey: '',
    pipelineSettings: { genreHint: 'romance_fantasy' },
  }),
}));
vi.mock('../../auth/MithrilAuthContext', () => ({
  useMithrilAuth: () => ({ user: { id: 'u1', displayName: 'PD', email: 'pd@example.test', role: 'admin' } }),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ replace: () => {}, push: () => {} }) }));
vi.mock('../../services/firestore', () => ({
  getProject: async (...args: unknown[]) => {
    svc.rec('getProject', args);
    return { id: args[0], name: 'Project p1', projectType: 'text-to-video-rc3', currentStage: 41, ownerId: 'u1' };
  },
  recordPromptProvenance: async (...args: unknown[]) => svc.rec('recordPromptProvenance', args),
}));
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
      return () => listeners.delete(listener);
    },
  };
});
vi.mock('../hooks/useRc3Upstream', async () => {
  const { useSyncExternalStore } = await import('react');
  return { useRc3Upstream: () => useSyncExternalStore(upstream.subscribe, upstream.get) };
});
vi.mock('../../services/firestore/propDesigner', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  getProps: async (...args: unknown[]) => {
    svc.rec('getProps', args);
    return JSON.parse(JSON.stringify(svc.props));
  },
  updateProp: async (...args: unknown[]) => svc.rec('updateProp', args),
  subscribeRc3Voices: (projectId: string, onPicks: (picks: Record<string, string>) => void) => {
    svc.rec('subscribeRc3Voices', [projectId]);
    onPicks({});
    return () => {};
  },
}));
vi.mock('../../services/firestore/bgSheet', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  getBackgrounds: async (...args: unknown[]) => {
    svc.rec('getBackgrounds', args);
    return [];
  },
}));
vi.mock('../../services/firestore/idConverter', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  getIdConverter: async (...args: unknown[]) => {
    svc.rec('getIdConverter', args);
    return { glossary: JSON.parse(JSON.stringify(svc.glossary)) };
  },
}));
vi.mock('../../services/firestore/rc3Sheets', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  markPropSheetDrawPending: async (...args: unknown[]) => svc.rec('markPropSheetDrawPending', args),
  writeDescriptionEn: async (...args: unknown[]) => svc.rec('writeDescriptionEn', args),
  applyPropSheetDraw: async (...args: unknown[]) => {
    svc.rec('applyPropSheetDraw', args);
    return null;
  },
}));
vi.mock('../../services/firestore/jobQueue', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  subscribeToProjectPropDesignJobs: (projectId: string, onJobs: (jobs: unknown[]) => void) => {
    svc.rec('subscribeToProjectPropDesignJobs', [projectId]);
    svc.jobs.set(projectId, onJobs);
    return () => svc.jobs.delete(projectId);
  },
  // #1161: Step 3 also watches the project's place drawings (nothing is drawn in these runs).
  subscribeToProjectBgJobs: (projectId: string) => {
    svc.rec('subscribeToProjectBgJobs', [projectId]);
    return () => {};
  },
}));
vi.mock('../../services/firestore/rc3Runs', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  subscribeToRc3Clips: (...args: unknown[]) => {
    svc.rec('subscribeToRc3Clips', args.slice(0, -1));
    return () => {};
  },
  subscribeToRc3VideoPlans: (...args: unknown[]) => {
    svc.rec('subscribeToRc3VideoPlans', args.slice(0, -1));
    return () => {};
  },
}));
vi.mock('../../hooks/useTranslateOnSave', () => ({
  useTranslateOnSave: () => ({
    save: async (value: string) => {
      svc.rec('translateOnSave', [value]);
      return { finalValue: value, sourceKo: null };
    },
  }),
}));
vi.mock('../hooks/useRc3StyleProfile', () => ({ useRc3StyleProfile: () => ({ profile: null, save: async () => {} }) }));
vi.mock('../hooks/useRc3VoiceProfiles', () => ({ useRc3VoiceProfiles: () => svc.voiceProfiles }));
// Recording doubles for the Voice Bible's Firestore reads (the page passes its profiles, so none is expected).
vi.mock('../../services/firestore/rc3VoiceBible', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  subscribeToRc3VoiceBible: (...args: unknown[]) => {
    svc.rec('subscribeToRc3VoiceBible', args.slice(0, -1));
    return () => {};
  },
  subscribeToRc3Lexicon: (...args: unknown[]) => {
    svc.rec('subscribeToRc3Lexicon', args.slice(0, -1));
    return () => {};
  },
}));
vi.mock('../components/VoiceCastPanel', async () => {
  const { createElement } = await import('react');
  return { VoiceCastPanel: () => createElement('div', { 'data-testid': 'voice-cast' }) };
});
vi.mock('../components/RoomReviewPanel', async () => {
  const { createElement } = await import('react');
  return { RoomReviewPanel: (p: { backgroundId: string }) => createElement('div', { 'data-testid': `room-review-${p.backgroundId}` }) };
});

// Fail-closed Firebase SDK backstops. Allowed: the set-up calls made while src/lib/firebase.ts and src/lib/firestore.ts
// load (getApps, initializeApp or getApp, getFirestore), which open no connection, and `arrayUnion` (a value the old-sheet
// link writes; it builds a sentinel and opens nothing); the runs below prove it (no Node
// connection or lookup is attempted). Every other function, if called, records a hit and fails.
vi.mock('firebase/app', async (importOriginal) =>
  guard.wrapModule('firebase/app', await importOriginal<Record<string, unknown>>(), ['getApps', 'getApp', 'initializeApp'])
);
vi.mock('firebase/firestore', async (importOriginal) =>
  guard.wrapModule('firebase/firestore', await importOriginal<Record<string, unknown>>(), ['getFirestore', 'arrayUnion'])
);

// ---------------------------------------------------------------------------------------------------------------------
// The page's module graph, loaded only after the guard.

type Probe = typeof import('./Rc3SheetsStep.requests.probeFirst');
type Seen = Probe['seen'];
let first: Seen;
let last: Seen;
let rtl: typeof import('@testing-library/react');
let React: typeof import('react');
let App: (props: { projectId: string }) => ReturnType<typeof React.createElement>;
let resetConfig: () => void;
let loadPhase: { hits: unknown[]; unexpected: unknown[]; requests: unknown[] };
let runLog: unknown = null;
let translate: typeof import('@/lib/i18n')['translate'];
let TTS_VOICES: typeof import('@/utils/voiceAssignment')['TTS_VOICES'];

const SERVER_CONFIG = {
  qualityProfile: 'rc3.v4', reviewOverride: false, workflowContract: false, exportContract: false, providerReadiness: false,
  fidelityContract: false, shotSpec: false, identityAssets: true, placeSets: false, durationPlanner: false,
  voiceIdentity: false, voiceStages: false, seriesAssets: false, voiceDelivery: false,
  stateReview: { enabled: false, accept: false, notAcceptable: [] }, sequentialKeyframes: false, neighbourRedraw: false,
  step3Foundation: false, step3SheetPromptGuard: false, step3SheetPin: false,
};
const IDENTITY_LIST = {
  rows: [
    {
      entityId: 'C_NARIN_PRESENT', name: 'C_NARIN_PRESENT', sheetImageRef: 'https://cdn.test/p1/narin.png', usable: true, record: null,
      crops: { key: 'k1', status: 'auto', crops: { face: 'https://cdn.test/p1/crops/narin-face.webp' } },
    },
    { entityId: 'C_LEON_CHILD', name: 'C_LEON_CHILD', sheetImageRef: 'https://cdn.test/p1/leon-child.png', usable: false, record: null, crops: null },
    { entityId: 'C_LEON_YOUNG', name: 'C_LEON_YOUNG', sheetImageRef: 'https://cdn.test/p1/leon-young.png', usable: false, record: null, crops: null },
  ],
  // The pre-teen card is linked to its present self: its Draw adds the same-person sentence.
  records: { C_NARIN_PRETEEN: { inheritsFrom: 'C_NARIN_PRESENT', ageNote: 'age 10', constraints: [], version: 1 } },
  findings: [],
};
const CHARACTERS = ['C_NARIN_PRETEEN', 'C_NARIN_PRESENT', 'C_LEON_CHILD', 'C_LEON_YOUNG', 'C_SUA_TEEN', 'C_SUA_ELDER', 'C_HAN_BEFORE_ACCIDENT', 'C_HAN_PRESENT'];
const RUN = {
  id: 'run00001',
  status: 'ready',
  brief: { style: 'webtoon style' },
  storyPack: {
    entities: svc.glossary
      .filter((e) => e.type === 'CHARACTER')
      .flatMap((e) => e.variants.filter((v) => CHARACTERS.includes(v.id)).map((v) => ({ entity_id: v.id, display_name: e.name, facts: v.description }))),
    locations: [{ location_id: 'L_CAFE', display_name: 'Cafe', facts: 'Small corner cafe.' }],
  },
  script: { scenes: [{ location_ref: 'L_CAFE', beats: [{ actor_refs: CHARACTERS }] }] },
};
const NO_RUN = { runs: [], run: null, runTags: {}, directions: [], direction: null, storyboards: [], storyboard: null, frames: [] };

/** The scripted replies, the same for every run. Anything else is unexpected (recorded, and the request fails). */
function scriptedReply(call: { method: string; url: string; body?: unknown }) {
  if (call.method === 'GET' && call.url === '/api/rc3-config') return { status: 200, body: SERVER_CONFIG };
  if (call.method === 'GET' && call.url === '/api/rc3-identity?projectId=p1') return { status: 200, body: IDENTITY_LIST };
  if (call.method === 'POST' && call.url === '/api/prop-design/orchestrator/submit') return { status: 200, body: { jobId: 'job-1' } };
  if (call.method === 'PUT' && call.url === '/api/rc3-identity/record') {
    return {
      status: 200,
      body: { record: { entityId: 'C_LEON_YOUNG', inheritsFrom: 'C_LEON_CHILD', ageNote: '', constraints: [], version: 1 } },
    };
  }
  if (call.method === 'POST' && call.url === '/api/rc3-voice-bible/orchestrator') return { status: 200, body: {} };
  return null;
}

beforeAll(async () => {
  process.env.NEXT_PUBLIC_RC3_ENABLED = 'true';
  process.env.NEXT_PUBLIC_RC3_VOICE_BIBLE_ENABLED = 'true';
  ({ seen: first } = await import('./Rc3SheetsStep.requests.probeFirst'));
  env.order.push('graph:start');
  rtl = await import('@testing-library/react');
  React = await import('react');
  const { LanguageProvider } = await import('@/contexts/LanguageContext');
  const { ProjectProvider } = await import('@/contexts/ProjectContext');
  const { default: MithrilProjectLoader } = await import('../../MithrilProjectLoader');
  const { default: Rc3SheetsStep } = await import('./Rc3SheetsStep');
  ({ resetRc3ConfigForTests: resetConfig } = await import('@/lib/rc3/useRc3Config'));
  ({ translate } = await import('@/lib/i18n'));
  ({ TTS_VOICES } = await import('@/utils/voiceAssignment'));
  const { installFakeIntersectionObserver } = await import('../components/fakeIntersectionObserver');
  installFakeIntersectionObserver();
  env.order.push('graph:end');
  ({ seen: last } = await import('./Rc3SheetsStep.requests.probeLast'));
  loadPhase = { hits: guard.hits('load'), unexpected: [...guard.unexpected], requests: [...guard.fetchLog] };
  const h = React.createElement;
  App = ({ projectId }) =>
    h(LanguageProvider, { children: h(ProjectProvider, { children: h(MithrilProjectLoader, { projectId, children: h(Rc3SheetsStep) }) }) });
  if (audit.out) {
    const worker = (globalThis as { __vitest_worker__?: { evaluatedModules?: { idToModuleMap: Map<string, { file?: string }> } } })
      .__vitest_worker__;
    audit.evaluatedAfterGraph = [...(worker?.evaluatedModules?.idToModuleMap.entries() ?? [])].map(([id, m]) => m.file ?? id);
    audit.builtinsDuringGraph = audit.loadList.filter((m) => !audit.builtinsBefore.includes(m));
  }
});

afterAll(async () => {
  rtl?.cleanup();
  delete process.env.NEXT_PUBLIC_RC3_ENABLED;
  delete process.env.NEXT_PUBLIC_RC3_VOICE_BIBLE_ENABLED;
  guard.restore();
  if (audit.out) {
    const { writeFileSync } = await import('node:fs');
    writeFileSync(
      audit.out,
      JSON.stringify(
        {
          node: process.version,
          order: env.order,
          fresh: env.fresh,
          loadPhase,
          patched: guard.patched,
          promisesShared: guard.promisesShared,
          setupCalls: guard.setupCalls,
          history: guard.history(),
          runLog,
          evaluated: audit.evaluatedAfterGraph,
          natives: audit.natives,
          builtinsDuringGraph: audit.builtinsDuringGraph,
          envRead: Object.keys(process.env).filter((k) => /^(NEXT_PUBLIC_|MITHRIL_|INTERNAL_|FIREBASE|GOOGLE|SENTRY)/.test(k)).sort(),
        },
        null,
        1
      )
    );
  }
});

// ---------------------------------------------------------------------------------------------------------------------

/** Which functions the guard patched, by the probe's keys (`node:net.connect` and so on). */
function patchedKeys(): string[] {
  return guard.patched
    .filter((p) => p.module !== 'globalThis' && p.module !== 'navigator')
    .map((p) => {
      if (p.module === 'node:net Socket.prototype') return 'node:net.Socket.prototype.connect';
      if (p.module.endsWith('Resolver.prototype')) return `${p.module.replace(' Resolver.prototype', '')}.Resolver.prototype.${p.fn}`;
      return `${p.module}.${p.fn}`;
    });
}

describe('R-P2: the guard is in place before the page loads', () => {
  it('installed and synchronized the backstops before the first probe, and loaded the page graph between the probes', () => {
    expect(env.order).toEqual([
      'syncBuiltinESMExports', 'globals', 'probe:first', 'graph:start', 'graph:end', 'probe:last',
    ]);
  });

  it('ran in a fresh process: nothing of the page, gRPC or Firebase was loaded before the guard (review L4)', () => {
    expect(env.fresh.evaluatedMapPresent).toBe(true);
    expect(env.fresh.cachePresent).toBe(true);
    expect(env.fresh.networkPackagesBefore).toEqual([]);
    expect(env.fresh.projectModulesBefore).toEqual([]);
  });

  it('while the page graph loaded (the load phase): no backstop hit, no request at all (review M1)', () => {
    expect(loadPhase.hits).toEqual([]);
    expect(loadPhase.unexpected).toEqual([]);
    expect(loadPhase.requests).toEqual([]);
  });

  for (const which of ['first', 'last'] as const) {
    it(`${which} probe: every patched function is the backstop through named imports, bare names and createRequire`, async () => {
      const seen = which === 'first' ? first : last;
      const keys = patchedKeys();
      // Every connection function (9 module-level, Socket.prototype.connect), and every name-lookup function the
      // installed Node has, on dns, dns/promises and both Resolver prototypes.
      const { DNS_QUERIES, NODE_CONNECTIONS } = await import('./Rc3SheetsStep.requests.guard');
      const dns = (await import('node:dns')) as unknown as Record<string, unknown> & { Resolver: { prototype: Record<string, unknown> } };
      const onNode = DNS_QUERIES.filter((fn) => typeof dns[fn] === 'function').length;
      const onResolver = DNS_QUERIES.filter((fn) => typeof dns.Resolver.prototype[fn] === 'function').length;
      expect(keys.length).toBe(Object.values(NODE_CONNECTIONS).flat().length + 1 + 2 * onNode + 2 * onResolver);
      for (const key of keys) {
        expect(guard.isBackstop(seen.named[key]), `named ${key}`).toBe(true);
        const bare = key.replace(/^node:/, '');
        expect(guard.isBackstop(seen.bare[bare]), `bare ${bare}`).toBe(true);
      }
      const requiredKeys = Object.keys(seen.required).filter((k) => typeof seen.required[k] === 'function');
      expect(requiredKeys.length).toBeGreaterThanOrEqual(2 * (9 + 2 * 17));
      for (const key of requiredKeys) expect(guard.isBackstop(seen.required[key]), key).toBe(true);
      for (const name of ['XMLHttpRequest', 'WebSocket', 'EventSource', 'sendBeacon']) {
        expect(guard.isBackstop(seen.globals[name]), name).toBe(true);
      }
      expect(seen.globals.fetch).not.toBe(guard.originalFetch);
      expect(seen.globals.fetch).toBe(globalThis.fetch);
      expect(Object.values(seen.sameModule).every(Boolean), JSON.stringify(seen.sameModule)).toBe(true);
    });
  }
});

describe('R-P2: the backstops reject every attempt (self-check phase)', () => {
  it('every route of every backstop fails and is counted; nothing reaches the original', async () => {
    guard.startPhase('self-check');
    const host = guard.BLOCKED_HOST;
    const expected: string[] = [];
    // Review L1: each attempt is checked on its own: it fails, and it adds exactly `hits` to the counter (one for a
    // backstop called directly; at least one for the original fetch, which reaches the connection backstops).
    const expectBlocked = async (label: string, call: () => unknown, hits: number | 'some' = 1) => {
      const before = guard.hits('self-check').length;
      let failed = false;
      try {
        await call();
      } catch {
        failed = true;
      }
      expect(failed, label).toBe(true);
      const added = guard.hits('self-check').length - before;
      if (hits === 'some') expect(added, label).toBeGreaterThanOrEqual(1);
      else expect(added, label).toBe(hits);
      expected.push(label);
    };
    for (const [route, seen] of [['named', first.named], ['bare', first.bare], ['required', first.required]] as const) {
      for (const [key, fn] of Object.entries(seen)) {
        if (typeof fn !== 'function') continue;
        await expectBlocked(`${route} ${key}`, () => (fn as (...a: unknown[]) => unknown).call({}, host, () => {}));
      }
    }
    // On Resolver instances, callback and promise forms.
    const dns = await import('node:dns');
    const dnsp = await import('node:dns/promises');
    const resolver = new dns.Resolver();
    const presolver = new dnsp.Resolver();
    for (const fn of ['resolve4', 'resolve6', 'resolve', 'reverse', 'resolveTxt']) {
      await expectBlocked(`Resolver#${fn}`, () => (resolver as unknown as Record<string, (...a: unknown[]) => unknown>)[fn](host, () => {}));
      await expectBlocked(`promises.Resolver#${fn}`, () => (presolver as unknown as Record<string, (...a: unknown[]) => Promise<unknown>>)[fn](host));
    }
    // Browser transports.
    const g = globalThis as unknown as Record<string, new (url: string) => unknown>;
    for (const name of ['XMLHttpRequest', 'WebSocket', 'EventSource']) await expectBlocked(name, () => new g[name](`http://${host}/`));
    await expectBlocked('sendBeacon', () => (navigator as unknown as { sendBeacon: (url: string) => boolean }).sendBeacon(`http://${host}/`));
    // The original fetch (Node's, built on undici) reaches the connection backstops and fails.
    const beforeUndici = guard.hits('self-check').length;
    await expectBlocked('original fetch via undici', () => guard.originalFetch(`http://${host}/`), 'some');
    const undiciHits = guard.hits('self-check').slice(beforeUndici);
    expect(undiciHits.every((h) => h.transport === 'node:net' || h.transport === 'node:tls'), JSON.stringify(undiciHits)).toBe(true);
    // The npm undici package, loaded by the jsdom environment before the guard (so it may hold original references to
    // Node's connection functions), is still stopped: every connection goes through net.Socket.prototype.connect.
    if (env.fresh.environmentUndiciBefore) {
      const { createRequire } = await import('node:module');
      const undici = createRequire(import.meta.url)('undici') as { request: (url: string) => Promise<unknown> };
      const beforeNpm = guard.hits('self-check').length;
      await expectBlocked('npm undici loaded before the guard', () => undici.request(`http://${host}/`), 'some');
      const npmHits = guard.hits('self-check').slice(beforeNpm);
      expect(npmHits.every((h) => h.transport === 'node:net' || h.transport === 'node:tls'), JSON.stringify(npmHits)).toBe(true);
    }
    // The recording fetch (a recording double, not a backstop) fails an unexpected address and counts no hit.
    guard.setResponder(() => null);
    await expectBlocked('recording fetch, unexpected address', () => fetch(`http://${host}/`), 0);
    expect(guard.unexpected.map((c) => c.url)).toEqual([`http://${host}/`]);

    const hits = guard.hits('self-check');
    // Every hit names the reserved host or no host. Every DNS function of the installed Node was tried by every route
    // (review L3: counted from the installed Node, not hard-coded).
    expect(hits.every((h) => h.target === '' || h.target.includes(host) || h.target === '(object)'), JSON.stringify(hits.slice(0, 5))).toBe(true);
    const tried = (prefix: string) => expected.filter((label) => label.includes(prefix)).length;
    // Module, named-import and createRequire attempts carry "dns" in their label; instance attempts read "Resolver#".
    expect(tried('dns')).toBeGreaterThan(0);
    expect(hits.filter((h) => h.transport.startsWith('node:dns')).length).toBe(tried('dns') + tried('Resolver#'));
  });

  it('jsdom does not load an image or other file (image-loading phase: zero hits)', async () => {
    guard.startPhase('image-loading');
    const img = document.createElement('img');
    img.src = `http://${guard.BLOCKED_HOST}/sheet.png`;
    document.body.appendChild(img);
    const link = document.createElement('link');
    link.rel = 'stylesheet';
    link.href = `http://${guard.BLOCKED_HOST}/style.css`;
    document.head.appendChild(link);
    await new Promise((resolve) => setTimeout(resolve, 50));
    img.remove();
    link.remove();
    expect(guard.hits('image-loading')).toEqual([]);
  });
});

// ---------------------------------------------------------------------------------------------------------------------
// The real run.

/** Base-code control (on 2a50d410 only): the follow-up's names are not there to assert. */
const BASE_CONTROL = process.env.STEP3_NAMES_P2_BASE_CONTROL === '1';

/** A card's list entry or name, in this code (`data-row-id`) or in the base code (`title`). */
function rowEl(root: ParentNode, id: string, tag: 'button' | 'span'): HTMLElement {
  const el = root.querySelector<HTMLElement>(`${tag}[data-row-id="${id}"], ${tag}[title="${id}"]`);
  if (!el) throw new Error(`no ${tag} for ${id}`);
  return el;
}

/**
 * One real run, in Korean: press Draw on the linked pre-teen card, link the old sheet on a card with no sheet, save an
 * identity link chosen in the select, pick a voice on a card. Returns the recording doubles' logs and what was shown.
 */
async function realRun(name: string) {
  const { render, screen, waitFor, within, fireEvent, cleanup, act } = rtl;
  guard.startPhase(name);
  svc.log.length = 0;
  svc.jobs.clear();
  guard.setResponder(scriptedReply);
  resetConfig();
  upstream.set(NO_RUN);
  const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
  const fetched = (method: string, url: string) => guard.fetchLog.some((c) => c.method === method && c.url === url);

  render(React.createElement(App, { projectId: 'p1' }));
  await waitFor(() => expect(screen.queryByText(t('rc3_sheets_title'))).not.toBeNull());
  await waitFor(() => expect(fetched('GET', '/api/rc3-config')).toBe(true));
  act(() => upstream.set({ ...NO_RUN, runs: [RUN], run: RUN }));
  const nav = () => screen.getByRole('navigation', { name: t('rc3_sheets_title') });
  await waitFor(() => nav());
  await waitFor(() => expect(fetched('GET', '/api/rc3-identity?projectId=p1')).toBe(true));
  const cardOf = (id: string) => rowEl(document, id, 'span').closest('article') as HTMLElement;

  // 1. Draw on the linked pre-teen card: its request carries the same-person sentence.
  fireEvent.click(rowEl(nav(), 'C_NARIN_PRETEEN', 'button'));
  await waitFor(() => expect(within(cardOf('C_NARIN_PRETEEN')).queryByTestId('sheet-identity-C_NARIN_PRETEEN')).not.toBeNull());
  fireEvent.click(within(cardOf('C_NARIN_PRETEEN')).getByText(t('rc3_sheets_draw')).closest('button') as HTMLButtonElement);
  await waitFor(() => expect(svc.log.some((c) => c.name === 'markPropSheetDrawPending')).toBe(true));
  await waitFor(() => expect(fetched('POST', '/api/prop-design/orchestrator/submit')).toBe(true));

  // 2. Link the old sheet on a card with no sheet entry (the option is chosen by its value, the sheet's document).
  const orphans = screen.getByTestId('row-orphans-C_HAN_BEFORE_ACCIDENT') as HTMLSelectElement;
  const orphanOptions = Array.from(orphans.options).map((o) => ({ value: o.value, text: o.textContent }));
  fireEvent.change(orphans, { target: { value: 'docOld' } });
  await waitFor(() => expect(svc.log.some((c) => c.name === 'updateProp')).toBe(true));
  await waitFor(() => expect(svc.log.filter((c) => c.name === 'getProps').length).toBeGreaterThanOrEqual(2));
  await new Promise((resolve) => setTimeout(resolve, 20));

  // 3. Save an identity link on the young card, chosen in the select by its value (the base's ID).
  const panel = await waitFor(() => screen.getByTestId('identity-C_LEON_YOUNG'));
  const variant = within(panel).getByTestId('identity-variant-C_LEON_YOUNG') as HTMLSelectElement;
  const variantOptions = Array.from(variant.options).map((o) => ({ value: o.value, text: o.textContent }));
  fireEvent.change(variant, { target: { value: 'C_LEON_CHILD' } });
  fireEvent.click(within(panel).getByText(t('rc3_identity_save')).closest('button') as HTMLButtonElement);
  await waitFor(() => expect(fetched('PUT', '/api/rc3-identity/record')).toBe(true));
  await new Promise((resolve) => setTimeout(resolve, 20));

  // 4. Pick a voice on the teen card (its current voice is not in the list).
  const voice = screen.getByTestId('voice-select-name:C_SUA_TEEN') as HTMLSelectElement;
  const voiceOptions = Array.from(voice.options).map((o) => ({ value: o.value, text: o.textContent }));
  const picked = TTS_VOICES.filter((v) => v.gender === 'female')[0].id;
  fireEvent.change(voice, { target: { value: picked } });
  await waitFor(() => expect(fetched('POST', '/api/rc3-voice-bible/orchestrator')).toBe(true));
  await new Promise((resolve) => setTimeout(resolve, 20));

  // What the page showed in this run: the list's names (drawn from `data-text`), and the choices' texts.
  const listNames = Object.fromEntries(
    CHARACTERS.map((id) => [id, rowEl(nav(), id, 'button').querySelector('[data-text]')?.getAttribute('data-text') ?? null])
  );
  const voiceRowName = screen.getByTestId('voice-row-name-name:C_SUA_TEEN').textContent;
  cleanup();
  return {
    shown: { listNames, orphanOptions, variantOptions, voiceOptions, voiceRowName },
    picked,
    hits: guard.hits(name),
    unexpected: [...guard.unexpected],
    requests: guard.fetchLog.map((c) => ({ ...c })),
    services: svc.log.map((c) => ({ ...c })),
  };
}

/** The base code's requests for this run (method and address), in order: the same run on the base commit 2a50d410. */
const BASE_REQUESTS: string[] = [
  'GET /api/rc3-config',
  'GET /api/rc3-identity?projectId=p1',
  'GET /api/rc3-identity?projectId=p1',
  'POST /api/prop-design/orchestrator/submit',
  'PUT /api/rc3-identity/record',
  'GET /api/rc3-identity?projectId=p1',
  'POST /api/rc3-voice-bible/orchestrator',
];
/** The base code's Firestore service calls for this run, counted by name (same base run). */
const BASE_SERVICES: Record<string, number> = {
  getProject: 2,
  subscribeToProjectPropDesignJobs: 1,
  subscribeToProjectBgJobs: 1,
  subscribeRc3Voices: 1,
  getIdConverter: 3,
  getProps: 2,
  getBackgrounds: 2,
  markPropSheetDrawPending: 1,
  updateProp: 1,
  // #1097: the draw writes the English copy of a description that has none.
  writeDescriptionEn: 1,
};

describe('R-P2: the page with readable names sends what the base code sent', () => {
  it('a real run: zero hits; the base code requests and service calls; no shown name or new word in any of them', async () => {
    const run = await realRun('run');
    runLog = { requests: run.requests, services: run.services, shown: run.shown, picked: run.picked };
    expect(run.hits).toEqual([]);
    expect(run.unexpected).toEqual([]);

    if (!BASE_CONTROL) {
      // Not vacuous: every new kind of name was on screen in this run.
      expect(run.shown.listNames).toEqual({
        C_NARIN_PRETEEN: '나린 (초등학생 무렵)', // 나린 (초등학생 무렵)
        C_NARIN_PRESENT: `나린 (${translate('rc3_label_variant_present', 'ko')})`,
        C_LEON_CHILD: `레온 (${translate('rc3_sheets_version_n', 'ko').replace('{n}', '1')})`,
        C_LEON_YOUNG: `레온 (${translate('rc3_sheets_version_n', 'ko').replace('{n}', '2')})`,
        C_SUA_TEEN: `수아 (${translate('rc3_sheets_variant_teen', 'ko')})`,
        C_SUA_ELDER: `수아 (${translate('rc3_sheets_variant_elder', 'ko')})`,
        C_HAN_BEFORE_ACCIDENT: `한여름 (${translate('rc3_sheets_version_n', 'ko').replace('{n}', '1')})`,
        C_HAN_PRESENT: `한여름 (${translate('rc3_label_variant_present', 'ko')})`,
      });
      expect(run.shown.orphanOptions).toEqual([
        { value: '', text: translate('rc3_sheets_use_existing_none', 'ko') },
        { value: 'docOld', text: `나린 (${translate('rc3_label_variant_child', 'ko')})` },
      ]);
      expect(run.shown.variantOptions.map((o) => o.value)).toEqual(['', 'C_NARIN_PRESENT', 'C_LEON_CHILD']);
      expect(run.shown.variantOptions[2].text).toBe(run.shown.listNames.C_LEON_CHILD);
      expect(run.shown.voiceOptions[0]).toEqual({ value: 'v-unlisted-sua', text: translate('rc3_voice_unlisted', 'ko') });
      expect(run.shown.voiceRowName).toBe(run.shown.listNames.C_SUA_TEEN);
    }

    // The same requests in the same order, and every Firestore service call as often, as the base code.
    if (!BASE_CONTROL) {
      expect(run.requests.map((c) => `${c.method} ${c.url}`)).toEqual(BASE_REQUESTS);
      const counts: Record<string, number> = {};
      for (const c of run.services) counts[c.name] = (counts[c.name] ?? 0) + 1;
      expect(counts).toEqual(BASE_SERVICES);
    }

    // What each action sends, as before: IDs and the row's own label, never a shown name.
    const submit = run.requests.find((c) => c.url === '/api/prop-design/orchestrator/submit')!;
    expect(String((submit.body as { prompt?: string }).prompt)).toContain('This is the same person as 나린, age 10.');
    const save = run.requests.find((c) => c.url === '/api/rc3-identity/record')!;
    expect(save).toEqual({
      method: 'PUT',
      url: '/api/rc3-identity/record',
      body: { projectId: 'p1', entityId: 'C_LEON_YOUNG', inheritsFrom: 'C_LEON_CHILD', ageNote: '', constraints: [], baseVersion: 0 },
    });
    const voice = run.requests.find((c) => c.url === '/api/rc3-voice-bible/orchestrator')!;
    expect(voice.body).toEqual({ action: 'voice', projectId: 'p1', docId: 'vp-sua', voiceId: run.picked });
    const link = run.services.find((c) => c.name === 'updateProp')!;
    expect((link.args as unknown[]).slice(0, 2)).toEqual(['p1', 'docOld']);
    expect(JSON.stringify(link.args)).toContain('C_HAN_BEFORE_ACCIDENT');

    // None of the follow-up's words or names reaches a request body or a service call's arguments. (Single common
    // English words, such as "teen" or the colour words, are left out: English prompt text may use them.)
    const words = (['ko', 'en'] as const).flatMap((lang) => [
      translate('rc3_sheets_variant_preteen', lang),
      translate('rc3_sheets_version_n', lang).replace('{n}', '1'),
      translate('rc3_sheets_version_n', lang).replace('{n}', '2'),
      translate('rc3_sheets_technical', lang),
      translate('rc3_sheets_script_id', lang).replace('{id}', ''),
      translate('rc3_sheets_history_image_alt', lang).replace('{name}', ''),
      translate('rc3_voice_unlisted', lang),
      translate('rc3_voice_language_zh', lang),
      translate('rc3_bg_views_description_placeholder', lang),
    ]);
    words.push(translate('rc3_sheets_variant_teen', 'ko'), translate('rc3_sheets_variant_elder', 'ko'));
    if (!BASE_CONTROL) words.push(...Object.values(run.shown.listNames).filter((n): n is string => Boolean(n)));
    const sent = JSON.stringify({ requests: run.requests, services: run.services });
    if (!BASE_CONTROL) {
      // (On the base commit the new keys do not exist, so there is nothing to look for.)
      expect(words.every((word) => word.trim().length > 1)).toBe(true);
      for (const word of words) expect(sent.includes(word), word).toBe(false);
    }

    // The Firebase SDK was set up, never asked to read, listen or write; `arrayUnion` built the link's value.
    expect([...new Set(guard.setupCalls.map((c) => `${c.module}.${c.fn}`))].sort()).toEqual([
      'firebase/app.getApps', 'firebase/app.initializeApp', 'firebase/firestore.arrayUnion', 'firebase/firestore.getFirestore',
    ]);
  });
});
