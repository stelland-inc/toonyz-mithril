// @vitest-environment jsdom
/**
 * C-12 (S3-202), off-identity: the sheet draws the page sends, and the prompts it shows, equal the **base's**.
 *
 * `__fixtures__/rc4_c12_sheet_off_baseline.json` holds, per scenario, as the hook ran on the base `07cb912d1` (without
 * C-12), the SHA-256 of
 * - `requests`: every fetch the page made, in order (address, method, parsed body), from mount to the end of one draw;
 * - `pending`: every pending-draw record it wrote (`markPropSheetDrawPending`), in order;
 * - `prompts`: what the prompt box is built from for the drawn row (`defaultPrompt` without and with the identity
 *   clause, and `nextDrawing` with the identity list: its box text, the prompt it sends and its edit).
 * It was written by running this same file there with `RC4_C12_BASELINE_WRITE=<path>`. A mismatch means a change
 * reached a sheet request with the switch off: fix the change, never the golden.
 *
 * Scenarios: three server configs (not loaded, identity assets off, identity assets on; #1071's edit redraw on in both
 * loaded ones, as the server sends it) x five draws (a character from its card line; a character whose PD edited the
 * prompt; a character whose card line changed since its current picture, the #1071 edit; a younger version linked to
 * its adult, drawn on the adult's face with identity assets on; an item) = 15. Offline and $0: every fetch is answered
 * here.
 */
import crypto from 'crypto';
import fs from 'fs';
import path from 'path';
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { JobQueueDocument } from '../../services/firestore/jobQueue';
import type { PropDocument, Rc3Run } from '../../services/firestore/types';

const m = vi.hoisted(() => ({
  getProps: vi.fn(),
  saveProp: vi.fn(),
  getBackgrounds: vi.fn(),
  getIdConverter: vi.fn(),
  subscribe: vi.fn(),
  markPropSheetDrawPending: vi.fn(),
  any: vi.fn(),
}));
const project = vi.hoisted(() => ({ currentProject: { styleId: null, guidedSettings: null } }));
vi.mock('@/contexts/ProjectContext', () => ({ useProject: () => project }));
const mithril = vi.hoisted(() => ({
  value: { customApiKey: 'key-1', pipelineSettings: { genreHint: 'romance_fantasy' } },
}));
vi.mock('../../MithrilContext', () => ({ useMithril: () => mithril.value }));
vi.mock('../../services/firestore/jobQueue', () => ({ subscribeToProjectPropDesignJobs: m.subscribe }));
const rc3Config = vi.hoisted(() => ({ value: null as Record<string, unknown> | null }));
vi.mock('@/lib/rc3/useRc3Config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/useRc3Config')>();
  return { ...actual, useRc3Config: () => rc3Config.value };
});
vi.mock('../../services/firestore/propDesigner', () => ({
  getProps: m.getProps,
  saveProp: m.saveProp,
  updatePropDesignSheetImage: m.any,
  updateProp: m.any,
}));
vi.mock('../../hooks/useTranslateOnSave', () => ({
  useTranslateOnSave: () => ({ save: async (value: string) => ({ finalValue: value, sourceKo: null, translated: false }) }),
}));
vi.mock('../../services/firestore/bgSheet', () => ({
  getBackgrounds: m.getBackgrounds,
  saveBackground: m.any,
  updateBackgroundAngleImage: m.any,
  updateBackgroundReferenceData: m.any,
  updateBackground: m.any,
  updateBackgroundAnglePrompts: m.any,
}));
vi.mock('../../services/firestore/rc3Sheets', () => ({
  applyPropSheetDraw: m.any,
  applyBackgroundSheetDraw: m.any,
  markPropSheetDrawPending: m.markPropSheetDrawPending,
  restorePropSheet: m.any,
  restoreBackgroundSheet: m.any,
  Rc3SheetRestoreError: class extends Error {},
}));
vi.mock('../../services/firestore/idConverter', () => ({ getIdConverter: m.getIdConverter }));
vi.mock('../../services/firestore', () => ({ recordPromptProvenance: m.any }));
vi.mock('../../services/s3', () => ({ uploadBackgroundImage: m.any, uploadPropReferenceImage: m.any }));

