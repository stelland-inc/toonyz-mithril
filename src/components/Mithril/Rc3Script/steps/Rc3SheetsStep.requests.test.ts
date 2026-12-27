// @vitest-environment jsdom
/**
 * M1-8 P2 (plan revision 8; revision 7 section 6.1 for the guard): with M1-8 (always on since revision 8), the Step 3
 * page sends exactly the requests and makes exactly the Firestore service calls it made before M1-8 (the base code),
 * none of them carries anything M1-8 shows, and nothing can leave the test process while it does.
 *
 * Order of events in this file:
 * 1. `vi.hoisted` installs the network guard (`Rc3SheetsStep.requests.guard.ts`) before any other module is evaluated:
 *    the recording `fetch` stub, and fail-closed backstops on `XMLHttpRequest`, `WebSocket`, `EventSource`,
 *    `navigator.sendBeacon`, Node's connection functions and Node's name lookup, with `syncBuiltinESMExports()`.
 * 2. `vi.mock` stands in for the Firestore services the page uses (recording doubles) and wraps the Firebase SDK
 *    entry points as fail-closed backstops, except the named set-up calls made when `src/lib/firebase.ts` and
 *    `src/lib/firestore.ts` load.
 * 3. This file imports nothing from the page's module graph statically (it is `.ts`, so no JSX runtime is injected).
 *    `beforeAll` loads the first order probe, then the page's graph with `await import(...)`, then the last probe.
 * 4. Phases, each with its own hit counter: the load phase, the backstops' self-check (every backstop triggered on
 *    purpose), the image loading check, then one real run of the page. Every fail-closed counter is zero
 *    in the real run; its requests and service calls are the ones the base code makes (BASE_REQUESTS, BASE_SERVICES,
 *    taken from a run of the same fixture on the base commit 2cdc34ee, plan revision 8).
 *
 * With M1_8_P2_AUDIT_OUT set, the run also writes the transport audit's raw data (the modules actually loaded, the
 * native module resolutions, the built-ins loaded while the page's graph was evaluated) and the run's full request and
 * service-call logs to that file, for the one-time comparison with the base code.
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
      (id) => id.includes('/src/') && !id.includes('Rc3SheetsStep.requests.test')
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
  const out = process.env.M1_8_P2_AUDIT_OUT;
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
  const glossary = [
    {
      name: 'Mina',
      type: 'CHARACTER',
      role: 'main',
      variants: [
        { id: 'C_MINA_PRESENT', description: 'A tall woman with red hair.', tags: ['umbrella', 'student'], ageCategory: 'young_adult' },
        { id: 'C_MINA_CHILD', description: 'A small girl.', tags: ['umbrella'], ageCategory: 'young_child' },
      ],
    },
    { name: 'Cafe', type: 'LOCATION', variants: [{ id: 'L_CAFE', description: 'Small corner cafe.', tags: ['coffee'] }] },
  ];
  const props = [
    { id: 'docM', name: 'C_MINA_PRESENT', category: 'character', description: '', designSheetImageRef: 'https://cdn.test/p1/mina.png', sheetDrawnAt: 1000 },
    { id: 'docC', name: 'C_MINA_CHILD', category: 'character', description: '', designSheetImageRef: '', referenceImageRefs: [] },
  ];
  return { log, rec, jobs, glossary, props };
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
vi.mock('../hooks/useRc3VoiceProfiles', () => ({ useRc3VoiceProfiles: () => [] }));
vi.mock('../components/VoiceCastPanel', async () => {
  const { createElement } = await import('react');
  return { VoiceCastPanel: () => createElement('div', { 'data-testid': 'voice-cast' }) };
});
vi.mock('../components/RoomReviewPanel', async () => {
  const { createElement } = await import('react');
  return { RoomReviewPanel: (p: { backgroundId: string }) => createElement('div', { 'data-testid': `room-review-${p.backgroundId}` }) };
});

// Fail-closed Firebase SDK backstops. Allowed: the set-up calls made while src/lib/firebase.ts and src/lib/firestore.ts
// load (getApps, initializeApp or getApp, getFirestore), which open no connection; the runs below prove it (no Node
// connection or lookup is attempted). Every other function, if called, records a hit and fails.
vi.mock('firebase/app', async (importOriginal) =>
  guard.wrapModule('firebase/app', await importOriginal<Record<string, unknown>>(), ['getApps', 'getApp', 'initializeApp'])
);
vi.mock('firebase/firestore', async (importOriginal) =>
  guard.wrapModule('firebase/firestore', await importOriginal<Record<string, unknown>>(), ['getFirestore'])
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
      entityId: 'C_MINA_PRESENT', name: 'Mina', sheetImageRef: 'https://cdn.test/p1/mina.png', usable: true, record: null,
      crops: { key: 'k1', status: 'auto', crops: { face: 'https://cdn.test/p1/crops/mina-face.webp' } },
    },
  ],
  records: { C_MINA_CHILD: { inheritsFrom: 'C_MINA_PRESENT', ageNote: 'age 8', constraints: [], version: 1 } },
  findings: [],
};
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

/** The scripted replies, the same for every run. Anything else is unexpected (recorded, and the request fails). */
function scriptedReply(call: { method: string; url: string }) {
  if (call.method === 'GET' && call.url === '/api/rc3-config') return { status: 200, body: SERVER_CONFIG };
  if (call.method === 'GET' && call.url === '/api/rc3-identity?projectId=p1') return { status: 200, body: IDENTITY_LIST };
  if (call.method === 'POST' && call.url === '/api/prop-design/orchestrator/submit') return { status: 200, body: { jobId: 'job-1' } };
  return null;
}

