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
vi.mock('../../services/firestore/jobQueue', () => ({ subscribeToProjectPropDesignJobs: m.subscribe, subscribeToProjectBgJobs: () => () => {} }));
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
import type { Rc3SheetRow } from '../utils/sheets';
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
    // The hook's `defaultPrompt` takes the identity-clause flag too (as `nextDrawing` calls it); its interface names one.
    anchored: row().kind === 'character'
      ? (hook.result.current.defaultPrompt as (r: Rc3SheetRow, anchor?: boolean) => string)(row(), true)
      : null,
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

// --- C-12 on the head: the switch false, and the switch on with no usable look, draw exactly as off --------------------

const LOOKS = '/api/rc4-sheet-looks?projectId=proj1&runId=run1';
const looksAnswer = (looks: Record<string, unknown> = {}, extra: Record<string, unknown> = {}) => ({
  schema: 'rc4.sheet_from_record.v1',
  language: 'en',
  refused: null,
  looks,
  fallback: [
    { id: 'C_MINA', reason: 'not_approved' },
    { id: 'C_MINA_CHILD', reason: 'not_approved' },
  ],
  ...extra,
});
const fail = (status: number, error: string) => ({ ok: false, status, json: async () => ({ error }) });
const only = (out: { requests: ReturnType<typeof requests> }, url: string) => out.requests.filter((r) => r.url === url);
const withSwitch = (config: Record<string, unknown> | null, on: boolean) => ({ ...(config ?? {}), sheetFromRecord: on });

describe('C-12 on the head: no usable approved look draws exactly as the switch off', () => {
  const MODES: Record<string, { answer: (url: string) => unknown; fallback: string }> = {
    none: { answer: (url) => (url === LOOKS ? ok(looksAnswer()) : undefined), fallback: 'not_approved' },
    refused: {
      answer: (url) => (url === LOOKS ? ok(looksAnswer({}, { refused: 'NOT_OPTED_IN', fallback: [] })) : undefined),
      fallback: 'NOT_OPTED_IN',
    },
    broken: { answer: (url) => (url === LOOKS ? fail(500, 'down') : undefined), fallback: 'page_read_failed' },
    unreadable: { answer: (url) => (url === LOOKS ? ok({ looks: {} }) : undefined), fallback: 'page_read_failed' },
  };

  for (const [configName, config] of Object.entries(CONFIGS)) {
    for (const [drawName, draw] of Object.entries(DRAWS)) {
      // A loaded config only: `{ sheetFromRecord: false }` alone is not the base's not-loaded (null) scenario.
      if (config) it(`${configName}/${drawName}: the switch false reads nothing and equals the base`, async () => {
        const { out } = await runScenario({ ...config, sheetFromRecord: false }, draw);
        const got = { requests: sha(out.requests), pending: sha(out.pending), prompts: sha(out.prompts) };
        expect(got).toEqual(golden[`${configName}/${drawName}`]);
        expect(only(out, LOOKS)).toHaveLength(0);
      });
      for (const [modeName, mode] of Object.entries(MODES)) {
        it(`${configName}/${drawName} (${modeName}): the request and prompts equal the switch off; the draw records why`, async () => {
          const off = (await runScenario(config, draw)).out;
          vi.clearAllMocks();
          answer(mode.answer);
          const on = (await runScenario(withSwitch(config, true), draw)).out;
          expect(only(on, SUBMIT)).toEqual(only(off, SUBMIT));
          expect(on.prompts).toEqual(off.prompts);
          // The step's read when it opens, and a character draw's read at the press.
          expect(only(on, LOOKS)).toHaveLength(draw.kind === 'character' ? 2 : 1);
          expect(on.requests.filter((r) => r.url !== LOOKS)).toEqual(off.requests);
          const [, , pending] = on.pending[0];
          const [, , before] = off.pending[0];
          if (draw.kind === 'item') {
            expect(pending).toEqual(before);
          } else {
            expect(pending).toEqual({
              ...before,
              fromRecord: { schema: 'rc4.sheet_from_record.v1', source: null, fallback: mode.fallback },
            });
          }
        });
      }
    }
  }
});

// --- C-12 on the head: an approved look is the whole description of the character ---------------------------------------

const LOOK_TEXT = 'age seventeen; hair silver, cropped short; eyes grey; build tall; wearing a long red coat.';
const CHILD_TEXT = 'age eight; hair silver, in two braids; wearing a green dress.';
const source = (recordKey: string, faceHiddenBy: string[] = []) => ({
  id: 'x', recordKey, stateKey: 'st_age', version: 3, digest: 'd'.repeat(64), faceHiddenBy,
});
const approvedAnswer = (looks: Record<string, string> = { C_MINA: LOOK_TEXT, C_MINA_CHILD: CHILD_TEXT }) =>
  looksAnswer(
    Object.fromEntries(Object.entries(looks).map(([id, text]) => [id, { text, source: source(`rec_${id}`) }])),
    { fallback: [] }
  );