import type { Rc3IdentityList } from '@/lib/rc3/rc3Identity';
import { useRc3Sheets } from './useRc3Sheets';

const GOLDEN = path.join(__dirname, '__fixtures__', 'rc4_c12_sheet_off_baseline.json');
const WRITE = process.env.RC4_C12_BASELINE_WRITE;
const BASE = '07cb912d1';

const SUBMIT = '/api/prop-design/orchestrator/submit';
const ADULT_PICTURE = 'https://cdn/mina-sheet.webp';
const CURRENT_PICTURE = 'https://cdn/mina-current.webp';
const FACE = 'https://cdn/crops/mina-face.webp';
const MINA = 'Mina, seventeen. Long black hair in a low ponytail, brown eyes, navy school uniform. Cheerful, loves old books.';

const run = {
  id: 'run1',
  brief: { style: 'webtoon style' },
  storyPack: { locations: [] },
  script: {
    scenes: [{ beats: [{ actor_refs: ['C_MINA', 'C_MINA_CHILD'], source_refs: ['P1'] }] }],
  },
  sourceItemRefs: { P1: ['I_SWORD'] },
} as unknown as Rc3Run;

const identityList: Rc3IdentityList = {
  rows: [
    {
      entityId: 'C_MINA',
      name: 'Mina',
      sheetImageRef: ADULT_PICTURE,
      crops: { key: 'k1', status: 'auto', crops: { face: FACE, body: 'https://cdn/crops/mina-body.webp' } },
      usable: true,
      record: null,
    },
  ],
  records: { C_MINA_CHILD: { inheritsFrom: 'C_MINA', ageNote: '', constraints: [], version: 1 } },
  findings: [],
};

const prop = (extra: Partial<PropDocument>) => ({ category: 'character', designSheetImageRef: '', ...extra }) as PropDocument;

const CONFIGS: Record<string, Record<string, unknown> | null> = {
  none: null,
  plain: { identityAssets: false, sheetEditRedraw: true },
  assets: { identityAssets: true, sheetEditRedraw: true },
};

/** Each draw: the prop documents the page loads and the row it draws. */
const DRAWS: Record<string, { props: PropDocument[]; kind: 'character' | 'item'; id: string }> = {
  card: {
    props: [prop({ id: 'p1', name: 'C_MINA', description: MINA }), prop({ id: 'p2', name: 'C_MINA_CHILD', description: 'Mina at eight.' })],
    kind: 'character',
    id: 'C_MINA',
  },
  edited: {
    props: [
      prop({
        id: 'p1', name: 'C_MINA', description: MINA,
        designSheetPrompt: 'My own prompt: Mina with short red hair.', designSheetPromptBasis: MINA,
      } as Partial<PropDocument>),
      prop({ id: 'p2', name: 'C_MINA_CHILD', description: 'Mina at eight.' }),
    ],
    kind: 'character',
    id: 'C_MINA',
  },
  redraw: {
    props: [
      prop({
        id: 'p1', name: 'C_MINA', description: MINA, designSheetImageRef: CURRENT_PICTURE, designSheetPrompt: 'old prompt',
        sheetDrawnAt: 5,
        sheetDraw: {
          imageRef: CURRENT_PICTURE, prompt: 'old prompt', promptSourceKo: null, promptBasis: null, drawnAt: 5,
          references: [], description: 'Mina, seventeen. Short black hair.',
        },
      } as Partial<PropDocument>),
      prop({ id: 'p2', name: 'C_MINA_CHILD', description: 'Mina at eight.' }),
    ],
    kind: 'character',
    id: 'C_MINA',
  },
  variant: {
    props: [
      prop({ id: 'p1', name: 'C_MINA', description: MINA, designSheetImageRef: ADULT_PICTURE }),
      prop({ id: 'p2', name: 'C_MINA_CHILD', description: 'Mina at eight. Black bob, brown eyes, yellow raincoat.' }),
    ],
    kind: 'character',
    id: 'C_MINA_CHILD',
  },
  item: {
    props: [
      prop({ id: 'p1', name: 'C_MINA', description: MINA }),
      prop({ id: 'p9', name: 'I_SWORD', category: 'object', description: 'A pale blade with a moon on the guard.' }),
    ],
    kind: 'item',
    id: 'I_SWORD',
  },
};