beforeAll(async () => {
  process.env.NEXT_PUBLIC_RC3_ENABLED = 'true';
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

describe('M1-8 P2: the guard is in place before the page loads', () => {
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

describe('M1-8 P2: the backstops reject every attempt (self-check phase)', () => {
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

/** One real run: mount, open the child's card, press Draw. Returns the recording doubles' logs. */
async function realRun(name: string) {
  const { render, screen, waitFor, within, fireEvent, cleanup, act } = rtl;
  guard.startPhase(name);
  svc.log.length = 0;
  svc.jobs.clear();
  guard.setResponder(scriptedReply);
  resetConfig();
  upstream.set(NO_RUN);
  const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

  render(React.createElement(App, { projectId: 'p1' }));
  await waitFor(() => expect(screen.queryByText(t('rc3_sheets_title'))).not.toBeNull());
  await waitFor(() => expect(guard.fetchLog.some((c) => c.url === '/api/rc3-config')).toBe(true));
  act(() => upstream.set({ ...NO_RUN, runs: [RUN], run: RUN }));
  const nav = await waitFor(() => screen.getByRole('navigation', { name: t('rc3_sheets_title') }));
  await waitFor(() => expect(guard.fetchLog.some((c) => c.url === '/api/rc3-identity?projectId=p1')).toBe(true));
  fireEvent.click(oneByRowId(nav, 'C_MINA_CHILD'));
  const card = allByRowId(document, 'C_MINA_CHILD').find((el) => el.tagName === 'SPAN')!.closest('article') as HTMLElement;
  await waitFor(() => expect(within(card).queryByTestId('sheet-identity-C_MINA_CHILD')).not.toBeNull());
  const draw = within(card).getByText(t('rc3_sheets_draw')).closest('button') as HTMLButtonElement;
  fireEvent.click(draw);
  await waitFor(() => expect(svc.log.some((c) => c.name === 'markPropSheetDrawPending')).toBe(true));
  await new Promise((resolve) => setTimeout(resolve, 20));
  // What M1-8 showed in this run, kind by kind: its role and age marks, its keyword lines and its person groups.
  const m18Shown = Object.fromEntries(
    (['row-role', 'row-age', 'row-keywords', 'library-person'] as const).map((kind) => [
      kind,
      document.querySelectorAll(`[data-testid^="${kind}-"]`).length,
    ])
  );
  cleanup();
  return {
    m18Shown,
    hits: guard.hits(name),
    unexpected: [...guard.unexpected],
    requests: guard.fetchLog.map((c) => ({ ...c })),
    services: svc.log.map((c) => ({ ...c })),
  };
}

/** The base code's requests for this run (method and address), in order: a run of this fixture on 2cdc34ee. */
const BASE_REQUESTS = [
  'GET /api/rc3-config',
  'GET /api/rc3-identity?projectId=p1',
  'GET /api/rc3-identity?projectId=p1',
  'POST /api/prop-design/orchestrator/submit',
];
/** The base code's Firestore service calls for this run, counted by name (same base run). */
const BASE_SERVICES: Record<string, number> = {
  getProject: 2,
  subscribeToProjectPropDesignJobs: 1,
  subscribeToProjectBgJobs: 1,
  subscribeRc3Voices: 1,
  getIdConverter: 2,
  getProps: 1,
  getBackgrounds: 1,
  markPropSheetDrawPending: 1,
  // #1097: the draw writes the English copy of a description that has none (one write, no other service).
  writeDescriptionEn: 1,
};

describe('M1-8 P2: the page with M1-8 sends what it sent before M1-8', () => {
  it('a real run: zero hits on every fail-closed backstop; the requests and service calls of the base code', async () => {
    const run = await realRun('run');
    runLog = { m18Shown: run.m18Shown, requests: run.requests, services: run.services };
    expect(run.hits).toEqual([]);
    expect(run.unexpected).toEqual([]);
    // Not vacuous (review L-1): every kind of M1-8 element showed in this run. The fixture: Mina's two versions (role
    // and age on both, keywords on both) form one person group, and the cafe has a keyword.
    expect(run.m18Shown).toEqual({ 'row-role': 2, 'row-age': 2, 'row-keywords': 3, 'library-person': 1 });
    // No new request, and the same requests in the same order: the config, the identity list (read on mount and again
    // once the sheet rows arrive), and the Draw request last.
    expect(run.requests.map((c) => `${c.method} ${c.url}`)).toEqual(BASE_REQUESTS);
    // P6: no new read. Every Firestore service call, the glossary reads (the page's own and the sheets hook's)
    // included, is made as often as in the base code.
    const counts: Record<string, number> = {};
    for (const c of run.services) counts[c.name] = (counts[c.name] ?? 0) + 1;
    expect(counts).toEqual(BASE_SERVICES);
    // Review M-1: nothing M1-8 shows reaches a request body or a service call's arguments: none of the glossary's
    // keywords, raw role or age values, or the words the page shows for them, in either language. (The base run's logs
    // contain none of them either.)
    const { stageKey } = await import('@/lib/rc3/voiceStages');
    const shownWords = (['ko', 'en'] as const).flatMap((lang) => [
      translate('rc3_sheets_role_main', lang),
      translate(stageKey('young_adult'), lang),
      translate(stageKey('young_child'), lang),
      translate('rc3_sheets_keywords', lang),
      translate('rc3_sheets_glossary_fact_hint', lang),
      translate('rc3_sheets_person_group_hint', lang),
    ]);
    const sent = JSON.stringify({ requests: run.requests, services: run.services });
    for (const value of ['umbrella', 'student', 'coffee', 'young_adult', 'young_child', '"main"', ...shownWords]) {
      expect(sent.includes(value), value).toBe(false);
    }
    // The Firebase SDK was only set up, never asked to read, listen or write (review L2: the exact list).
    expect(guard.setupCalls.map((c) => `${c.module}.${c.fn}`)).toEqual([
      'firebase/app.getApps', 'firebase/app.initializeApp', 'firebase/firestore.getFirestore',
    ]);
  });
});