// Words of the card lines, the PD's edit and the glossary that the record's draw must never send.
const CARD_WORDS = ['seventeen.', 'black hair', 'ponytail', 'brown eyes', 'navy', 'Cheerful', 'old books', 'My own prompt',
  'red hair', 'Mina at eight', 'bob', 'raincoat'];

describe('C-12 on the head: a character with an approved look is drawn from it alone', () => {
  for (const [configName, config] of Object.entries(CONFIGS)) {
    for (const [drawName, draw] of Object.entries(DRAWS)) {
      it(`${configName}/${drawName}: the request holds the record's look and no card text; the draw records the version`, async () => {
        const off = (await runScenario(config, draw)).out;
        vi.clearAllMocks();
        answer((url) => (url === LOOKS ? ok(approvedAnswer()) : undefined));
        const on = (await runScenario(withSwitch(config, true), draw)).out;
        const [sent] = only(on, SUBMIT);
        const [before] = only(off, SUBMIT);
        const [, , pending] = on.pending[0];
        if (draw.kind === 'item') {
          expect(sent).toEqual(before);
          expect(on.prompts).toEqual(off.prompts);
          expect(pending).toEqual(off.pending[0][2]);
          return;
        }
        const own = draw.id === 'C_MINA' ? LOOK_TEXT : CHILD_TEXT;
        // The identity sheet's own template with the look as its whole description (`getCharacterSheetFromRecordPrompt`).
        expect(sent.body.prompt).toContain(`Keep hair, eye color, facial features, outfit, and proportions identical across every panel. ${own} Romance Fantasy.`);
        for (const word of CARD_WORDS) expect(sent.body.prompt).not.toContain(word);
        // The template, the genre, the style and the identity anchor are kept; a #1071 edit never is.
        expect(sent.body.prompt).toContain('come only from the character description below');
        expect(sent.body.prompt).toContain('Style: webtoon style');
        expect(sent.body.prompt.match(/Style: webtoon style/g)).toHaveLength(1);
        expect('editBase' in sent.body).toBe(false);
        expect(sent.body.identityAnchorImages).toEqual(before.body.identityAnchorImages);
        expect(sent.body.prompt.includes('This is the same person as')).toBe(before.body.prompt.includes('This is the same person as'));
        const { prompt: _p, editBase: _e, ...rest } = sent.body;
        const { prompt: _bp, editBase: _be, ...restBefore } = before.body;
        expect(rest).toEqual(restBefore);
        // The prompt box shows what is sent (CP1.2): the page's copy of the looks, read when the step opened.
        expect(on.prompts.sent).toBe(sent.body.prompt);
        expect(on.prompts.edit).toBeNull();
        // C12-R-L3: the drawn description is the record's words, not the card line.
        expect(pending).toEqual({
          ...off.pending[0][2],
          description: own,
          fromRecord: {
            schema: 'rc4.sheet_from_record.v1',
            source: { recordKey: `rec_${draw.id}`, stateKey: 'st_age', version: 3, digest: 'd'.repeat(64), faceHiddenBy: [] },
            fallback: null,
          },
        });
      });
    }
  }

  it('the draw sends the look approved at the press, not the one the page read when it opened', async () => {
    let answers = 0;
    answer((url) => {
      if (url !== LOOKS) return undefined;
      answers += 1;
      return ok(approvedAnswer({ C_MINA: answers === 1 ? LOOK_TEXT : 'hair gold; wearing a white suit.' }));
    });
    const { out } = await runScenario(withSwitch(CONFIGS.plain, true), DRAWS.card);
    expect(out.prompts.sent).toContain(LOOK_TEXT); // the box, from the first read
    const [sent] = only(out, SUBMIT);
    expect(sent.body.prompt).toContain('hair gold; wearing a white suit.');
    expect(sent.body.prompt).not.toContain(LOOK_TEXT);
  });

  it('a look the server no longer answers at the press draws as today and says why', async () => {
    const off = (await runScenario(CONFIGS.plain, DRAWS.card)).out;
    vi.clearAllMocks();
    let answers = 0;
    answer((url) => {
      if (url !== LOOKS) return undefined;
      answers += 1;
      return answers === 1 ? ok(approvedAnswer()) : ok(looksAnswer());
    });
    const { out } = await runScenario(withSwitch(CONFIGS.plain, true), DRAWS.card);
    expect(only(out, SUBMIT).map((r) => r.body)).toEqual(only(off, SUBMIT).map((r) => r.body));
    expect(out.pending[0][2].fromRecord).toEqual({ schema: 'rc4.sheet_from_record.v1', source: null, fallback: 'not_approved' });
  });

  it('a hidden face is the server\'s to leave out: the page sends the words it is given, and records why', async () => {
    answer((url) =>
      url === LOOKS
        ? ok(looksAnswer({ C_MINA: { text: 'hair silver; wearing a long red coat.', source: source('rec_m', ['rule']) } }))
        : undefined
    );
    const { out } = await runScenario(withSwitch(CONFIGS.assets, true), DRAWS.card);
    const [sent] = only(out, SUBMIT);
    expect(sent.body.prompt).toContain('panel. hair silver; wearing a long red coat. Romance Fantasy.');
    expect(out.pending[0][2].fromRecord.source.faceHiddenBy).toEqual(['rule']);
  });

  it('without a run there is nothing to read: the draw goes as today and says why', async () => {
    rc3Config.value = withSwitch(CONFIGS.plain, true);
    m.getProps.mockResolvedValue(DRAWS.card.props);
    const noRun = { ...run, id: '' } as unknown as Rc3Run;
    const hook = renderHook(() => useRc3Sheets('proj1', noRun));
    await waitFor(() => expect(hook.result.current.rows.some((r) => r.id === 'C_MINA')).toBe(true));
    await act(() => hook.result.current.draw(hook.result.current.rows.find((r) => r.id === 'C_MINA')!));
    expect(only({ requests: requests() }, LOOKS)).toHaveLength(0);
    expect(m.markPropSheetDrawPending.mock.calls[0][2].fromRecord).toEqual({
      schema: 'rc4.sheet_from_record.v1', source: null, fallback: 'page_no_run',
    });
  });

  it('a read that fails at the press draws as today, never from the copy the page read when it opened', async () => {
    let answers = 0;
    answer((url) => {
      if (url !== LOOKS) return undefined;
      answers += 1;
      return answers === 1 ? ok(approvedAnswer()) : fail(500, 'down');
    });
    const { out } = await runScenario(withSwitch(CONFIGS.plain, true), DRAWS.card);
    expect(out.prompts.sent).toContain(LOOK_TEXT); // the box had the look
    const [sent] = only(out, SUBMIT);
    expect(sent.body.prompt).not.toContain(LOOK_TEXT);
    expect(sent.body.prompt).toContain('ponytail');
    expect(out.pending[0][2].fromRecord).toEqual({ schema: 'rc4.sheet_from_record.v1', source: null, fallback: 'page_read_failed' });
  });

  it('an item is drawn as today even if the answer names it', async () => {
    const off = (await runScenario(CONFIGS.plain, DRAWS.item)).out;
    vi.clearAllMocks();
    answer((url) => (url === LOOKS ? ok(approvedAnswer({ I_SWORD: 'a silver sword.', C_MINA: LOOK_TEXT })) : undefined));
    const on = (await runScenario(withSwitch(CONFIGS.plain, true), DRAWS.item)).out;
    expect(only(on, SUBMIT)).toEqual(only(off, SUBMIT));
    expect(on.prompts).toEqual(off.prompts);
  });

  it('the box never shows the looks of another run while the new run\'s read is pending', async () => {
    rc3Config.value = withSwitch(CONFIGS.plain, true);
    m.getProps.mockResolvedValue(DRAWS.card.props);
    answer((url) => {
      if (url === LOOKS) return ok(approvedAnswer());
      if (url.startsWith('/api/rc4-sheet-looks?')) return new Promise(() => {}); // the other run's read never ends
      return undefined;
    });
    const hook = renderHook(({ r }) => useRc3Sheets('proj1', r), { initialProps: { r: run } });
    const mina = () => hook.result.current.rows.find((r) => r.id === 'C_MINA')!;
    await waitFor(() => expect(hook.result.current.rows.some((r) => r.id === 'C_MINA')).toBe(true));
    await waitFor(() => expect(hook.result.current.defaultPrompt(mina())).toContain(LOOK_TEXT));
    hook.rerender({ r: { ...run, id: 'run2' } as unknown as Rc3Run });
    expect(hook.result.current.defaultPrompt(mina())).not.toContain(LOOK_TEXT);
    expect(hook.result.current.defaultPrompt(mina())).toContain('ponytail');
  });

  it('the step offers the record look of a row only with the switch on (C12-R-M3: the card reads it)', async () => {
    answer((url) => (url === LOOKS ? ok(approvedAnswer()) : undefined));
    for (const on of [false, true]) {
      rc3Config.value = withSwitch(CONFIGS.plain, on);
      m.getProps.mockResolvedValue(DRAWS.card.props);
      const hook = renderHook(() => useRc3Sheets('proj1', run));
      await waitFor(() => expect(hook.result.current.rows.some((r) => r.id === 'C_MINA')).toBe(true));
      expect('recordLook' in hook.result.current).toBe(on);
      if (on) {
        const mina = () => hook.result.current.rows.find((r) => r.id === 'C_MINA')!;
        await waitFor(() => expect(hook.result.current.recordLook!(mina())?.text).toBe(LOOK_TEXT));
        const item = { ...mina(), kind: 'item' as const };
        expect(hook.result.current.recordLook!(item)).toBeNull();
      }
      hook.unmount();
    }
  });

  it('the switch off never reads the looks, even with an answer waiting', async () => {
    answer((url) => (url === LOOKS ? ok(approvedAnswer()) : undefined));
    const { out } = await runScenario(CONFIGS.assets, DRAWS.card);
    expect(only(out, LOOKS)).toHaveLength(0);
    expect(only(out, SUBMIT)[0].body.prompt).toContain('ponytail');
  });
});