const ok = (body: object) => ({ ok: true, status: 200, json: async () => body });
const fetchMock = vi.fn();

/** How the page's fetches are answered; a test may answer more addresses (`extra`). */
function answer(extra: (url: string) => unknown = () => undefined) {
  fetchMock.mockImplementation(async (url: string) => {
    const own = extra(String(url));
    if (own !== undefined) return own;
    if (String(url).startsWith('/api/rc3-identity')) return ok(identityList);
    if (url === SUBMIT) return ok({ jobId: 'job-1' });
    return ok({});
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  rc3Config.value = null;
  vi.stubGlobal('fetch', fetchMock);
  m.getBackgrounds.mockResolvedValue([]);
  m.getIdConverter.mockResolvedValue(null);
  m.subscribe.mockImplementation((_pid: string, _cb: (jobs: JobQueueDocument[]) => void) => () => {});
  m.markPropSheetDrawPending.mockResolvedValue(undefined);
  answer();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const sha = (value: unknown) => crypto.createHash('sha256').update(JSON.stringify(value), 'utf8').digest('hex');

/** The page's fetches, in order, with each body parsed. */
function requests() {
  return fetchMock.mock.calls.map(([url, init]) => ({
    url: String(url),
    method: init?.method ?? 'GET',
    body: typeof init?.body === 'string' ? JSON.parse(init.body) : null,
  }));
}

/** Mount the step with `config`, draw `draw`'s row, and return what it sent, wrote and showed. */
async function runScenario(config: Record<string, unknown> | null, draw: (typeof DRAWS)[string]) {
  rc3Config.value = config;
  m.getProps.mockResolvedValue(draw.props);
  const hook = renderHook(() => useRc3Sheets('proj1', run));
  await waitFor(() => expect(hook.result.current.rows.some((r) => r.kind === draw.kind && r.id === draw.id)).toBe(true));
  await waitFor(() => expect(hook.result.current.loading).toBe(false));
  const row = () => hook.result.current.rows.find((r) => r.kind === draw.kind && r.id === draw.id)!;
  const next = hook.result.current.nextDrawing(row(), identityList);
  const prompts = {
    default: hook.result.current.defaultPrompt(row()),
    anchored: row().kind === 'character' ? hook.result.current.defaultPrompt(row(), true) : null,
    box: next.promptText,
    sent: next.prompt,
    edit: next.edit,
  };
  await act(() => hook.result.current.draw(row()));
  const out = { requests: requests(), pending: m.markPropSheetDrawPending.mock.calls, prompts };
  hook.unmount();
  return { out, hook };
}

const golden: Record<string, Record<string, string>> = WRITE
  ? {}
  : JSON.parse(fs.readFileSync(GOLDEN, 'utf8')).scenarios;
const written: Record<string, Record<string, string>> = {};

describe('C-12 off-identity: the sheet draws and prompts equal the base', () => {
  for (const [configName, config] of Object.entries(CONFIGS)) {
    for (const [drawName, draw] of Object.entries(DRAWS)) {
      const name = `${configName}/${drawName}`;
      it(`${name}: requests, pending records and prompts as the base`, async () => {
        const { out } = await runScenario(config, draw);
        // Every scenario draws exactly once, and exercises what its name says.
        const submits = out.requests.filter((r) => r.url === SUBMIT);
        expect(submits).toHaveLength(1);
        const body = submits[0].body;
        expect(body.prompt.includes('My own prompt')).toBe(drawName === 'edited');
        expect('editBase' in body).toBe(drawName === 'redraw' && config !== null);
        expect('identityAnchorImages' in body).toBe(drawName === 'variant' && configName === 'assets');
        expect(body.category).toBe(drawName === 'item' ? 'object' : 'character');
        expect(out.pending).toHaveLength(1);
        const got = { requests: sha(out.requests), pending: sha(out.pending), prompts: sha(out.prompts) };
        if (WRITE) {
          written[name] = got;
          return;
        }
        expect(got).toEqual(golden[name]);
      });
    }
  }
});

afterAll(() => {
  if (WRITE) fs.writeFileSync(WRITE, JSON.stringify({ base: BASE, scenarios: written }, null, 1) + '\n');
});
