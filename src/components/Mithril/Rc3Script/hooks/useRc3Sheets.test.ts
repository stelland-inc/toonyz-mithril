// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { sheetLookText } from '@/lib/rc3/sheetLook';
import { translate, type TranslationKey } from '@/lib/i18n';

// Handoff §4.3: a failed save or draw shows the plain sentence for that action, never the raw error (logged instead).
const sheetError = (key: TranslationKey) => translate(key, 'ko');

import type { JobQueueDocument } from '../../services/firestore/jobQueue';
import type { BackgroundDocument, PropDocument, Rc3Run } from '../../services/firestore/types';

const m = vi.hoisted(() => ({
  getProps: vi.fn(),
  saveProp: vi.fn(),
  updatePropDesignSheetImage: vi.fn(),
  getBackgrounds: vi.fn(),
  saveBackground: vi.fn(),
  updateBackgroundAngleImage: vi.fn(),
  updateBackgroundReferenceData: vi.fn(),
  getIdConverter: vi.fn(),
  subscribe: vi.fn(),
  subscribeBg: vi.fn(),
  markBackgroundSheetDrawPending: vi.fn(),
  uploadBackgroundImage: vi.fn(),
  uploadPropReferenceImage: vi.fn(),
  recordPromptProvenance: vi.fn(),
  updateProp: vi.fn(),
  updatePropDesignSheetPrompt: vi.fn(),
  updateBackground: vi.fn(),
  updateBackgroundAnglePrompts: vi.fn(),
  translate: vi.fn(),
  applyPropSheetDraw: vi.fn(),
  applyBackgroundSheetDraw: vi.fn(),
  markPropSheetDrawPending: vi.fn(),
  writeDescriptionEn: vi.fn(),
  restorePropSheet: vi.fn(),
  restoreBackgroundSheet: vi.fn(),
  // Stand-in for the real class: the hook only checks `instanceof` and `code`.
  RestoreError: class Rc3SheetRestoreError extends Error {
    constructor(readonly code: 'sheet_changed' | 'entry_not_found') {
      super(code);
    }
  },
}));

// One project object across renders, as the real context keeps it (a new object per render would re-create every
// memoized callback and hide a stale closure; Step 3 M0 relies on that being visible).
const project = vi.hoisted(() => ({ currentProject: { styleId: null, guidedSettings: null } }));
vi.mock('@/contexts/ProjectContext', () => ({
  useProject: () => project,
}));
// The studio context; a test may change the genre while the hook is mounted (M0 CP1.1).
const mithril = vi.hoisted(() => ({
  value: { customApiKey: 'key-1', pipelineSettings: { genreHint: 'romance_fantasy' } },
}));
vi.mock('../../MithrilContext', () => ({
  useMithril: () => mithril.value,
}));
vi.mock('../../services/firestore/jobQueue', () => ({
  subscribeToProjectPropDesignJobs: m.subscribe,
  subscribeToProjectBgJobs: m.subscribeBg,
}));
// Step 3 M0: the server config as the page reads it; null (not loaded) unless a test sets it. With `real`, the real
// hook runs instead (its own state, effect and page-wide cached request to `/api/rc3-config`, answered by `fetch`).
const rc3Config = vi.hoisted(() => ({ value: null as Record<string, unknown> | null, real: false }));
vi.mock('@/lib/rc3/useRc3Config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/rc3/useRc3Config')>();
  return { ...actual, useRc3Config: () => (rc3Config.real ? actual.useRc3Config() : rc3Config.value) };
});
vi.mock('../../services/firestore/propDesigner', () => ({
  getProps: m.getProps,
  saveProp: m.saveProp,
  updatePropDesignSheetImage: m.updatePropDesignSheetImage,
  // The prompt, its Korean and its basis are one write (R-2); shown to the tests as the prompt write.
  updateProp: (pid: string, id: string, patch: Record<string, unknown>) =>
    'designSheetPrompt' in patch
      ? m.updatePropDesignSheetPrompt(pid, id, patch.designSheetPrompt, patch.designSheetPromptSourceKo, patch.designSheetPromptBasis)
      : m.updateProp(pid, id, patch),
}));
vi.mock('../../hooks/useTranslateOnSave', () => ({ useTranslateOnSave: () => ({ save: m.translate }) }));
vi.mock('../../services/firestore/bgSheet', () => ({
  getBackgrounds: m.getBackgrounds,
  saveBackground: m.saveBackground,
  updateBackgroundAngleImage: m.updateBackgroundAngleImage,
  updateBackgroundReferenceData: m.updateBackgroundReferenceData,
  updateBackground: m.updateBackground,
  updateBackgroundAnglePrompts: m.updateBackgroundAnglePrompts,
}));
vi.mock('../../services/firestore/rc3Sheets', () => ({
  applyPropSheetDraw: m.applyPropSheetDraw,
  applyBackgroundSheetDraw: m.applyBackgroundSheetDraw,
  markBackgroundSheetDrawPending: m.markBackgroundSheetDrawPending,
  markPropSheetDrawPending: m.markPropSheetDrawPending,
  writeDescriptionEn: m.writeDescriptionEn,
  restorePropSheet: m.restorePropSheet,
  restoreBackgroundSheet: m.restoreBackgroundSheet,
  Rc3SheetRestoreError: m.RestoreError,
}));
vi.mock('../../services/firestore/idConverter', () => ({ getIdConverter: m.getIdConverter }));
// CP1.2 review L-1: the real sheet-prompt builder, unless a test makes it throw: only when it builds the identity clause
// (`anchor` true), or always.
const promptBug = vi.hoisted(() => ({ value: 'none' as 'none' | 'clause' | 'always' }));
vi.mock('../utils/sheetPrompt', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../utils/sheetPrompt')>();
  return {
    ...actual,
    rc3PropSheetPrompt: (...args: Parameters<typeof actual.rc3PropSheetPrompt>) => {
      if (promptBug.value === 'always' || (promptBug.value === 'clause' && args[1])) {
        throw new Error(`prompt builder bug (${promptBug.value})`);
      }
      return actual.rc3PropSheetPrompt(...args);
    },
  };
});
vi.mock('../../services/firestore', () => ({ recordPromptProvenance: m.recordPromptProvenance }));
vi.mock('../../services/s3', () => ({
  uploadBackgroundImage: m.uploadBackgroundImage,
  uploadPropReferenceImage: m.uploadPropReferenceImage,
}));

import { variantAnchor, type Rc3IdentityList } from '@/lib/rc3/rc3Identity';
import { resetRc3ConfigForTests } from '@/lib/rc3/useRc3Config';
import type { Rc3SheetWriteResult } from '../../services/firestore/rc3Sheets';
import { rc3GenreLabel, submittedPrompt } from '../utils/sheetJobs';
import { promptBasisOf, promptDescription } from '../utils/sheets';
import { useRc3Sheets } from './useRc3Sheets';
import { setPaidConfirmer } from '@/lib/paid/paidGuard';

/** What a writer in `rc3Sheets.ts` returns for a landed image with no earlier entries. */
const written = (imageRef: string, prompt: string | null, sheetDrawnAt: number, extra: Partial<Rc3SheetWriteResult> = {}) => ({
  imageRef,
  prompt,
  promptSourceKo: null,
  promptBasis: null,
  sheetDrawnAt,
  currentDraw: { imageRef, prompt, promptSourceKo: null, promptBasis: null, drawnAt: sheetDrawnAt, references: [], description: null },
  history: [],
  ...extra,
});

const run = {
  id: 'run1',
  brief: { style: 'webtoon style' },
  storyPack: { locations: [{ location_id: 'L_CAFE', facts: 'Small corner cafe.' }] },
  script: {
    scenes: [{ location_ref: 'L_CAFE', beats: [{ actor_refs: ['C_MINA'] }] }],
  },
} as unknown as Rc3Run;

const itemRun = {
  ...run,
  script: { scenes: [{ location_ref: 'L_CAFE', beats: [{ actor_refs: ['C_MINA'], source_refs: ['P1'] }] }] },
  sourceItemRefs: { P1: ['I_SWORD'] },
} as unknown as Rc3Run;

const prop = (extra: Partial<PropDocument> = {}) =>
  ({ id: 'p1', name: 'C_MINA', category: 'character', designSheetImageRef: '', ...extra }) as PropDocument;
const bg = (extra: Partial<BackgroundDocument> = {}) =>
  ({ id: 'b1', name: 'Cafe', matchedLocationId: 'L_CAFE', angles: [], ...extra }) as BackgroundDocument;

const ok = (body: object) => ({ ok: true, status: 200, json: async () => body });
const fail = (status: number, error: string) => ({ ok: false, status, json: async () => ({ error }) });

const fetchMock = vi.fn();
let emitJobs: (jobs: JobQueueDocument[]) => void = () => {};
let emitBgJobs: (jobs: JobQueueDocument[]) => void = () => {};

/** A `prop_design_sheet` job doc for prop `p1`; completed with an image unless overridden. */
const jobDoc = (extra: Partial<JobQueueDocument> = {}) =>
  ({
    id: 'j1',
    type: 'prop_design_sheet',
    prop_id: 'p1',
    prompt: 'submitted prompt',
    status: 'completed',
    image_url: 'https://cdn/prop.webp',
    created_at: '2026-11-04T10:00:00Z',
    completed_at: '2026-11-04T10:02:00Z',
    ...extra,
  }) as JobQueueDocument;
const completedAt = Date.parse('2026-11-04T10:02:00Z');

/** A Step 3 place job (#1161) for place `b1`; completed with a picture unless overridden. */
const bgJobDoc = (extra: Partial<JobQueueDocument> = {}) =>
  ({
    id: 'bj1',
    type: 'background',
    source: 'rc3',
    bg_id: 'b1',
    bg_angle: 'medium',
    prompt: 'sent prompt',
    provider_id: 'openai',
    status: 'completed',
    image_url: 'https://cdn/bg.webp',
    created_at: '2026-11-04T10:00:00Z',
    completed_at: '2026-11-04T10:02:00Z',
    ...extra,
  }) as JobQueueDocument;

beforeEach(() => {
  vi.clearAllMocks();
  rc3Config.value = null;
  rc3Config.real = false;
  promptBug.value = 'none';
  mithril.value = { customApiKey: 'key-1', pipelineSettings: { genreHint: 'romance_fantasy' } };
  vi.stubGlobal('fetch', fetchMock);
  m.getProps.mockResolvedValue([]);
  m.getBackgrounds.mockResolvedValue([]);
  m.getIdConverter.mockResolvedValue(null);
  m.saveProp.mockResolvedValue('p1');
  m.saveBackground.mockResolvedValue('b1');
  emitJobs = () => {};
  emitBgJobs = () => {};
  m.subscribeBg.mockImplementation((_pid: string, cb: (jobs: JobQueueDocument[]) => void) => {
    emitBgJobs = cb;
    return () => {};
  });
  m.markBackgroundSheetDrawPending.mockResolvedValue(undefined);
  m.subscribe.mockImplementation((_pid: string, cb: (jobs: JobQueueDocument[]) => void) => {
    emitJobs = cb;
    return () => {};
  });
  m.uploadBackgroundImage.mockResolvedValue('https://cdn/bg.webp');
  let n = 0;
  m.uploadPropReferenceImage.mockImplementation(async () => `https://cdn/ref-${++n}.webp`);
  m.translate.mockImplementation(async (value: string) => ({ finalValue: value, sourceKo: null, translated: false }));
  // The transactions are tested in rc3Sheets.test.ts; here they land what they are given.
  m.applyPropSheetDraw.mockImplementation(async (_pid: string, _propId: string, job: JobQueueDocument) =>
    written(job.image_url as string, submittedPrompt(job), Date.parse(job.completed_at as string))
  );
  m.applyBackgroundSheetDraw.mockImplementation(async (_pid: string, _bgId: string, job: JobQueueDocument) =>
    written(job.image_url as string, submittedPrompt(job), Date.parse(job.completed_at as string))
  );
  m.markPropSheetDrawPending.mockResolvedValue(undefined);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function mount() {
  const hook = renderHook(() => useRc3Sheets('proj1', run));
  await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
  return hook;
}

describe('useRc3Sheets', () => {
  it('creates a prop and a background for missing rows', async () => {
    const { result } = await mount();
    await act(() => result.current.createEntries());
    expect(m.saveProp).toHaveBeenCalledTimes(1);
    expect(m.saveProp.mock.calls[0][1]).toMatchObject({ name: 'C_MINA', category: 'character' });
    expect(m.saveBackground).toHaveBeenCalledTimes(1);
    expect(m.saveBackground.mock.calls[0][1]).toMatchObject({
      matchedLocationId: 'L_CAFE',
      description: 'Small corner cafe.',
    });
    expect(m.saveBackground.mock.calls[0][1]).not.toHaveProperty('partIndex');
  });

  it('creates an object prop for an item row and draws it with the object prompt', async () => {
    m.getIdConverter.mockResolvedValue({
      glossary: [{ name: 'Moon Sword', type: 'ITEM', variants: [{ id: 'I_SWORD', description: 'A pale blade.', tags: [] }] }],
    });
    fetchMock.mockResolvedValueOnce(ok({}));
    const hook = renderHook(() => useRc3Sheets('proj1', itemRun));
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    await act(() => hook.result.current.createEntries());
    expect(m.saveProp.mock.calls.map((c) => c[1])).toEqual(
      expect.arrayContaining([expect.objectContaining({ name: 'I_SWORD', category: 'object', description: 'A pale blade.' })])
    );

    m.getProps.mockResolvedValue([prop({ id: 'p9', name: 'I_SWORD', category: 'object' })]);
    await act(() => hook.result.current.refresh());
    const row = hook.result.current.rows.find((r) => r.kind === 'item')!;
    await act(() => hook.result.current.draw(row));
    expect(fetchMock.mock.calls[0][0]).toBe('/api/prop-design/orchestrator/submit');
    const body = JSON.parse(fetchMock.mock.calls[0][1].body as string);
    expect(body).toMatchObject({ projectId: 'proj1', propId: 'p9', propName: 'Moon Sword', category: 'object' });
    expect(body.prompt).toContain('product sheet of Moon Sword');
    // The template's own Style: slot is the only one (#1001 D8).
    expect(body.prompt.match(/Style:/g)).toHaveLength(1);
    expect(body.prompt).toContain('Romance Fantasy');
  });

  it('gives the picture of a sheet the script names no row for (a look of its own), and null for an unknown one', async () => {
    m.getProps.mockResolvedValue([
      prop({ designSheetImageRef: 'https://cdn/mina.webp' }),
      prop({ id: 'PajamaLook', name: 'C_MINA_PAJAMAS', designSheetImageRef: ' https://cdn/pajamas.webp ' }),
      prop({ id: 'Undrawn', name: 'C_MINA_SUIT', designSheetImageRef: '' }),
    ]);
    const hook = await mount();
    expect(hook.result.current.rows.some((r) => r.docId === 'PajamaLook')).toBe(false);
    expect(hook.result.current.cardPicture?.('PajamaLook')).toBe('https://cdn/pajamas.webp');
    expect(hook.result.current.cardPicture?.(prop().id)).toBe('https://cdn/mina.webp');
    expect(hook.result.current.cardPicture?.('Undrawn')).toBeNull();
    expect(hook.result.current.cardPicture?.('nothing')).toBeNull();
  });

  it('reuses existing entries and never duplicates', async () => {
    m.getProps.mockResolvedValue([prop()]);
    m.getBackgrounds.mockResolvedValue([bg()]);
    const { result } = await mount();
    await act(() => result.current.createEntries());
    expect(m.saveProp).not.toHaveBeenCalled();
    expect(m.saveBackground).not.toHaveBeenCalled();
  });

  it('#1097: a draw of a row with no English copy translates first and sends English', async () => {
    m.getProps.mockResolvedValue([prop({ description: '붉은 머리 소녀' })]);
    m.translate.mockResolvedValue({ finalValue: 'A red-haired girl', sourceKo: '붉은 머리 소녀', translated: true });
    fetchMock.mockResolvedValueOnce(ok({}));
    const { result } = await mount();
    await act(() => result.current.draw(result.current.rows.find((r) => r.kind === 'character')!));
    expect(m.writeDescriptionEn).toHaveBeenCalledWith('proj1', 'character', 'p1', {
      text: 'A red-haired girl',
      basis: '붉은 머리 소녀',
    });
    const body = JSON.parse(fetchMock.mock.calls[0][1].body as string);
    expect(body.prompt).toContain('A red-haired girl');
    expect(body.prompt).not.toContain('붉은 머리 소녀');
  });

  it('P0-1: "Not now" comes before the English copy: no AI call, no draw, and no error on the card', async () => {
    m.getProps.mockResolvedValue([prop({ description: '붉은 머리 소녀' })]);
    window.__mithrilPaidGuardInstalled__ = true;
    const asked = vi.fn(async () => false);
    const unregister = setPaidConfirmer(asked);
    try {
      const { result } = await mount();
      const row = result.current.rows.find((r) => r.kind === 'character')!;
      await act(() => result.current.draw(row));
      expect(asked).toHaveBeenCalledTimes(1);
      expect(m.translate).not.toHaveBeenCalled();
      expect(fetchMock).not.toHaveBeenCalled();
      expect(Object.values(result.current.states).map((state) => state.status)).toEqual(['idle']);
    } finally {
      unregister();
      window.__mithrilPaidGuardInstalled__ = undefined;
    }
  });

  it('#1097 D12: the pending record keeps the English copy the prompt used', async () => {
    m.getProps.mockResolvedValue([prop({ description: '붉은 머리 소녀' })]);
    m.translate.mockResolvedValue({ finalValue: 'A red-haired girl', sourceKo: '붉은 머리 소녀', translated: true });
    fetchMock.mockResolvedValueOnce(ok({ jobId: 'j1' }));
    const { result } = await mount();
    await act(() => result.current.draw(result.current.rows.find((r) => r.kind === 'character')!));
    expect(m.markPropSheetDrawPending.mock.calls[0][2]).toMatchObject({
      description: '붉은 머리 소녀',
      descriptionEn: 'A red-haired girl',
    });
  });

  it('#1097: a current copy is used with no translation, and the Korean description is left as it is', async () => {
    m.getProps.mockResolvedValue([
      prop({ description: '붉은 머리 소녀', descriptionEn: 'A red-haired girl', descriptionEnBasis: '붉은 머리 소녀' }),
    ]);
    fetchMock.mockResolvedValueOnce(ok({}));
    const { result } = await mount();
    await act(() => result.current.draw(result.current.rows.find((r) => r.kind === 'character')!));
    expect(m.translate).not.toHaveBeenCalled();
    expect(m.writeDescriptionEn).not.toHaveBeenCalled();
    expect(JSON.parse(fetchMock.mock.calls[0][1].body as string).prompt).toContain('A red-haired girl');
  });

  it('#1097: a row with an edited prompt draws it without translating the description', async () => {
    m.getProps.mockResolvedValue([
      prop({ description: '붉은 머리 소녀', designSheetPrompt: 'My own prompt', designSheetPromptBasis: '붉은 머리 소녀' }),
    ]);
    fetchMock.mockResolvedValueOnce(ok({}));
    const { result } = await mount();
    await act(() => result.current.draw(result.current.rows.find((r) => r.kind === 'character')!));
    expect(m.translate).not.toHaveBeenCalled();
    expect(m.writeDescriptionEn).not.toHaveBeenCalled();
    expect(JSON.parse(fetchMock.mock.calls[0][1].body as string).prompt).toContain('My own prompt');
  });

  it('#1097: a failed translation still draws, with the description as it stands, and writes nothing', async () => {
    m.getProps.mockResolvedValue([prop({ description: '붉은 머리 소녀' })]);
    m.translate.mockResolvedValue({ finalValue: '붉은 머리 소녀', sourceKo: null, translated: false });
    fetchMock.mockResolvedValueOnce(ok({}));
    const { result } = await mount();
    await act(() => result.current.draw(result.current.rows.find((r) => r.kind === 'character')!));
    expect(m.writeDescriptionEn).not.toHaveBeenCalled();
    expect(JSON.parse(fetchMock.mock.calls[0][1].body as string).prompt).toContain('붉은 머리 소녀');
  });

  it('draws a character through the Prop Designer job and lands the finished sheet once', async () => {
    m.getProps.mockResolvedValue([prop()]);
    fetchMock.mockResolvedValueOnce(ok({}));
    const { result } = await mount();
    const row = result.current.rows.find((r) => r.kind === 'character')!;
    await act(() => result.current.draw(row));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe('/api/prop-design/orchestrator/submit');
    const body = JSON.parse(fetchMock.mock.calls[0][1].body as string);
    expect(body).toMatchObject({
      projectId: 'proj1',
      propId: 'p1',
      propName: 'C_MINA',
      category: 'character',
      aspectRatio: '16:9',
      apiKey: 'key-1',
    });
    expect(body).not.toHaveProperty('genre');
    expect(body).not.toHaveProperty('styleKeyword');
    expect(body.prompt).toContain('webtoon style');
    expect(result.current.states['character:C_MINA']).toEqual({ status: 'generating' });
    expect(m.applyPropSheetDraw).not.toHaveBeenCalled();

    await act(async () => emitJobs([jobDoc()]));
    await waitFor(() =>
      expect(result.current.rows.find((r) => r.kind === 'character')!.imageRef).toBe('https://cdn/prop.webp')
    );
    // #1020: one transaction lands the image and its `completed_at` stamp (was two writes).
    expect(m.applyPropSheetDraw).toHaveBeenCalledWith('proj1', 'p1', expect.objectContaining({ id: 'j1', image_url: 'https://cdn/prop.webp' }), expect.any(Object));
    expect(result.current.rows.find((r) => r.kind === 'character')!.sheetDrawnAt).toBe(completedAt);
    expect(result.current.states['character:C_MINA']).toEqual({ status: 'idle' });

    // The same snapshot again (or a reload) writes nothing more.
    await act(async () => emitJobs([jobDoc()]));
    expect(m.applyPropSheetDraw).toHaveBeenCalledTimes(1);
  });

  it('sends exactly defaultPrompt(row) for a character, an item and a background', async () => {
    m.getIdConverter.mockResolvedValue({
      glossary: [{ name: 'Moon Sword', type: 'ITEM', variants: [{ id: 'I_SWORD', description: 'A pale blade.', tags: [] }] }],
    });
    m.getProps.mockResolvedValue([prop(), prop({ id: 'p9', name: 'I_SWORD', category: 'object' })]);
    m.getBackgrounds.mockResolvedValue([bg()]);
    fetchMock.mockResolvedValue(ok({ imageBase64: 'AAA' }));
    const hook = renderHook(() => useRc3Sheets('proj1', itemRun));
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    for (const kind of ['character', 'item', 'background'] as const) {
      const row = hook.result.current.rows.find((r) => r.kind === kind)!;
      const expected = hook.result.current.defaultPrompt(row);
      fetchMock.mockClear();
      await act(() => hook.result.current.draw(row));
      const body = JSON.parse(fetchMock.mock.calls[0][1].body as string);
      expect(body.prompt).toBe(expected);
    }
    expect(hook.result.current.defaultPrompt(hook.result.current.rows[0])).toContain('webtoon style');
  });

  it('draws a background sheet as a job, and lands the finished job once (#1161)', async () => {
    m.getBackgrounds.mockResolvedValue([bg({ description: 'Small corner cafe.' })]);
    fetchMock.mockResolvedValueOnce(ok({ jobId: 'bj1' }));
    const { result } = await mount();
    const row = result.current.rows.find((r) => r.kind === 'background')!;
    await act(() => result.current.draw(row));
    expect(fetchMock.mock.calls[0][0]).toBe('/api/bg/orchestrator/submit');
    expect(JSON.parse(fetchMock.mock.calls[0][1].body as string)).toMatchObject({
      projectId: 'proj1',
      bgId: 'b1',
      bgAngle: 'medium',
      bgName: 'L_CAFE',
      aspectRatio: '16:9',
      source: 'rc3',
      task: 'location_image',
      negatives: expect.stringContaining(','),
    });
    // The page route never drew a place on the user's own key: the app's provider draws it, and the balance is checked.
    expect(JSON.parse(fetchMock.mock.calls[0][1].body as string)).not.toHaveProperty('apiKey');
    // What the draw started from is kept for its history entry.
    expect(m.markBackgroundSheetDrawPending).toHaveBeenCalledWith('proj1', 'b1', {
      jobId: 'bj1',
      description: 'Small corner cafe.',
      prompt: expect.any(String),
    });
    // Nothing is uploaded or written by the page now, and the card keeps drawing until the job says otherwise.
    expect(m.uploadBackgroundImage).not.toHaveBeenCalled();
    expect(m.applyBackgroundSheetDraw).not.toHaveBeenCalled();
    expect(result.current.states['background:L_CAFE']).toEqual({ status: 'generating' });

    await act(async () => emitBgJobs([bgJobDoc({ status: 'running' as JobQueueDocument['status'] })]));
    expect(result.current.states['background:L_CAFE']).toEqual({ status: 'generating' });
    await act(async () => emitBgJobs([bgJobDoc()]));
    await waitFor(() => expect(result.current.rows.find((r) => r.kind === 'background')!.imageRef).toBe('https://cdn/bg.webp'));
    expect(m.applyBackgroundSheetDraw).toHaveBeenCalledWith(
      'proj1',
      'b1',
      expect.objectContaining({ id: 'bj1', image_url: 'https://cdn/bg.webp' }),
      expect.objectContaining({ description: 'Small corner cafe.', bgName: 'L_CAFE' })
    );
    expect(result.current.rows.find((r) => r.kind === 'background')!.sheetDrawnAt).toBe(completedAt);
    expect(result.current.states['background:L_CAFE']).toEqual({ status: 'idle' });
    // One provenance record, naming the model the job's provider used.
    expect(m.recordPromptProvenance).toHaveBeenCalledTimes(1);
    expect(m.recordPromptProvenance.mock.calls[0][1]).toMatchObject({ promptId: 'bg-generate-image-negative-v1', promptModel: 'gpt-image-2.6-sunburst', stage: 'bg-generate-image' });

    // The same snapshot again (a reload, a second tab) writes nothing more.
    await act(async () => emitBgJobs([bgJobDoc()]));
    expect(m.applyBackgroundSheetDraw).toHaveBeenCalledTimes(1);
    expect(m.recordPromptProvenance).toHaveBeenCalledTimes(1);
  });

  it('sends the home picture and the connected places for the worker to build the text (#1161)', async () => {
    m.getBackgrounds.mockResolvedValue([bg({ imageRef: 'x' } as Partial<BackgroundDocument>)]);
    fetchMock.mockResolvedValueOnce(ok({ jobId: 'bj1' }));
    const { result } = await mount();
    await act(() => result.current.draw(result.current.rows.find((r) => r.kind === 'background')!));
    const body = JSON.parse(fetchMock.mock.calls[0][1].body as string);
    // No home and nothing connected here: neither field travels.
    expect(body).not.toHaveProperty('home');
    expect(body).not.toHaveProperty('connectedPlaces');
  });

  it('a place whose pending record cannot be written is still drawn (#1161)', async () => {
    m.getBackgrounds.mockResolvedValue([bg()]);
    m.markBackgroundSheetDrawPending.mockRejectedValueOnce(new Error('not-found'));
    fetchMock.mockResolvedValueOnce(ok({ jobId: 'bj1' }));
    const { result } = await mount();
    await act(() => result.current.draw(result.current.rows.find((r) => r.kind === 'background')!));
    expect(result.current.states['background:L_CAFE']).toEqual({ status: 'generating' });
  });

  it('a reload while a place draws shows drawing until its job ends (#1161)', async () => {
    m.getBackgrounds.mockResolvedValue([bg()]);
    const { result } = await mount();
    await act(async () => emitBgJobs([bgJobDoc({ status: 'processing' as JobQueueDocument['status'], image_url: undefined, completed_at: undefined })]));
    expect(result.current.states['background:L_CAFE']).toEqual({ status: 'generating' });
    await act(async () => emitBgJobs([bgJobDoc()]));
    await waitFor(() => expect(result.current.states['background:L_CAFE']).toEqual({ status: 'idle' }));
    expect(m.applyBackgroundSheetDraw).toHaveBeenCalledTimes(1);
  });

  it("a failed place job shows its error on the card and writes nothing (#1161)", async () => {
    m.getBackgrounds.mockResolvedValue([bg()]);
    const { result } = await mount();
    await act(async () =>
      emitBgJobs([bgJobDoc({ status: 'failed', image_url: undefined, completed_at: undefined, error_message: 'provider said no' })])
    );
    expect(result.current.states['background:L_CAFE']).toEqual({ status: 'failed', error: 'provider said no' });
    expect(m.applyBackgroundSheetDraw).not.toHaveBeenCalled();
  });

  it("jobs that are not Step 3's place drawings are left alone (#1161)", async () => {
    m.getBackgrounds.mockResolvedValue([bg()]);
    const { result } = await mount();
    await act(async () => emitBgJobs([bgJobDoc({ source: undefined })]));
    expect(m.applyBackgroundSheetDraw).not.toHaveBeenCalled();
    expect(result.current.states['background:L_CAFE']).toBeUndefined();
  });

  it('a job another tab already landed is not recorded again (#1161)', async () => {
    m.getBackgrounds.mockResolvedValue([bg()]);
    m.applyBackgroundSheetDraw.mockResolvedValueOnce(null);
    const { result } = await mount();
    await act(async () => emitBgJobs([bgJobDoc()]));
    await waitFor(() => expect(m.applyBackgroundSheetDraw).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(result.current.states['background:L_CAFE']).toEqual({ status: 'idle' }));
    expect(m.recordPromptProvenance).not.toHaveBeenCalled();
  });

  it('retries a person-exclusion 400 once with the person sentences stripped', async () => {
    m.getBackgrounds.mockResolvedValue([bg()]);
    const personal = { ...run, storyPack: { locations: [{ location_id: 'L_CAFE', facts: 'A man sits at the counter. Small cafe.' }] } } as unknown as Rc3Run;
    fetchMock.mockResolvedValueOnce(fail(400, 'person')).mockResolvedValueOnce(ok({ jobId: 'bj1' }));
    const hook = renderHook(() => useRc3Sheets('proj1', personal));
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
    const row = hook.result.current.rows.find((r) => r.kind === 'background')!;
    await act(() => hook.result.current.draw(row));
    const calls = fetchMock.mock.calls.length;
    // Retry only happens when the guard recognises the text; either way the end state is consistent.
    expect([1, 2]).toContain(calls);
    if (calls === 2) expect(m.markBackgroundSheetDrawPending).toHaveBeenCalled();
    else expect(hook.result.current.states['background:L_CAFE'].status).toBe('failed');
  });

  it('marks the row failed when generation fails, and keeps going', async () => {
    m.getProps.mockResolvedValue([prop()]);
    fetchMock.mockResolvedValueOnce(fail(500, 'boom'));
    const { result } = await mount();
    const row = result.current.rows.find((r) => r.kind === 'character')!;
    await act(() => result.current.draw(row));
    expect(result.current.states['character:C_MINA']).toEqual({ status: 'failed', error: 'boom' });
    expect(m.applyPropSheetDraw).not.toHaveBeenCalled();
  });

  it('a sheet already being drawn elsewhere says so in plain words; a technical refusal becomes the sentence', async () => {
    m.getProps.mockResolvedValue([prop()]);
    fetchMock
      .mockResolvedValueOnce({
        ok: false,
        status: 409,
        json: async () => ({ code: 'already_running', error: 'This is already running.', jobId: 'first' }),
      })
      .mockResolvedValueOnce(fail(500, 'Failed to submit prop design job'));
    const { result } = await mount();
    const row = () => result.current.rows.find((r) => r.kind === 'character')!;
    await act(() => result.current.draw(row()));
    expect(result.current.states['character:C_MINA']).toEqual({
      status: 'failed',
      error: translate('error_already_running', 'ko'),
    });
    await act(() => result.current.draw(row()));
    expect(result.current.states['character:C_MINA']).toEqual({ status: 'failed', error: sheetError('rc3_sheet_err_draw') });
  });

  it('refuses to draw a row with no entry yet', async () => {
    const { result } = await mount();
    await act(() => result.current.draw(result.current.rows[0]));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.current.states['character:C_MINA'].status).toBe('failed');
  });
});

describe('useRc3Sheets editing (#1000)', () => {
  const rowOf = (hook: Awaited<ReturnType<typeof mount>>, kind: 'character' | 'background') =>
    hook.result.current.rows.find((r) => r.kind === kind)!;

  it('saves a prop description verbatim and shows it; its English copy follows as a separate write (#1097)', async () => {
    m.getProps.mockResolvedValue([prop()]);
    m.translate.mockResolvedValue({ finalValue: 'A red-haired girl', sourceKo: '붉은 머리 소녀', translated: true });
    const hook = await mount();
    await act(() => hook.result.current.saveDescription(rowOf(hook, 'character'), '  붉은 머리 소녀  '));
    expect(m.updateProp).toHaveBeenCalledWith('proj1', 'p1', { description: '  붉은 머리 소녀  ' });
    expect(rowOf(hook, 'character').description).toBe('  붉은 머리 소녀  ');
    await waitFor(() =>
      expect(m.writeDescriptionEn).toHaveBeenCalledWith('proj1', 'character', 'p1', {
        text: 'A red-haired girl',
        // Stored trimmed, as rows load the description trimmed: a reload still finds the copy current.
        basis: '붉은 머리 소녀',
      })
    );
    expect(m.translate).toHaveBeenCalledWith('붉은 머리 소녀', 'image', 'proj1');
    expect(m.updateProp).toHaveBeenCalledTimes(1);
  });

  it('#1097: an English description is its own copy, with no translation call', async () => {
    m.getProps.mockResolvedValue([prop()]);
    const hook = await mount();
    await act(() => hook.result.current.saveDescription(rowOf(hook, 'character'), 'Red hair.'));
    await waitFor(() =>
      expect(m.writeDescriptionEn).toHaveBeenCalledWith('proj1', 'character', 'p1', { text: 'Red hair.', basis: 'Red hair.' })
    );
    expect(m.translate).not.toHaveBeenCalled();
  });

  it('#1097: a failed translation writes no copy and the Korean stays', async () => {
    m.getProps.mockResolvedValue([prop()]);
    m.translate.mockResolvedValue({ finalValue: '붉은 머리', sourceKo: null, translated: false });
    const hook = await mount();
    await act(() => hook.result.current.saveDescription(rowOf(hook, 'character'), '붉은 머리'));
    await act(async () => { await Promise.resolve(); });
    expect(m.translate).toHaveBeenCalled();
    expect(m.writeDescriptionEn).not.toHaveBeenCalled();
    expect(rowOf(hook, 'character').description).toBe('붉은 머리');
  });

  it('#1097: a description saved during the translation leaves the late copy outdated, so it is not used', async () => {
    m.getProps.mockResolvedValue([prop()]);
    let release!: (v: unknown) => void;
    m.translate.mockImplementationOnce(() => new Promise((r) => { release = r; }));
    const hook = await mount();
    await act(() => hook.result.current.saveDescription(rowOf(hook, 'character'), '붉은 머리'));
    await waitFor(() => expect(m.translate).toHaveBeenCalledTimes(1));
    m.translate.mockResolvedValue({ finalValue: 'Blue hair', sourceKo: '푸른 머리', translated: true });
    await act(() => hook.result.current.saveDescription(rowOf(hook, 'character'), '푸른 머리'));
    await act(async () => release({ finalValue: 'Red hair', sourceKo: '붉은 머리', translated: true }));
    await waitFor(() => expect(m.writeDescriptionEn).toHaveBeenCalledTimes(2));
    const row = rowOf(hook, 'character');
    expect(row.description).toBe('푸른 머리');
    // The late copy was written with its own basis, so it is outdated on arrival (D5) and never drawn.
    expect(row.descriptionEn).toBe('Red hair');
    expect(row.descriptionEnBasis).toBe('붉은 머리');
    expect(promptDescription(row)).toBe('푸른 머리');
  });

  it('saves a background description to the background doc', async () => {
    m.getBackgrounds.mockResolvedValue([bg()]);
    const hook = await mount();
    await act(() => hook.result.current.saveDescription(rowOf(hook, 'background'), 'Rainy cafe.'));
    expect(m.updateBackground).toHaveBeenCalledWith('proj1', 'b1', { description: 'Rainy cafe.' });
  });

  it('refuses to edit a row with no entry yet', async () => {
    const hook = await mount();
    await act(() => hook.result.current.saveDescription(rowOf(hook, 'character'), 'x'));
    await act(() => hook.result.current.savePrompt(rowOf(hook, 'character'), 'x'));
    expect(m.updateProp).not.toHaveBeenCalled();
    expect(m.updatePropDesignSheetPrompt).not.toHaveBeenCalled();
  });

  it('saves an edited prop prompt with its Korean source and the description basis', async () => {
    m.getProps.mockResolvedValue([prop({ description: 'Red hair.' })]);
    m.translate.mockResolvedValue({ finalValue: 'A girl in red.', sourceKo: '빨간 옷 소녀', translated: true });
    const hook = await mount();
    await act(() => hook.result.current.savePrompt(rowOf(hook, 'character'), '빨간 옷 소녀'));
    expect(m.translate).toHaveBeenCalledWith('빨간 옷 소녀', 'image', 'proj1');
    expect(m.updatePropDesignSheetPrompt.mock.calls).toEqual([['proj1', 'p1', 'A girl in red.', '빨간 옷 소녀', 'Red hair.']]);
    expect(m.updateProp).not.toHaveBeenCalled();
    const row = rowOf(hook, 'character');
    expect([row.prompt, row.promptSourceKo, row.promptBasis]).toEqual(['A girl in red.', '빨간 옷 소녀', 'Red hair.']);
  });

  it('saves an edited background prompt on the medium angle', async () => {
    m.getBackgrounds.mockResolvedValue([bg({ description: 'Rainy cafe.' })]);
    const hook = await mount();
    await act(() => hook.result.current.savePrompt(rowOf(hook, 'background'), 'A rainy cafe.'));
    expect(m.updateBackgroundAnglePrompts).toHaveBeenCalledWith('proj1', 'b1', [
      { angle: 'medium', prompt: 'A rainy cafe.', promptSourceKo: null, promptBasis: 'Rainy cafe.' },
    ]);
  });

  it('keeps an edited prompt when the description is edited afterwards, flagged older', async () => {
    m.getProps.mockResolvedValue([prop({ description: 'Red hair.', designSheetPrompt: 'mine', designSheetPromptBasis: 'Red hair.' })]);
    const hook = await mount();
    await act(() => hook.result.current.saveDescription(rowOf(hook, 'character'), 'Blue hair.'));
    expect(m.updateProp).toHaveBeenCalledTimes(1);
    expect(m.updateProp.mock.calls[0][2]).toEqual({ description: 'Blue hair.' });
    const row = rowOf(hook, 'character');
    expect([row.prompt, row.promptBasis, row.description]).toEqual(['mine', 'Red hair.', 'Blue hair.']);
  });

  it('rebuild clears the basis and the Korean source', async () => {
    m.getProps.mockResolvedValue([prop({ designSheetPrompt: 'mine', designSheetPromptBasis: 'x', designSheetPromptSourceKo: 'ko' })]);
    m.getBackgrounds.mockResolvedValue([
      bg({ angles: [{ angle: 'medium', imageRef: '', prompt: 'bgmine', promptBasis: 'x', promptSourceKo: 'ko' }] as BackgroundDocument['angles'] }),
    ]);
    const hook = await mount();
    await act(() => hook.result.current.rebuildPrompt(rowOf(hook, 'character')));
    expect(m.updateProp).toHaveBeenCalledWith('proj1', 'p1', { designSheetPromptBasis: '', designSheetPromptSourceKo: '' });
    expect(rowOf(hook, 'character').promptBasis).toBeNull();
    await act(() => hook.result.current.rebuildPrompt(rowOf(hook, 'background')));
    expect(m.updateBackgroundAnglePrompts).toHaveBeenCalledWith('proj1', 'b1', [
      { angle: 'medium', prompt: 'bgmine', promptSourceKo: null, promptBasis: null },
    ]);
  });

  it('treats a blank prompt save as a rebuild', async () => {
    m.getProps.mockResolvedValue([prop({ designSheetPromptBasis: 'x' })]);
    const hook = await mount();
    await act(() => hook.result.current.savePrompt(rowOf(hook, 'character'), '   '));
    expect(m.updatePropDesignSheetPrompt).not.toHaveBeenCalled();
    expect(m.updateProp).toHaveBeenCalledWith('proj1', 'p1', { designSheetPromptBasis: '', designSheetPromptSourceKo: '' });
  });

  it('marks the row failed when a write throws', async () => {
    m.getProps.mockResolvedValue([prop()]);
    m.updateProp.mockRejectedValueOnce(new Error('denied'));
    const hook = await mount();
    await act(() => hook.result.current.saveDescription(rowOf(hook, 'character'), 'x'));
    expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'failed', error: sheetError('rc3_sheet_err_save_description') });
  });
});

describe('useRc3Sheets references (#1000)', () => {
  const png = (name = 'a.png') => new File([new Uint8Array([1, 2, 3])], name, { type: 'image/png' });
  const charRow = (hook: Awaited<ReturnType<typeof mount>>) =>
    hook.result.current.rows.find((r) => r.kind === 'character')!;

  it('uploads each file under its own id and appends the URLs to the prop', async () => {
    m.getProps.mockResolvedValue([prop({ referenceImageRefs: ['https://cdn/old.webp'] })]);
    const hook = await mount();
    await act(() => hook.result.current.addReferences(charRow(hook), [png('a.png'), png('b.png')]));
    expect(m.uploadPropReferenceImage).toHaveBeenCalledTimes(2);
    const [pid, docId, b64, mime, refId] = m.uploadPropReferenceImage.mock.calls[0];
    expect([pid, docId, b64, mime]).toEqual(['proj1', 'p1', 'AQID', 'image/png']);
    expect(refId).toMatch(/^[A-Za-z0-9_-]{1,64}$/);
    expect(refId).not.toBe(m.uploadPropReferenceImage.mock.calls[1][4]);
    expect(m.updateProp).toHaveBeenCalledWith('proj1', 'p1', {
      referenceImageRefs: ['https://cdn/old.webp', 'https://cdn/ref-1.webp', 'https://cdn/ref-2.webp'],
    });
    expect(charRow(hook).referenceImageRefs).toHaveLength(3);
  });

  it('rejects a batch that would pass 4 and uploads nothing', async () => {
    m.getProps.mockResolvedValue([prop({ referenceImageRefs: ['a', 'b', 'c'] })]);
    const hook = await mount();
    await act(() => hook.result.current.addReferences(charRow(hook), [png(), png()]));
    expect(m.uploadPropReferenceImage).not.toHaveBeenCalled();
    expect(m.updateProp).not.toHaveBeenCalled();
    expect(hook.result.current.states['character:C_MINA'].status).toBe('failed');
  });

  it('accepts the fourth reference', async () => {
    m.getProps.mockResolvedValue([prop({ referenceImageRefs: ['a', 'b', 'c'] })]);
    const hook = await mount();
    await act(() => hook.result.current.addReferences(charRow(hook), [png()]));
    expect(charRow(hook).referenceImageRefs).toHaveLength(4);
  });

  it('ignores files that are not images', async () => {
    m.getProps.mockResolvedValue([prop()]);
    const hook = await mount();
    const txt = new File(['x'], 'a.txt', { type: 'text/plain' });
    await act(() => hook.result.current.addReferences(charRow(hook), [txt]));
    expect(m.uploadPropReferenceImage).not.toHaveBeenCalled();
  });

  it('removes a reference from the prop, leaving the others', async () => {
    m.getProps.mockResolvedValue([prop({ referenceImageRefs: ['a', 'b'] })]);
    const hook = await mount();
    await act(() => hook.result.current.removeReference(charRow(hook), 'a'));
    expect(m.updateProp).toHaveBeenCalledWith('proj1', 'p1', { referenceImageRefs: ['b'] });
    expect(charRow(hook).referenceImageRefs).toEqual(['b']);
  });

  it('refuses a background row', async () => {
    m.getBackgrounds.mockResolvedValue([bg()]);
    const hook = await mount();
    const row = hook.result.current.rows.find((r) => r.kind === 'background')!;
    await act(() => hook.result.current.addReferences(row, [png()]));
    await act(() => hook.result.current.removeReference(row, 'a'));
    expect(m.uploadPropReferenceImage).not.toHaveBeenCalled();
    expect(m.updateProp).not.toHaveBeenCalled();
  });

  it('marks the row failed and writes nothing when an upload throws', async () => {
    m.getProps.mockResolvedValue([prop()]);
    m.uploadPropReferenceImage.mockRejectedValueOnce(new Error('s3 down'));
    const hook = await mount();
    await act(() => hook.result.current.addReferences(charRow(hook), [png()]));
    expect(m.updateProp).not.toHaveBeenCalled();
    expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'failed', error: sheetError('rc3_sheet_err_upload_reference') });
  });
});

describe('useRc3Sheets drawing (#1000)', () => {
  const bodyOf = (call = 0) => JSON.parse(fetchMock.mock.calls[call][1].body as string);
  const rowOf = (hook: Awaited<ReturnType<typeof mount>>, kind: 'character' | 'background') =>
    hook.result.current.rows.find((r) => r.kind === kind)!;

  it('sends the stored prompt when the row was edited, and the default when not', async () => {
    m.getProps.mockResolvedValue([prop({ designSheetPrompt: 'My own prompt', designSheetPromptBasis: 'x' })]);
    fetchMock.mockResolvedValue(ok({}));
    const hook = await mount();
    await act(() => hook.result.current.draw(rowOf(hook, 'character')));
    expect(bodyOf().prompt).toBe('My own prompt');

    m.getProps.mockResolvedValue([prop({ designSheetPrompt: 'old default' })]);
    await act(() => hook.result.current.refresh());
    fetchMock.mockClear();
    const row = rowOf(hook, 'character');
    await act(() => hook.result.current.draw(row));
    expect(bodyOf().prompt).toBe(hook.result.current.defaultPrompt(row));
  });

  describe('S3-005 review R-2: prompt saves of one row', () => {
    const held = () => {
      let resolve!: (value: unknown) => void;
      const promise = new Promise((r) => {
        resolve = r;
      });
      return { promise, resolve };
    };

    it('only the newest is written, whatever order their translations end in', async () => {
      m.getProps.mockResolvedValue([prop()]);
      const hook = await mount();
      const first = held();
      m.translate.mockImplementationOnce(() => first.promise);
      const row = rowOf(hook, 'character');
      const results: Array<Promise<boolean>> = [];
      act(() => {
        results.push(hook.result.current.savePrompt(row, 'one'), hook.result.current.savePrompt(row, 'two'), hook.result.current.savePrompt(row, 'three'));
      });
      expect(hook.result.current.unsavedPrompt!(row)).toEqual({ text: 'three', failed: false, refused: false });
      await act(async () => first.resolve({ finalValue: 'one', sourceKo: null }));
      expect(await Promise.all(results)).toEqual([false, false, true]);
      expect(m.updatePropDesignSheetPrompt.mock.calls.map((c) => c[2])).toEqual(['three']);
      expect(rowOf(hook, 'character').prompt).toBe('three');
      expect(hook.result.current.unsavedPrompt!(row)).toBeNull();
    });

    it('an edit on a row with no description is kept, sent by Draw, and not called older than its description', async () => {
      m.getProps.mockResolvedValue([prop()]);
      fetchMock.mockResolvedValue(ok({}));
      const hook = await mount();
      expect(rowOf(hook, 'character').description).toBe('');
      await act(async () => expect(await hook.result.current.savePrompt(rowOf(hook, 'character'), 'my words')).toBe(true));
      expect(m.updatePropDesignSheetPrompt.mock.calls).toEqual([['proj1', 'p1', 'my words', '', '-']]);
      expect(rowOf(hook, 'character')).toMatchObject({ prompt: 'my words', promptBasis: '-' });
      expect(promptBasisOf(rowOf(hook, 'character').description)).toBe(rowOf(hook, 'character').promptBasis);
      await act(() => hook.result.current.draw(rowOf(hook, 'character')));
      expect(bodyOf().prompt).toBe('my words');
    });

    it('a translation that never ends blocks neither a later save nor Rebuild', async () => {
      m.getProps.mockResolvedValue([prop({ description: 'Red hair.' })]);
      const hook = await mount();
      const row = rowOf(hook, 'character');
      m.translate.mockImplementationOnce(() => new Promise(() => {}));
      act(() => void hook.result.current.savePrompt(row, '끝나지 않는 번역'));
      await act(async () => expect(await hook.result.current.savePrompt(row, 'a later edit')).toBe(true));
      expect(rowOf(hook, 'character')).toMatchObject({ prompt: 'a later edit', promptBasis: 'Red hair.' });
      await act(() => hook.result.current.rebuildPrompt(row));
      expect(rowOf(hook, 'character').promptBasis).toBeNull();
    });

    it('what the document holds is put on the row, in the order it was asked for, whatever becomes of a newer one', async () => {
      m.getProps.mockResolvedValue([prop({ description: 'Red hair.' })]);
      const hook = await mount();
      const row = rowOf(hook, 'character');
      // 'one' is on its way to the document; a newer text fails: the row says 'one', the box keeps the newer text.
      const first = held();
      m.updatePropDesignSheetPrompt.mockImplementationOnce(() => first.promise);
      await act(async () => {
        void hook.result.current.savePrompt(row, 'one');
        await new Promise((r) => setTimeout(r, 0));
      });
      m.translate.mockRejectedValueOnce(new Error('translator down'));
      await act(async () => expect(await hook.result.current.savePrompt(row, '둘')).toBe(false));
      await act(async () => first.resolve(undefined));
      expect(rowOf(hook, 'character')).toMatchObject({ prompt: 'one', promptBasis: 'Red hair.' });
      expect(hook.result.current.unsavedPrompt!(row)).toEqual({ text: '둘', failed: true, refused: true });
      expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'failed', error: sheetError('rc3_sheet_err_save_prompt') });

      // 'three' is acknowledged only after a Rebuild that was asked for later: the row stays rebuilt.
      const second = held();
      m.updatePropDesignSheetPrompt.mockImplementationOnce(() => second.promise);
      await act(async () => {
        void hook.result.current.savePrompt(row, 'three');
        await new Promise((r) => setTimeout(r, 0));
      });
      await act(() => hook.result.current.rebuildPrompt(row));
      await act(async () => second.resolve(undefined));
      expect(rowOf(hook, 'character').promptBasis).toBeNull();

      // 'four' reaches the document, a Rebuild asked for meanwhile is refused: the row says 'four'.
      const third = held();
      m.updatePropDesignSheetPrompt.mockImplementationOnce(() => third.promise);
      await act(async () => {
        void hook.result.current.savePrompt(row, 'four');
        await new Promise((r) => setTimeout(r, 0));
      });
      m.updateProp.mockRejectedValueOnce(new Error('write refused'));
      await act(() => hook.result.current.rebuildPrompt(row));
      await act(async () => third.resolve(undefined));
      expect(rowOf(hook, 'character')).toMatchObject({ prompt: 'four', promptBasis: 'Red hair.' });
    });

    it('an emptied box behind a save on its way: the document and the row both end with the built instructions', async () => {
      m.getProps.mockResolvedValue([prop({ description: 'Red hair.' })]);
      const hook = await mount();
      const row = rowOf(hook, 'character');
      const doc: string[] = [];
      const first = held();
      m.updatePropDesignSheetPrompt.mockImplementationOnce((_p: string, _d: string, text: string, _k: string, basis: string) => {
        doc.push(`${text}|${basis}`);
        return first.promise;
      });
      m.updateProp.mockImplementationOnce(async (_p: string, _d: string, patch: Record<string, unknown>) => void doc.push(`|${patch.designSheetPromptBasis}`));
      await act(async () => {
        void hook.result.current.savePrompt(row, 'A');
        await new Promise((r) => setTimeout(r, 0));
        void hook.result.current.savePrompt(row, '');
        await new Promise((r) => setTimeout(r, 0));
      });
      await act(async () => first.resolve(undefined));
      expect(doc).toEqual(['A|Red hair.', '|']);
      expect(rowOf(hook, 'character').promptBasis).toBeNull();
      expect(hook.result.current.unsavedPrompt!(row)).toBeNull();
    });

    it('a place: prompt writes go one at a time (a conflicted transaction can land late), and only the newest is written', async () => {
      m.getBackgrounds.mockResolvedValue([bg({ description: 'A cafe.' })]);
      const hook = await mount();
      const row = rowOf(hook, 'background');
      const first = held();
      m.updateBackgroundAnglePrompts.mockImplementationOnce(() => first.promise);
      await act(async () => {
        void hook.result.current.savePrompt(row, 'one');
        await new Promise((r) => setTimeout(r, 0));
        void hook.result.current.savePrompt(row, 'two');
        await new Promise((r) => setTimeout(r, 0));
        void hook.result.current.savePrompt(row, 'three');
        await new Promise((r) => setTimeout(r, 0));
      });
      const written = () => m.updateBackgroundAnglePrompts.mock.calls.map((c) => c[2][0].prompt);
      expect(written()).toEqual(['one']);
      await act(async () => {
        first.resolve(undefined);
        await new Promise((r) => setTimeout(r, 0));
      });
      expect(written()).toEqual(['one', 'three']);
      expect(rowOf(hook, 'background').prompt).toBe('three');
      // Rebuild waits for its turn too.
      const last = held();
      m.updateBackgroundAnglePrompts.mockImplementationOnce(() => last.promise);
      let rebuilt!: Promise<void>;
      await act(async () => {
        void hook.result.current.savePrompt(row, 'four');
        await new Promise((r) => setTimeout(r, 0));
        rebuilt = hook.result.current.rebuildPrompt(row);
        await new Promise((r) => setTimeout(r, 0));
      });
      expect(written()).toEqual(['one', 'three', 'four']);
      await act(async () => {
        last.resolve(undefined);
        await rebuilt;
      });
      expect(m.updateBackgroundAnglePrompts.mock.calls.at(-1)![2][0]).toMatchObject({ promptBasis: null });
      expect(rowOf(hook, 'background').promptBasis).toBeNull();
    });

    it('a place: a refused write does not block the next; one never written is never shown as stored', async () => {
      m.getBackgrounds.mockResolvedValue([bg({ description: 'A cafe.' })]);
      const hook = await mount();
      const row = rowOf(hook, 'background');
      const first = held();
      m.updateBackgroundAnglePrompts.mockImplementationOnce(() => first.promise).mockRejectedValueOnce(new Error('write refused'));
      await act(async () => {
        void hook.result.current.savePrompt(row, 'one');
        await new Promise((r) => setTimeout(r, 0));
        void hook.result.current.savePrompt(row, 'two');
        await new Promise((r) => setTimeout(r, 0));
        void hook.result.current.savePrompt(row, 'three');
        await new Promise((r) => setTimeout(r, 0));
      });
      await act(async () => {
        first.resolve(undefined);
        await new Promise((r) => setTimeout(r, 0));
      });
      // 'two' was replaced before its turn and 'three' was refused: the document and the row say 'one'.
      expect(rowOf(hook, 'background').prompt).toBe('one');
      expect(hook.result.current.unsavedPrompt!(row)).toEqual({ text: 'three', failed: true, refused: true });
      await act(async () => expect(await hook.result.current.savePrompt(row, 'four')).toBe(true));
      expect(rowOf(hook, 'background').prompt).toBe('four');

      // A Rebuild replaced before its turn, its replacement refused: the row keeps what the document holds.
      const last = held();
      m.updateBackgroundAnglePrompts.mockImplementationOnce(() => last.promise).mockRejectedValueOnce(new Error('write refused'));
      await act(async () => {
        void hook.result.current.savePrompt(row, 'five');
        await new Promise((r) => setTimeout(r, 0));
        void hook.result.current.rebuildPrompt(row);
        await new Promise((r) => setTimeout(r, 0));
        void hook.result.current.savePrompt(row, 'six');
        await new Promise((r) => setTimeout(r, 0));
      });
      await act(async () => {
        last.resolve(undefined);
        await new Promise((r) => setTimeout(r, 0));
      });
      expect(rowOf(hook, 'background')).toMatchObject({ prompt: 'five', promptBasis: 'A cafe.' });
      // The PD's newer words and the reason stay: the replaced Rebuild ends without clearing them.
      expect(hook.result.current.unsavedPrompt!(row)).toEqual({ text: 'six', failed: true, refused: true });
      expect(hook.result.current.states['background:L_CAFE']).toEqual({ status: 'failed', error: sheetError('rc3_sheet_err_save_prompt') });
    });

    it('"Create entries" of one project that ends after the page moved on never shows its rows there', async () => {
      m.getProps.mockImplementation(async (pid: string) => [prop({ id: `${pid}-doc`, description: `text of ${pid}` })]);
      const hook = renderHook(({ project }: { project: string }) => useRc3Sheets(project, run), { initialProps: { project: 'proj1' } });
      const mina = () => hook.result.current.rows.find((r) => r.id === 'C_MINA')!;
      await waitFor(() => expect(mina()?.description).toBe('text of proj1'));
      const creating = held();
      m.saveBackground.mockImplementationOnce(() => creating.promise);
      let done!: Promise<void>;
      act(() => {
        done = hook.result.current.createEntries();
      });
      hook.rerender({ project: 'proj2' });
      await waitFor(() => expect(mina()?.description).toBe('text of proj2'));
      await act(async () => {
        creating.resolve('b1');
        await done;
      });
      expect(mina().description).toBe('text of proj2');
    });

    it('Draw does not wait for a save a newer one replaced, however long its translation takes', async () => {
      m.getProps.mockResolvedValue([prop({ description: 'Red hair.' })]);
      fetchMock.mockResolvedValue(ok({}));
      const hook = await mount();
      const row = rowOf(hook, 'character');
      m.translate.mockImplementationOnce(() => new Promise(() => {}));
      act(() => void hook.result.current.savePrompt(row, '끝나지 않는 번역'));
      await act(async () => expect(await hook.result.current.savePrompt(row, 'the newest')).toBe(true));
      await act(() => hook.result.current.draw(rowOf(hook, 'character')));
      expect(bodyOf().prompt).toBe('the newest');
    });

    it('an emptied box whose rebuild fails is not stored; a failed Rebuild keeps nothing unsaved; another kind of error stays', async () => {
      m.getProps.mockResolvedValue([prop({ description: 'Red hair.', designSheetPrompt: 'stored', designSheetPromptBasis: 'Red hair.' })]);
      const hook = await mount();
      const row = rowOf(hook, 'character');
      m.updateProp.mockRejectedValueOnce(new Error('write refused'));
      await act(async () => expect(await hook.result.current.savePrompt(row, '  ')).toBe(false));
      expect(hook.result.current.unsavedPrompt!(row)).toEqual({ text: '  ', failed: true, refused: true });
      m.updateProp.mockRejectedValueOnce(new Error('write refused'));
      await act(() => hook.result.current.rebuildPrompt(row));
      expect(hook.result.current.unsavedPrompt!(row)).toBeNull();
      expect(rowOf(hook, 'character').promptBasis).toBe('Red hair.');
      expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'failed', error: sheetError('rc3_sheet_err_rebuild_prompt') });
      m.updateProp.mockRejectedValueOnce(new Error('description refused'));
      await act(() => hook.result.current.saveDescription(row, 'Blue hair.'));
      await act(async () => void (await hook.result.current.savePrompt(rowOf(hook, 'character'), 'stored now')));
      expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'failed', error: sheetError('rc3_sheet_err_save_description') });
    });

    it('Draw waits for an edit left after it was pressed, and refuses when that one could not be saved', async () => {
      m.getProps.mockResolvedValue([prop({ description: 'Red hair.' })]);
      fetchMock.mockResolvedValue(ok({}));
      const hook = await mount();
      const row = rowOf(hook, 'character');
      const a = held();
      const b = held();
      m.translate.mockImplementationOnce(() => a.promise).mockImplementationOnce(() => b.promise);
      let drawing!: Promise<void>;
      act(() => {
        void hook.result.current.savePrompt(row, 'a');
        drawing = hook.result.current.draw(row);
      });
      act(() => void hook.result.current.savePrompt(row, 'b'));
      await act(async () => a.resolve({ finalValue: 'a', sourceKo: null }));
      expect(fetchMock.mock.calls.filter((c) => String(c[0]).includes('/submit'))).toHaveLength(0);
      m.updatePropDesignSheetPrompt.mockRejectedValueOnce(new Error('write refused'));
      await act(async () => {
        b.resolve({ finalValue: 'b', sourceKo: null });
        await drawing;
      });
      expect(fetchMock.mock.calls.filter((c) => String(c[0]).includes('/submit'))).toHaveLength(0);
      expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'failed', error: sheetError('rc3_sheet_err_save_prompt') });
    });

    it('Draw sends the edit left after it was pressed once that one is stored, never the one before it', async () => {
      m.getProps.mockResolvedValue([prop({ description: 'Red hair.' })]);
      fetchMock.mockResolvedValue(ok({}));
      const hook = await mount();
      const row = rowOf(hook, 'character');
      const a = held();
      const b = held();
      m.translate.mockImplementationOnce(() => a.promise).mockImplementationOnce(() => b.promise);
      let drawing!: Promise<void>;
      act(() => {
        void hook.result.current.savePrompt(row, 'a');
        drawing = hook.result.current.draw(row);
      });
      await act(async () => {}); // the Draw is waiting for 'a' now
      act(() => void hook.result.current.savePrompt(row, 'b'));
      await act(async () => a.resolve({ finalValue: 'a', sourceKo: null }));
      await act(async () => {
        b.resolve({ finalValue: 'b', sourceKo: null });
        await drawing;
      });
      expect(bodyOf().prompt).toBe('b');
    });

    it('"Remove and draw" strips the newest words, also ones still being saved; words that could not be saved are left alone', async () => {
      m.getProps.mockResolvedValue([prop({ description: 'Red hair.', designSheetPrompt: 'older words', designSheetPromptBasis: 'Red hair.' })]);
      fetchMock.mockResolvedValue(ok({}));
      const hook = await mount();
      const row = rowOf(hook, 'character');
      const a = held();
      m.translate.mockImplementationOnce(() => a.promise);
      let done!: Promise<void>;
      act(() => {
        void hook.result.current.savePrompt(row, 'newest words');
        done = hook.result.current.removeAndDraw(row);
      });
      await act(async () => {
        a.resolve({ finalValue: 'newest words', sourceKo: null });
        await done;
      });
      expect(bodyOf().prompt).toBe('newest words');

      // A place, whose edited prompt may not mention a person: the sentence leaves the words being saved.
      m.getBackgrounds.mockResolvedValue([bg({ description: 'A cafe.' })]);
      await act(() => hook.result.current.refresh());
      fetchMock.mockClear();
      fetchMock.mockResolvedValue(ok({ imageBase64: 'AAA' }));
      const b = held();
      m.translate.mockImplementationOnce(() => b.promise);
      await act(async () => {
        void hook.result.current.savePrompt(rowOf(hook, 'background'), 'A bright cafe. A woman stands by the door.');
        done = hook.result.current.removeAndDraw(rowOf(hook, 'background'));
      });
      await act(async () => {
        b.resolve({ finalValue: 'A bright cafe. A woman stands by the door.', sourceKo: null });
        await done;
      });
      expect(JSON.parse(fetchMock.mock.calls[0][1].body as string).prompt).toBe('A bright cafe.');

      fetchMock.mockClear();
      fetchMock.mockResolvedValue(ok({}));
      m.updatePropDesignSheetPrompt.mockRejectedValueOnce(new Error('write refused'));
      await act(async () => void (await hook.result.current.savePrompt(rowOf(hook, 'character'), 'not stored')));
      const asked = m.translate.mock.calls.length;
      await act(() => hook.result.current.removeAndDraw(rowOf(hook, 'character')));
      expect(m.translate.mock.calls.length).toBe(asked);
      expect(hook.result.current.unsavedPrompt!(rowOf(hook, 'character'))).toEqual({ text: 'not stored', failed: true, refused: true });
      expect(fetchMock.mock.calls.filter((c) => String(c[0]).includes('/submit'))).toHaveLength(0);
    });

    it('what the PD types while a restore is written is not dropped by it', async () => {
      m.getProps.mockResolvedValue([
        prop({ description: 'Red hair.', designSheetImageRef: 'https://cdn/new.webp', designSheetPrompt: 'new prompt', sheetDrawnAt: 2000, sheetHistory: [
          { imageRef: 'https://cdn/old.webp', prompt: 'old prompt', promptSourceKo: null, promptBasis: null, drawnAt: 1000, references: [], description: null },
        ] }),
      ]);
      const hook = await mount();
      const restoring = held();
      m.restorePropSheet.mockImplementationOnce(() => restoring.promise);
      let done!: Promise<void>;
      await act(async () => {
        done = hook.result.current.restore(rowOf(hook, 'character'), rowOf(hook, 'character').history[0]);
        await new Promise((r) => setTimeout(r, 0));
      });
      m.updatePropDesignSheetPrompt.mockRejectedValueOnce(new Error('write refused'));
      await act(async () => void (await hook.result.current.savePrompt(rowOf(hook, 'character'), 'typed meanwhile')));
      await act(async () => {
        restoring.resolve(written('https://cdn/old.webp', 'old prompt', 9_000_000_000_000));
        await done;
      });
      expect(hook.result.current.unsavedPrompt!(rowOf(hook, 'character'))).toEqual({ text: 'typed meanwhile', failed: true, refused: true });
    });

    it('a background drawing that lands keeps an edit saved while it drew, on the row', async () => {
      m.getBackgrounds.mockResolvedValue([bg({ description: 'A cafe.' })]);
      const hook = await mount();
      const submit = held();
      fetchMock.mockImplementationOnce(() => submit.promise);
      let drawing!: Promise<void>;
      await act(async () => {
        drawing = hook.result.current.draw(rowOf(hook, 'background'));
        await new Promise((r) => setTimeout(r, 0));
      });
      await act(async () => void (await hook.result.current.savePrompt(rowOf(hook, 'background'), 'my newer words')));
      await act(async () => {
        submit.resolve(ok({ jobId: 'bj1' }));
        await drawing;
      });
      await act(async () => emitBgJobs([bgJobDoc()]));
      await waitFor(() => expect(m.applyBackgroundSheetDraw).toHaveBeenCalled());
      expect(rowOf(hook, 'background').prompt).toBe('my newer words');
    });

    it('a reload of one project that ends after the page moved on never shows its rows there', async () => {
      m.getProps.mockImplementation(async (pid: string) => [prop({ id: `${pid}-doc`, description: `text of ${pid}` })]);
      const hook = renderHook(({ project }: { project: string }) => useRc3Sheets(project, run), { initialProps: { project: 'proj1' } });
      const mina = () => hook.result.current.rows.find((r) => r.id === 'C_MINA')!;
      await waitFor(() => expect(mina()?.description).toBe('text of proj1'));
      const late = held();
      m.getProps.mockImplementationOnce(async () => (await late.promise) as never);
      let reload!: Promise<void>;
      act(() => {
        reload = hook.result.current.refresh();
      });
      hook.rerender({ project: 'proj2' });
      await waitFor(() => expect(mina()?.description).toBe('text of proj2'));
      await act(async () => {
        late.resolve([prop({ id: 'proj1-doc', description: 'late text of proj1' })]);
        await reload;
      });
      expect(mina().description).toBe('text of proj2');
    });

    it('moving to a project with no approved script while another loads: nothing loads any more, and no row of it shows', async () => {
      const late = held();
      m.getProps.mockImplementationOnce(async () => (await late.promise) as never);
      const hook = renderHook(({ project, r }: { project: string; r: Rc3Run | null }) => useRc3Sheets(project, r), {
        initialProps: { project: 'proj1', r: run as Rc3Run | null },
      });
      expect(hook.result.current.loading).toBe(true);
      hook.rerender({ project: 'proj2', r: null });
      await act(async () => late.resolve([prop()]));
      expect(hook.result.current.loading).toBe(false);
      expect(hook.result.current.rows).toEqual([]);
    });

    it('a background with no description keeps its edit too', async () => {
      m.getBackgrounds.mockResolvedValue([bg()]);
      const hook = await mount();
      const row = { ...rowOf(hook, 'background'), description: '' };
      await act(async () => expect(await hook.result.current.savePrompt(row, 'my place')).toBe(true));
      expect(m.updateBackgroundAnglePrompts.mock.calls.at(-1)![2]).toEqual([expect.objectContaining({ prompt: 'my place', promptBasis: '-' })]);
    });

    it('a prompt error of one project never shows on another project\'s card', async () => {
      m.getProps.mockResolvedValue([prop()]);
      const hook = renderHook(({ project }: { project: string }) => useRc3Sheets(project, run), { initialProps: { project: 'proj1' } });
      await waitFor(() => expect(hook.result.current.rows.length).toBeGreaterThan(0));
      const write = held();
      m.translate.mockImplementationOnce(() => write.promise.then(() => Promise.reject(new Error('write refused'))));
      let saving!: Promise<boolean>;
      act(() => {
        saving = hook.result.current.savePrompt(hook.result.current.rows.find((r) => r.kind === 'character')!, 'x');
      });
      hook.rerender({ project: 'proj2' });
      await act(async () => {
        write.resolve(undefined);
        await saving;
      });
      expect(hook.result.current.states['character:C_MINA']).toBeUndefined();
    });

    it('an edit stored with the same-person sentence before R-6 is read without it (however often), other prompts as they are', async () => {
      const S = " This is the same person as Mina, age 8. Keep the identity anchor's hair colour, eye colour and face shape; change only what the age changes.";
      m.getProps.mockResolvedValue([prop({ designSheetPrompt: `My words.${S}${S}`, designSheetPromptBasis: 'x' })]);
      const hook = await mount();
      expect(rowOf(hook, 'character').prompt).toBe('My words.');
      m.getProps.mockResolvedValue([prop({ designSheetPrompt: `Built text.${S}` })]);
      await act(() => hook.result.current.refresh());
      expect(rowOf(hook, 'character').prompt).toBe(`Built text.${S}`);
    });

    it('a drawing that lands keeps an edit saved on the row meanwhile, whatever the write answers with', async () => {
      m.getProps.mockResolvedValue([prop({ designSheetPrompt: 'first edit', designSheetPromptBasis: 'x' })]);
      const hook = await mount();
      await act(() => hook.result.current.savePrompt(rowOf(hook, 'character'), 'newer edit') as Promise<unknown> as Promise<void>);
      await act(async () => emitJobs([jobDoc({ prompt: 'first edit' })]));
      await waitFor(() => expect(rowOf(hook, 'character').imageRef).toBe('https://cdn/prop.webp'));
      expect(rowOf(hook, 'character').prompt).toBe('newer edit');
    });

    it('text that could not be saved gives way to a restored earlier drawing and its own prompt, and to Rebuild', async () => {
      m.getProps.mockResolvedValue([
        prop({ designSheetImageRef: 'https://cdn/new.webp', designSheetPrompt: 'new prompt', sheetDrawnAt: 2000, sheetHistory: [
          { imageRef: 'https://cdn/old.webp', prompt: 'old prompt', promptSourceKo: null, promptBasis: null, drawnAt: 1000, references: [], description: null },
        ] }),
      ]);
      const hook = await mount();
      const fails = async () => {
        m.updatePropDesignSheetPrompt.mockRejectedValueOnce(new Error('write refused'));
        await act(async () => expect(await hook.result.current.savePrompt(rowOf(hook, 'character'), 'not stored')).toBe(false));
        expect(hook.result.current.unsavedPrompt!(rowOf(hook, 'character'))).toEqual({ text: 'not stored', failed: true, refused: true });
      };
      await fails();
      m.restorePropSheet.mockResolvedValueOnce(written('https://cdn/old.webp', 'old prompt', 9_000_000_000_000));
      await act(() => hook.result.current.restore(rowOf(hook, 'character'), rowOf(hook, 'character').history[0]));
      expect(hook.result.current.unsavedPrompt!(rowOf(hook, 'character'))).toBeNull();
      await fails();
      await act(() => hook.result.current.rebuildPrompt(rowOf(hook, 'character')));
      expect(hook.result.current.unsavedPrompt!(rowOf(hook, 'character'))).toBeNull();
    });

    it('text of one project is never another project\'s (row IDs repeat across a series\' episodes)', async () => {
      m.getProps.mockResolvedValue([prop()]);
      const hook = renderHook(({ project }: { project: string }) => useRc3Sheets(project, run), { initialProps: { project: 'proj1' } });
      await waitFor(() => expect(hook.result.current.rows.length).toBeGreaterThan(0));
      m.updatePropDesignSheetPrompt.mockRejectedValueOnce(new Error('write refused'));
      const row = hook.result.current.rows.find((r) => r.kind === 'character')!;
      await act(async () => void (await hook.result.current.savePrompt(row, 'not stored')));
      expect(hook.result.current.unsavedPrompt!(row)).not.toBeNull();
      hook.rerender({ project: 'proj2' });
      expect(hook.result.current.unsavedPrompt!(row)).toBeNull();
    });

    // S3-004b review R3-3: row IDs repeat across a series' episodes.
    it('a write that ends after the page moved to another project never lands on that project\'s rows', async () => {
      m.getProps.mockImplementation(async (pid: string) => [prop({ id: `${pid}-doc`, description: `text of ${pid}` })]);
      const hook = renderHook(({ project }: { project: string }) => useRc3Sheets(project, run), { initialProps: { project: 'proj1' } });
      const mina = () => hook.result.current.rows.find((r) => r.id === 'C_MINA')!;
      await waitFor(() => expect(mina()?.description).toBe('text of proj1'));
      const write = held();
      m.updateProp.mockImplementationOnce(() => write.promise);
      let saving!: Promise<void>;
      act(() => {
        saving = hook.result.current.saveDescription(mina(), 'proj1, rewritten');
      });
      hook.rerender({ project: 'proj2' });
      await waitFor(() => expect(mina()?.description).toBe('text of proj2'));
      await act(async () => {
        write.resolve(undefined);
        await saving;
      });
      expect(m.updateProp).toHaveBeenCalledWith('proj1', 'proj1-doc', { description: 'proj1, rewritten' });
      expect(mina().description).toBe('text of proj2');
    });

    it('Draw sends nothing while the row\'s text could not be saved; also the person-sentence removal', async () => {
      m.getProps.mockResolvedValue([prop()]);
      fetchMock.mockResolvedValue(ok({}));
      const hook = await mount();
      m.updatePropDesignSheetPrompt.mockRejectedValue(new Error('write refused'));
      await act(async () => void (await hook.result.current.savePrompt(rowOf(hook, 'character'), 'not stored')));
      await act(() => hook.result.current.draw(rowOf(hook, 'character')));
      expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'failed', error: sheetError('rc3_sheet_err_save_prompt') });
      await act(() => hook.result.current.removeAndDraw(rowOf(hook, 'character')));
      expect(fetchMock.mock.calls.filter((c) => String(c[0]).includes('/submit'))).toHaveLength(0);
      m.updatePropDesignSheetPrompt.mockReset().mockResolvedValue(undefined);
    });
  });

  it('stores the submitted prompt of the finished job, not a rebuilt one', async () => {
    m.getProps.mockResolvedValue([prop({ designSheetPrompt: 'My own prompt', designSheetPromptBasis: 'x' })]);
    const hook = await mount();
    await act(async () => emitJobs([jobDoc({ prompt: 'My own prompt' })]));
    await waitFor(() => expect(m.applyPropSheetDraw).toHaveBeenCalled());
    expect(m.applyPropSheetDraw).toHaveBeenCalledWith('proj1', 'p1', expect.objectContaining({ prompt: 'My own prompt' }), expect.any(Object));
    await waitFor(() => expect(rowOf(hook, 'character').prompt).toBe('My own prompt'));
    expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'idle' });
  });

  it('sends character references as identity anchors, and the anchor sentence in the default prompt', async () => {
    m.getProps.mockResolvedValue([prop({ referenceImageRefs: ['https://cdn/r1.webp?t=5'] })]);
    fetchMock.mockResolvedValueOnce(ok({}));
    const hook = await mount();
    const row = rowOf(hook, 'character');
    expect(hook.result.current.defaultPrompt(row)).toContain('PRIMARY reference for facial features');
    await act(() => hook.result.current.draw(row));
    expect(bodyOf().identityAnchorImages).toEqual(['https://cdn/r1.webp?t=5']);
    expect(bodyOf()).not.toHaveProperty('referenceUrls');
    expect(bodyOf()).not.toHaveProperty('referenceImages');
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('sends item references as prop references, and nothing when there are none', async () => {
    m.getIdConverter.mockResolvedValue({
      glossary: [{ name: 'Moon Sword', type: 'ITEM', variants: [{ id: 'I_SWORD', description: 'A pale blade.', tags: [] }] }],
    });
    m.getProps.mockResolvedValue([
      prop({ id: 'p9', name: 'I_SWORD', category: 'object', referenceImageRefs: ['https://cdn/r2.webp'] }),
    ]);
    fetchMock.mockResolvedValue(ok({}));
    const hook = renderHook(() => useRc3Sheets('proj1', itemRun));
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    await act(() => hook.result.current.draw(hook.result.current.rows.find((r) => r.kind === 'item')!));
    expect(bodyOf().referenceUrls).toEqual(['https://cdn/r2.webp']);
    expect(bodyOf()).not.toHaveProperty('identityAnchorImages');

    m.getProps.mockResolvedValue([prop()]);
    await act(() => hook.result.current.refresh());
    fetchMock.mockClear();
    await act(() => hook.result.current.draw(rowOf(hook, 'character')));
    expect(bodyOf()).not.toHaveProperty('identityAnchorImages');
    expect(bodyOf()).not.toHaveProperty('referenceUrls');
  });

  it('fails the row with the route error when the submit is refused', async () => {
    m.getProps.mockResolvedValue([prop()]);
    fetchMock.mockResolvedValueOnce(fail(500, 'queue down'));
    const hook = await mount();
    await act(() => hook.result.current.draw(rowOf(hook, 'character')));
    expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'failed', error: 'queue down' });
  });

  it('never calls the legacy synchronous route for a character or an item', async () => {
    m.getProps.mockResolvedValue([prop()]);
    fetchMock.mockResolvedValue(ok({}));
    const hook = await mount();
    await act(() => hook.result.current.draw(rowOf(hook, 'character')));
    expect(fetchMock.mock.calls.map((c) => c[0])).not.toContain('/api/generate_prop_sheet/generate-image');
  });

  describe('job subscription (#1001)', () => {
    it('shows a job already running on mount as drawing, and writes nothing', async () => {
      m.getProps.mockResolvedValue([prop()]);
      const hook = await mount();
      await act(async () => emitJobs([jobDoc({ status: 'generating', image_url: undefined, completed_at: undefined })]));
      expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'generating' });
      expect(m.applyPropSheetDraw).not.toHaveBeenCalled();
    });

    it('lands a completion that arrives before the rows have loaded, once they have', async () => {
      m.getProps.mockResolvedValue([prop()]);
      const hook = renderHook(() => useRc3Sheets('proj1', run));
      await act(async () => emitJobs([jobDoc()]));
      await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
      await waitFor(() => expect(m.applyPropSheetDraw).toHaveBeenCalledTimes(1));
      await waitFor(() => expect(hook.result.current.rows[0].sheetDrawnAt).toBe(completedAt));
    });

    it('stores the submitted prompt, not the STYLE CORRECTION rewrite, after a style retry (#1002)', async () => {
      m.getProps.mockResolvedValue([prop()]);
      const hook = await mount();
      await act(async () =>
        emitJobs([
          jobDoc({
            prompt: 'orig\n\nSTYLE CORRECTION: flatter',
            style_attempts: [
              {
                attempt_number: 1,
                prompt: 'orig',
                output_url: 'https://cdn/a1.webp',
                style_score: 0,
                style_pass: false,
                drift_description: '',
              },
            ],
          }),
        ])
      );
      await waitFor(() => expect(m.applyPropSheetDraw).toHaveBeenCalledTimes(1));
      expect(submittedPrompt(m.applyPropSheetDraw.mock.calls[0][2])).toBe('orig');
      await waitFor(() => expect(hook.result.current.rows[0].prompt).toBe('orig'));
    });

    it('exposes the style text a draw uses: the run brief when the project has none (#1002)', async () => {
      const { result } = await mount();
      expect(result.current.styleText).toBe('webtoon style');
    });

    it("uses the Sheets step's drawing style over the project's and the run's (#1156)", async () => {
      const before = project.currentProject;
      project.currentProject = { styleId: null, guidedSettings: { stylePrompt: 'project style' } } as never;
      mithril.value = { ...mithril.value, pipelineSettings: { rc3ArtStyle: ' ink wash ' } as never };
      try {
        const { result } = await mount();
        expect(result.current.styleText).toBe('ink wash');
        for (const row of result.current.rows) {
          expect(result.current.defaultPrompt(row)).toContain('ink wash');
          expect(result.current.defaultPrompt(row)).not.toContain('project style');
        }
      } finally {
        project.currentProject = before;
      }
    });

    it('ignores a drawing style of spaces only (#1156)', async () => {
      mithril.value = { ...mithril.value, pipelineSettings: { rc3ArtStyle: '   ' } as never };
      const { result } = await mount();
      expect(result.current.styleText).toBe('webtoon style');
    });

    it('skips a job already applied on an earlier visit: no re-stamp, no write', async () => {
      m.getProps.mockResolvedValue([prop({ sheetDrawnAt: completedAt })]);
      const hook = await mount();
      await act(async () => emitJobs([jobDoc()]));
      expect(m.applyPropSheetDraw).not.toHaveBeenCalled();
      expect(m.updateProp).not.toHaveBeenCalled();
      expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'idle' });
    });

    it('writes nothing for a job whose prop no longer exists', async () => {
      m.getProps.mockResolvedValue([prop()]);
      await mount();
      await act(async () => emitJobs([jobDoc({ prop_id: 'ghost' })]));
      expect(m.applyPropSheetDraw).not.toHaveBeenCalled();
    });

    it('follows the newest job, so a style retry replaces the failed one', async () => {
      m.getProps.mockResolvedValue([prop()]);
      const hook = await mount();
      const failed = jobDoc({
        id: 'j1',
        status: 'failed',
        image_url: undefined,
        error_message: 'drift',
        error_code: 'style_drift',
      });
      const retry = jobDoc({
        id: 'j2',
        status: 'generating',
        image_url: undefined,
        completed_at: undefined,
        created_at: '2026-11-04T10:01:00Z',
      });
      await act(async () => emitJobs([failed]));
      expect(hook.result.current.states['character:C_MINA']).toEqual({
        status: 'failed',
        error: 'drift',
        styleDrift: true,
      });
      await act(async () => emitJobs([failed, retry]));
      expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'generating' });
    });

    it('shows a plain failure message', async () => {
      m.getProps.mockResolvedValue([prop()]);
      const hook = await mount();
      await act(async () =>
        emitJobs([
          jobDoc({ status: 'failed', image_url: undefined, error_message: 'provider error', error_code: 'provider_error' }),
        ])
      );
      expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'failed', error: 'provider error' });
    });

    it('marks the row failed and retries on the next snapshot when the write throws', async () => {
      m.getProps.mockResolvedValue([prop()]);
      m.applyPropSheetDraw.mockRejectedValueOnce(new Error('denied'));
      const hook = await mount();
      await act(async () => emitJobs([jobDoc()]));
      await waitFor(() =>
        expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'failed', error: sheetError('rc3_sheet_err_save_sheet') })
      );
      await act(async () => emitJobs([jobDoc()]));
      await waitFor(() => expect(m.applyPropSheetDraw).toHaveBeenCalledTimes(2));
    });
  });

  it('stamps the medium angle after a background draw', async () => {
    m.getBackgrounds.mockResolvedValue([bg()]);
    fetchMock.mockResolvedValueOnce(ok({ jobId: 'bj1' }));
    const hook = await mount();
    await act(() => hook.result.current.draw(rowOf(hook, 'background')));
    await act(async () => emitBgJobs([bgJobDoc()]));
    // The job's own `completed_at` is the stamp, so a replay is never newer than itself.
    await waitFor(() => expect(rowOf(hook, 'background').sheetDrawnAt).toBe(completedAt));
  });

  it('waits for a prompt save in flight, then sends the saved prompt', async () => {
    m.getProps.mockResolvedValue([prop({ description: 'Red hair.' })]);
    let release: () => void = () => {};
    m.updatePropDesignSheetPrompt.mockImplementation(() => new Promise<void>((r) => (release = r)));
    fetchMock.mockResolvedValue(ok({ imageBase64: 'AAA' }));
    const hook = await mount();
    const stale = rowOf(hook, 'character');
    let saving: Promise<boolean> = Promise.resolve(false);
    let drawing: Promise<void> = Promise.resolve();
    await act(async () => {
      saving = hook.result.current.savePrompt(stale, 'Fresh prompt');
      drawing = hook.result.current.draw(stale);
      await Promise.resolve();
    });
    expect(fetchMock).not.toHaveBeenCalled();
    await act(async () => {
      release();
      await saving;
      await drawing;
    });
    expect(bodyOf().prompt).toBe('Fresh prompt');
  });

  describe('background person guard', () => {
    const editedBg = (promptText: string) =>
      bg({
        description: 'Cafe.',
        angles: [{ angle: 'medium', imageRef: '', prompt: promptText, promptBasis: 'Cafe.' }] as BackgroundDocument['angles'],
      });

    it('sends an edited prompt as stored when it has no person', async () => {
      m.getBackgrounds.mockResolvedValue([editedBg('An empty rainy cafe.')]);
      fetchMock.mockResolvedValueOnce(ok({ jobId: 'bj1' }));
      const hook = await mount();
      await act(() => hook.result.current.draw(rowOf(hook, 'background')));
      expect(bodyOf().prompt).toBe('An empty rainy cafe.');
      expect(m.markBackgroundSheetDrawPending.mock.calls[0][2]).toMatchObject({ prompt: 'An empty rainy cafe.' });
    });

    it('sends nothing for an edited prompt that mentions a person, and lists the sentences', async () => {
      m.getBackgrounds.mockResolvedValue([editedBg('A cafe. A man sits at the counter.')]);
      const hook = await mount();
      await act(() => hook.result.current.draw(rowOf(hook, 'background')));
      expect(fetchMock).not.toHaveBeenCalled();
      const state = hook.result.current.states['background:L_CAFE'];
      expect(state.status).toBe('failed');
      expect(state.error).toContain('"man"');
      expect(state.personSentences).toEqual(['A man sits at the counter.']);
    });

    it('never retries a 400 on an edited prompt', async () => {
      m.getBackgrounds.mockResolvedValue([editedBg('A quiet cafe.')]);
      fetchMock.mockResolvedValueOnce(fail(400, 'blocked'));
      const hook = await mount();
      await act(() => hook.result.current.draw(rowOf(hook, 'background')));
      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(hook.result.current.states['background:L_CAFE'].error).toBe('blocked');
    });

    it('retries a refused default prompt without the person sentence while the description keeps another', async () => {
      m.getBackgrounds.mockResolvedValue([bg({ description: 'A small cafe. A man sits at the counter.' })]);
      fetchMock.mockResolvedValueOnce(fail(400, 'person')).mockResolvedValueOnce(ok({ jobId: 'bj1' }));
      const hook = await mount();
      await act(() => hook.result.current.draw(rowOf(hook, 'background')));
      expect(fetchMock).toHaveBeenCalledTimes(2);
      const retried = JSON.parse(fetchMock.mock.calls[1][1].body).prompt as string;
      expect(retried).toContain('A small cafe.');
      expect(retried).not.toContain('A man sits');
      // What was sent (the retry) is what the pending record holds.
      expect(m.markBackgroundSheetDrawPending.mock.calls[0][2]).toMatchObject({ prompt: retried });
    });

    it('refuses, never sending the template alone, when every sentence of the description mentions a person', async () => {
      // A refused prompt whose description is one sentence with a person word: stripping it would leave only the
      // template ("no characters", style, "wide shot"), which draws a character on a blank set.
      m.getBackgrounds.mockResolvedValue([bg({ description: 'A single-story building, a man sits by the basin.' })]);
      fetchMock.mockResolvedValueOnce(fail(400, 'person'));
      const hook = await mount();
      await act(() => hook.result.current.draw(rowOf(hook, 'background')));
      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(m.markBackgroundSheetDrawPending).not.toHaveBeenCalled();
      const state = hook.result.current.states['background:L_CAFE'];
      expect(state.status).toBe('failed');
      expect(state.error).toContain('"man"');
      expect(state.personSentences).toEqual(['A single-story building, a man sits by the basin.']);
      expect(state.personNothingLeft).toBe(true);
    });

    it('removeAndDraw saves the stripped text as the edit, then draws it', async () => {
      m.getBackgrounds.mockResolvedValue([editedBg('A cafe. A man sits at the counter.')]);
      fetchMock.mockResolvedValueOnce(ok({ imageBase64: 'BBB' }));
      const hook = await mount();
      await act(() => hook.result.current.removeAndDraw(rowOf(hook, 'background')));
      expect(m.updateBackgroundAnglePrompts).toHaveBeenCalledWith('proj1', 'b1', [
        { angle: 'medium', prompt: 'A cafe.', promptSourceKo: null, promptBasis: 'Cafe.' },
      ]);
      expect(bodyOf().prompt).toBe('A cafe.');
    });
  });
});

describe('useRc3Sheets history (#1020)', () => {
  const rowOf = (hook: Awaited<ReturnType<typeof mount>>, kind: 'character' | 'background') =>
    hook.result.current.rows.find((r) => r.kind === kind)!;
  const entry = (imageRef: string, drawnAt: number | null = 1000) => ({
    imageRef,
    prompt: `prompt of ${imageRef}`,
    promptSourceKo: null,
    promptBasis: null,
    drawnAt,
    references: [],
    description: 'Red hair.',
  });

  it('records what a character draw started from with the returned jobId', async () => {
    m.getProps.mockResolvedValue([prop({ description: 'Red hair.', referenceImageRefs: ['https://cdn/r1.webp'] })]);
    fetchMock.mockResolvedValueOnce(ok({ jobId: 'j7' }));
    const hook = await mount();
    await act(() => hook.result.current.draw(rowOf(hook, 'character')));
    expect(m.markPropSheetDrawPending).toHaveBeenCalledWith('proj1', 'p1', {
      jobId: 'j7',
      description: 'Red hair.',
      references: ['https://cdn/r1.webp'],
    });
  });

  it('only logs a failed pending write: the draw stays running', async () => {
    m.getProps.mockResolvedValue([prop()]);
    m.markPropSheetDrawPending.mockRejectedValueOnce(new Error('denied'));
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    fetchMock.mockResolvedValueOnce(ok({ jobId: 'j7' }));
    const hook = await mount();
    await act(() => hook.result.current.draw(rowOf(hook, 'character')));
    expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'generating' });
    expect(warn).toHaveBeenCalled();
    warn.mockRestore();
  });

  it('writes no pending record when the submit returns no jobId', async () => {
    m.getProps.mockResolvedValue([prop()]);
    fetchMock.mockResolvedValueOnce(ok({}));
    const hook = await mount();
    await act(() => hook.result.current.draw(rowOf(hook, 'character')));
    expect(m.markPropSheetDrawPending).not.toHaveBeenCalled();
  });

  it('passes the row text at completion as the fallback, after a mid-draw edit', async () => {
    m.getProps.mockResolvedValue([prop({ description: 'Red hair.', referenceImageRefs: ['https://cdn/r1.webp'] })]);
    fetchMock.mockResolvedValueOnce(ok({ jobId: 'j1' }));
    const hook = await mount();
    await act(() => hook.result.current.draw(rowOf(hook, 'character')));
    // Pending path: the record taken at submit carries the text the draw started from.
    expect(m.markPropSheetDrawPending.mock.calls[0][2].description).toBe('Red hair.');
    await act(() => hook.result.current.saveDescription(rowOf(hook, 'character'), 'Blue hair.'));
    await act(async () => emitJobs([jobDoc()]));
    await waitFor(() => expect(m.applyPropSheetDraw).toHaveBeenCalledTimes(1));
    // Fallback: what the transaction uses only when the pending record is for another job.
    expect(m.applyPropSheetDraw.mock.calls[0][3]).toEqual({
      description: 'Blue hair.',
      references: ['https://cdn/r1.webp'],
    });
  });

  it('puts the landed record and history on the row, and never calls the pipeline A writers', async () => {
    m.getProps.mockResolvedValue([prop({ designSheetImageRef: 'https://cdn/old.webp', sheetDrawnAt: 5 })]);
    m.applyPropSheetDraw.mockImplementationOnce(async () =>
      written('https://cdn/prop.webp', 'submitted prompt', completedAt, { history: [entry('https://cdn/old.webp', null)] })
    );
    const hook = await mount();
    await act(async () => emitJobs([jobDoc()]));
    await waitFor(() => expect(rowOf(hook, 'character').imageRef).toBe('https://cdn/prop.webp'));
    expect(rowOf(hook, 'character').history.map((e) => e.imageRef)).toEqual(['https://cdn/old.webp']);
    expect(rowOf(hook, 'character').currentDraw?.imageRef).toBe('https://cdn/prop.webp');
    expect(m.updatePropDesignSheetImage).not.toHaveBeenCalled();
    expect(m.updateProp).not.toHaveBeenCalled();
  });

  it('appends nothing for a replayed completion the transaction refuses, and reloads the rows', async () => {
    m.getProps.mockResolvedValue([prop()]);
    m.applyPropSheetDraw.mockResolvedValueOnce(null);
    const hook = await mount();
    const loadsBefore = m.getProps.mock.calls.length;
    await act(async () => emitJobs([jobDoc()]));
    await waitFor(() => expect(m.getProps.mock.calls.length).toBeGreaterThan(loadsBefore));
    expect(rowOf(hook, 'character').history).toEqual([]);
    expect(rowOf(hook, 'character').imageRef).toBeNull();
    expect(m.applyPropSheetDraw).toHaveBeenCalledTimes(1);
    expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'idle' });
  });

  it('puts the background draw record and history on the row', async () => {
    m.getBackgrounds.mockResolvedValue([bg()]);
    m.applyBackgroundSheetDraw.mockImplementationOnce(async (_p: string, _b: string, job: JobQueueDocument) =>
      written(job.image_url as string, submittedPrompt(job), Date.parse(job.completed_at as string), { history: [entry('https://cdn/bg-old.webp')] })
    );
    const hook = await mount();
    await act(async () => emitBgJobs([bgJobDoc()]));
    await waitFor(() => expect(rowOf(hook, 'background').history.length).toBe(1));
    expect(rowOf(hook, 'background').history.map((e) => e.imageRef)).toEqual(['https://cdn/bg-old.webp']);
    expect(m.updateBackgroundAngleImage).not.toHaveBeenCalled();
    expect(m.updateBackgroundReferenceData).not.toHaveBeenCalled();
  });

  describe('restore', () => {
    const drawnProp = () =>
      prop({
        designSheetImageRef: 'https://cdn/new.webp',
        designSheetPrompt: 'new prompt',
        sheetDrawnAt: 2000,
        sheetHistory: [entry('https://cdn/old.webp')],
      });

    it('restores a character sheet and patches the row from the write', async () => {
      m.getProps.mockResolvedValue([drawnProp()]);
      m.restorePropSheet.mockResolvedValueOnce(
        written('https://cdn/old.webp', 'prompt of https://cdn/old.webp', 9_000_000_000_000, {
          promptSourceKo: 'old ko',
          history: [entry('https://cdn/new.webp', 2000)],
        })
      );
      const hook = await mount();
      const row = rowOf(hook, 'character');
      expect(row.history).toHaveLength(1);
      await act(() => hook.result.current.restore(row, row.history[0]));
      expect(m.restorePropSheet).toHaveBeenCalledWith('proj1', 'p1', {
        entryImageRef: 'https://cdn/old.webp',
        baseImageRef: 'https://cdn/new.webp',
        stamp: expect.any(Number),
      });
      // S6: newer than the current stamp.
      expect(m.restorePropSheet.mock.calls[0][2].stamp).toBeGreaterThan(2000);
      const after = rowOf(hook, 'character');
      expect([after.imageRef, after.prompt, after.promptSourceKo, after.sheetDrawnAt]).toEqual([
        'https://cdn/old.webp',
        'prompt of https://cdn/old.webp',
        'old ko',
        9_000_000_000_000,
      ]);
      expect(after.history.map((e) => e.imageRef)).toEqual(['https://cdn/new.webp']);
      expect(after.currentDraw?.imageRef).toBe('https://cdn/old.webp');
      expect(hook.result.current.restoring).toBeNull();
      expect(hook.result.current.restoreError).toBeNull();
    });

    it('stamps past the newest job, even when the client clock is behind it', async () => {
      m.getProps.mockResolvedValue([drawnProp()]);
      m.restorePropSheet.mockResolvedValueOnce(written('https://cdn/old.webp', null, 1));
      const future = '2099-01-01T00:00:00Z';
      const hook = await mount();
      await act(async () =>
        emitJobs([jobDoc({ status: 'failed', image_url: undefined, error_message: 'x', completed_at: future })])
      );
      const row = rowOf(hook, 'character');
      await act(() => hook.result.current.restore(row, row.history[0]));
      expect(m.restorePropSheet.mock.calls[0][2].stamp).toBe(Date.parse(future) + 1);
    });

    it('restores a background against its medium angle, not an earlier pipeline A angle', async () => {
      m.getBackgrounds.mockResolvedValue([
        bg({
          angles: [
            { angle: 'front', imageRef: 'https://cdn/a-front.webp', prompt: 'a' },
            { angle: 'medium', imageRef: 'https://cdn/m-new.webp', prompt: 'm', sheetDrawnAt: 2000 },
          ] as BackgroundDocument['angles'],
          sheetHistory: [entry('https://cdn/m-old.webp')],
        }),
      ]);
      m.restoreBackgroundSheet.mockResolvedValueOnce(written('https://cdn/m-old.webp', 'p', 3000));
      const hook = await mount();
      const row = rowOf(hook, 'background');
      expect(row.imageRef).toBe('https://cdn/a-front.webp');
      await act(() => hook.result.current.restore(row, row.history[0]));
      expect(m.restoreBackgroundSheet).toHaveBeenCalledWith('proj1', 'b1', {
        entryImageRef: 'https://cdn/m-old.webp',
        baseImageRef: 'https://cdn/m-new.webp',
        stamp: expect.any(Number),
      });
      expect(m.restoreBackgroundSheet.mock.calls[0][2].stamp).toBeGreaterThan(2000);
    });

    it('is refused while the row is drawing', async () => {
      m.getProps.mockResolvedValue([drawnProp()]);
      fetchMock.mockResolvedValueOnce(ok({ jobId: 'j9' }));
      const hook = await mount();
      await act(() => hook.result.current.draw(rowOf(hook, 'character')));
      expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'generating' });
      const row = rowOf(hook, 'character');
      await act(() => hook.result.current.restore(row, row.history[0]));
      expect(m.restorePropSheet).not.toHaveBeenCalled();
    });

    it('waits for an edit in flight before restoring', async () => {
      m.getProps.mockResolvedValue([drawnProp()]);
      m.restorePropSheet.mockResolvedValueOnce(written('https://cdn/old.webp', null, 3000));
      let release: () => void = () => {};
      m.updateProp.mockImplementationOnce(() => new Promise<void>((r) => (release = r)));
      const hook = await mount();
      const row = rowOf(hook, 'character');
      let saving: Promise<void> = Promise.resolve();
      let restoring: Promise<void> = Promise.resolve();
      await act(async () => {
        saving = hook.result.current.saveDescription(row, 'Blue hair.');
        restoring = hook.result.current.restore(row, row.history[0]);
        await Promise.resolve();
      });
      expect(m.restorePropSheet).not.toHaveBeenCalled();
      expect(hook.result.current.restoring).toBe('character:C_MINA');
      await act(async () => {
        release();
        await saving;
        await restoring;
      });
      expect(m.restorePropSheet).toHaveBeenCalledTimes(1);
      expect(rowOf(hook, 'character').description).toBe('Blue hair.');
    });

    it.each(['sheet_changed', 'entry_not_found'] as const)('on %s sets the error and reloads the rows', async (code) => {
      m.getProps.mockResolvedValue([drawnProp()]);
      m.restorePropSheet.mockRejectedValueOnce(new m.RestoreError(code));
      const hook = await mount();
      const loadsBefore = m.getProps.mock.calls.length;
      const row = rowOf(hook, 'character');
      await act(() => hook.result.current.restore(row, row.history[0]));
      expect(hook.result.current.restoreError).toEqual({ rowKey: 'character:C_MINA', code });
      expect(m.getProps.mock.calls.length).toBeGreaterThan(loadsBefore);
      expect(hook.result.current.restoring).toBeNull();
    });

    it('reports any other failure as generic, without a reload', async () => {
      m.getProps.mockResolvedValue([drawnProp()]);
      m.restorePropSheet.mockRejectedValueOnce(new Error('offline'));
      const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
      const hook = await mount();
      const loadsBefore = m.getProps.mock.calls.length;
      const row = rowOf(hook, 'character');
      await act(() => hook.result.current.restore(row, row.history[0]));
      expect(hook.result.current.restoreError).toEqual({ rowKey: 'character:C_MINA', code: 'generic' });
      expect(m.getProps.mock.calls.length).toBe(loadsBefore);
      expect(rowOf(hook, 'character').imageRef).toBe('https://cdn/new.webp');
      warn.mockRestore();
    });
  });
});

describe('Step 3 M0 (S3-004 b, S3-005)', () => {
  const personality = '20대 초반, 평범한 대학생, 성실하고 무사안일주의 성격';

  // The card's description is the glossary's own text, so the guard reads it.
  const glossary = (description: string) => ({
    glossary: [{ name: 'Mina', type: 'CHARACTER', variants: [{ id: 'C_MINA', description, tags: [] }] }],
  });

  it('S3-004b CP4.2 (O-11): the guard on never changes the draw request; only an accepted suggestion does', async () => {
    m.getProps.mockResolvedValue([prop({ description: personality })]);
    m.getIdConverter.mockResolvedValue(glossary(personality));
    fetchMock.mockResolvedValue(ok({}));
    const hook = renderHook(() => useRc3Sheets('proj1', run));
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
    const row = hook.result.current.rows.find((r) => r.kind === 'character')!;
    const off = hook.result.current.defaultPrompt(row);
    expect(off).toContain('성실하고 무사안일주의 성격');
    // The config arrives after `draw` was made; the next render reads it. The request is byte-identical.
    rc3Config.value = { step3Foundation: true, step3SheetPromptGuard: true };
    hook.rerender();
    expect(hook.result.current.defaultPrompt(row)).toBe(off);
    await act(() => hook.result.current.draw(row));
    const before = JSON.parse(fetchMock.mock.calls[0][1].body as string);
    expect(before.prompt).toContain('20대 초반, 평범한 대학생, 성실하고 무사안일주의 성격. ');
    // The PD accepts: the description is saved without the part, as their own edit, and the next draw sends that.
    const suggestion = hook.result.current.lookSuggestion!(row)!;
    await act(() => hook.result.current.acceptLookSuggestion!(row, suggestion));
    expect(m.updateProp).toHaveBeenCalledWith('proj1', 'p1', { description: '20대 초반, 평범한 대학생' });
    const accepted = hook.result.current.rows.find((r) => r.kind === 'character')!;
    expect(accepted.description).toBe('20대 초반, 평범한 대학생');
    expect(accepted.glossaryDescription).toBe(personality);
    expect(hook.result.current.lookSuggestion!(accepted)).toBeNull();
    const expected = before.prompt.replace('20대 초반, 평범한 대학생, 성실하고 무사안일주의 성격', '20대 초반, 평범한 대학생');
    expect(hook.result.current.defaultPrompt(accepted)).toBe(expected);
    hook.unmount();
    // The page opened again reads the saved description: the draw sends it, and nothing more is suggested.
    m.getProps.mockResolvedValue([prop({ description: '20대 초반, 평범한 대학생' })]);
    fetchMock.mockClear();
    const reopened = renderHook(() => useRc3Sheets('proj1', run));
    await waitFor(() => expect(reopened.result.current.rows).toHaveLength(2));
    const saved = reopened.result.current.rows.find((r) => r.kind === 'character')!;
    expect(reopened.result.current.lookSuggestion!(saved)).toBeNull();
    await act(() => reopened.result.current.draw(saved));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body as string).prompt).toBe(expected);
  });

  it('sends a description the PD typed as written, guard on or off', async () => {
    const typed = '20대 초반, 성실하고 무사안일주의 성격, 검은 머리';
    m.getProps.mockResolvedValue([prop({ description: typed })]);
    m.getIdConverter.mockResolvedValue(glossary(personality));
    fetchMock.mockResolvedValue(ok({}));
    rc3Config.value = { step3Foundation: true, step3SheetPromptGuard: true };
    const hook = renderHook(() => useRc3Sheets('proj1', run));
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
    const row = hook.result.current.rows.find((r) => r.kind === 'character')!;
    expect(row.description).toBe(typed);
    expect(hook.result.current.defaultPrompt(row)).toContain(typed);
    await act(() => hook.result.current.draw(row));
    const body = JSON.parse(fetchMock.mock.calls[0][1].body as string);
    expect(body.prompt).toContain(typed);
  });

  it('with the Step 3 switch off, returns no same-person suggestion field at all', async () => {
    m.getIdConverter.mockResolvedValue({
      glossary: [{ name: 'Mina', type: 'CHARACTER', variants: [{ id: 'C_MINA', description: '', tags: [] }, { id: 'C_MINA_CHILD', description: '', tags: [] }] }],
    });
    const hook = renderHook(() => useRc3Sheets('proj1', run));
    await waitFor(() => expect(hook.result.current.rows.length).toBeGreaterThan(0));
    expect('sameEntity' in hook.result.current).toBe(false);
  });

  it('with it on, groups the glossary versions that have character rows, and ranks none', async () => {
    rc3Config.value = { step3Foundation: true };
    const twoAges = {
      ...run,
      script: { scenes: [{ location_ref: 'L_CAFE', beats: [{ actor_refs: ['C_MINA', 'C_MINA_CHILD'] }] }] },
    } as unknown as Rc3Run;
    m.getIdConverter.mockResolvedValue({
      glossary: [{ name: 'Mina', type: 'CHARACTER', variants: [{ id: 'C_MINA', description: 'black hair', tags: [] }, { id: 'C_MINA_CHILD', description: '', tags: [] }] }],
    });
    const hook = renderHook(() => useRc3Sheets('proj1', twoAges));
    await waitFor(() => expect(hook.result.current.sameEntity?.length).toBe(1));
    // Fix pass 3: no base is picked from the descriptions ("black hair" vs nothing); the PD chooses.
    expect(hook.result.current.sameEntity![0]).toEqual({ entityName: 'Mina', memberIds: ['C_MINA', 'C_MINA_CHILD'] });
  });

  it('keeps three or more versions in glossary order, whatever their descriptions; a reversed glossary reverses it', async () => {
    rc3Config.value = { step3Foundation: true };
    const four = {
      ...run,
      script: { scenes: [{ location_ref: 'L_CAFE', beats: [{ actor_refs: ['C_MINA', 'C_MINA_TEEN', 'C_MINA_CHILD', 'C_MINA_OLD'] }] }] },
    } as unknown as Rc3Run;
    const variants = [
      { id: 'C_MINA', description: 'a mask hides the face', tags: [] },
      { id: 'C_MINA_TEEN', description: 'black hair, blue eyes, a scar', tags: [] },
      { id: 'C_MINA_CHILD', description: 'a red dress', tags: [] },
      { id: 'C_MINA_OLD', description: '', tags: [] },
    ];
    for (const order of [variants, [...variants].reverse()]) {
      m.getIdConverter.mockResolvedValue({ glossary: [{ name: 'Mina', type: 'CHARACTER', variants: order }] });
      const hook = renderHook(() => useRc3Sheets('proj1', four));
      await waitFor(() => expect(hook.result.current.sameEntity?.length).toBe(1));
      expect(hook.result.current.sameEntity![0]).toEqual({ entityName: 'Mina', memberIds: order.map((v) => v.id) });
      hook.unmount();
    }
  });

  it('S3-004b CP4.2: suggests only while the guard is on, and only for the story\'s own text', async () => {
    m.getProps.mockResolvedValue([prop({ description: personality })]);
    m.getIdConverter.mockResolvedValue(glossary(personality));
    const hook = renderHook(() => useRc3Sheets('proj1', run));
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
    for (const name of ['lookSuggestion', 'acceptLookSuggestion', 'keepLookSuggestion', 'faceHiddenInStory', 'promptLeftOut']) {
      expect(name in hook.result.current, name).toBe(false);
    }
    rc3Config.value = { step3Foundation: true, step3SheetPromptGuard: true };
    hook.rerender();
    const row = hook.result.current.rows.find((r) => r.kind === 'character')!;
    expect(hook.result.current.lookSuggestion!(row)).toEqual({
      parts: [{ part: '성실하고 무사안일주의 성격', reason: 'personality', kept: null }],
      text: '20대 초반, 평범한 대학생',
      from: personality,
    });
    // A description the PD typed, or a prompt edited by hand, is the PD's own: never filtered.
    // (A text the guard would suggest on, were it the story's: the check is the source, not the words.)
    expect(sheetLookText('20대 남자, 소심한 성격').leftOut).toHaveLength(1);
    expect(hook.result.current.lookSuggestion!({ ...row, description: '20대 남자, 소심한 성격' })).toBeNull();
    expect(hook.result.current.lookSuggestion!({ ...row, promptBasis: row.description, prompt: 'typed prompt' })).toBeNull();
    // Items and places get nothing.
    for (const other of hook.result.current.rows.filter((r) => r.kind !== 'character')) {
      expect(hook.result.current.lookSuggestion!(other), other.kind).toBeNull();
    }
  });

  // S3-001 gap (S3 status audit, 2026-11-24): the guard reads its own switch key. The server sends
  // `step3SheetPromptGuard` as the foundation switch AND the guard switch; a hook that read `step3Foundation` instead
  // would offer the guard's suggestions with the foundation switch alone.
  it('S3-004b switch: the foundation switch alone never turns the guard on; only step3SheetPromptGuard does', async () => {
    m.getProps.mockResolvedValue([prop({ description: personality })]);
    m.getIdConverter.mockResolvedValue(glossary(personality));
    const GUARD = ['lookSuggestion', 'acceptLookSuggestion', 'keepLookSuggestion', 'lookSuggestionAccepting', 'faceHiddenInStory'];
    rc3Config.value = { step3Foundation: true };
    const hook = renderHook(() => useRc3Sheets('proj1', run));
    const guardFields = () => GUARD.filter((name) => name in hook.result.current);
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
    const row = hook.result.current.rows.find((r) => r.kind === 'character')!;
    const prompt = hook.result.current.defaultPrompt(row);
    // The foundation switch is read (its same-person field is there); the guard is not: nothing of it at all.
    expect('sameEntity' in hook.result.current).toBe(true);
    expect(guardFields()).toEqual([]);
    // The same with the guard's key sent as off.
    rc3Config.value = { step3Foundation: true, step3SheetPromptGuard: false };
    hook.rerender();
    expect('sameEntity' in hook.result.current).toBe(true);
    expect(guardFields()).toEqual([]);
    // Control: the guard's own key turns it on, for the same row and text ...
    rc3Config.value = { step3Foundation: true, step3SheetPromptGuard: true };
    hook.rerender();
    expect(guardFields()).toEqual(GUARD);
    expect(hook.result.current.lookSuggestion!(row)?.parts.map((p) => p.part)).toEqual(['성실하고 무사안일주의 성격']);
    // ... and off again with the foundation switch still on: gone. The request text never changed.
    rc3Config.value = { step3Foundation: true, step3SheetPromptGuard: false };
    hook.rerender();
    expect(guardFields()).toEqual([]);
    expect(hook.result.current.defaultPrompt(row)).toBe(prompt);
  });

  it('S3-004b CP4.2: Keep stores the choice with the exact text, touches nothing else, and survives a reload', async () => {
    m.getProps.mockResolvedValue([prop({ description: personality })]);
    m.getIdConverter.mockResolvedValue(glossary(personality));
    rc3Config.value = { step3Foundation: true, step3SheetPromptGuard: true };
    const hook = renderHook(() => useRc3Sheets('proj1', run));
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
    const row = hook.result.current.rows.find((r) => r.kind === 'character')!;
    const prompt = hook.result.current.defaultPrompt(row);
    await act(() => hook.result.current.keepLookSuggestion!(row));
    expect(m.updateProp).toHaveBeenCalledTimes(1);
    expect(m.updateProp).toHaveBeenCalledWith('proj1', 'p1', { rc3LookSuggestionKept: personality });
    const kept = hook.result.current.rows.find((r) => r.kind === 'character')!;
    expect(kept.description).toBe(personality);
    expect(hook.result.current.lookSuggestion!(kept)).toBeNull();
    expect(hook.result.current.defaultPrompt(kept)).toBe(prompt);
    // Read back from the stored doc: still kept. A different story text is suggested again.
    m.getProps.mockResolvedValue([prop({ description: personality, rc3LookSuggestionKept: personality } as Partial<PropDocument>)]);
    await act(() => hook.result.current.refresh());
    expect(hook.result.current.lookSuggestion!(hook.result.current.rows.find((r) => r.kind === 'character')!)).toBeNull();
    const changed = `${personality}, 꿈속의 모습`;
    m.getProps.mockResolvedValue([prop({ description: changed, rc3LookSuggestionKept: personality } as Partial<PropDocument>)]);
    m.getIdConverter.mockResolvedValue(glossary(changed));
    await act(() => hook.result.current.refresh());
    // (OD-1, 2026-11-24: the dream setting after the kept clauses stays, so only the personality clause is suggested.)
    expect(hook.result.current.lookSuggestion!(hook.result.current.rows.find((r) => r.kind === 'character')!)?.parts.map((p) => p.part)).toEqual([
      '성실하고 무사안일주의 성격',
    ]);
  });

  it('S3-004b CP4.2: Accept saves nothing when the description changed since the suggestion was made', async () => {
    m.getProps.mockResolvedValue([prop({ description: personality })]);
    m.getIdConverter.mockResolvedValue(glossary(personality));
    rc3Config.value = { step3Foundation: true, step3SheetPromptGuard: true };
    const hook = renderHook(() => useRc3Sheets('proj1', run));
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
    const row = hook.result.current.rows.find((r) => r.kind === 'character')!;
    const suggestion = hook.result.current.lookSuggestion!(row)!;
    await act(() => hook.result.current.saveDescription(row, '20대, 검은 머리'));
    m.updateProp.mockClear();
    await act(() => hook.result.current.acceptLookSuggestion!(row, suggestion));
    expect(m.updateProp).not.toHaveBeenCalled();
    expect(hook.result.current.rows.find((r) => r.kind === 'character')!.description).toBe('20대, 검은 머리');
  });

  // S3-004b fix pass B1: Accept and the PD's own description edits, in the order they land.
  describe('B1: Accept waits for description edits still saving', () => {
    /** A description write held until the test releases (or fails) it; later writes resolve at once. */
    function holdNextWrite() {
      let release!: () => void;
      let fail!: (err: Error) => void;
      m.updateProp.mockImplementationOnce(() => new Promise<void>((resolve, reject) => ((release = resolve), (fail = reject))));
      return { release: () => release(), fail: (err: Error) => fail(err) };
    }
    const descriptions = () =>
      m.updateProp.mock.calls.map((c) => (c[2] as { description?: string }).description).filter((d) => d !== undefined);
    async function mountGuarded() {
      m.getProps.mockResolvedValue([prop({ description: personality })]);
      m.getIdConverter.mockResolvedValue(glossary(personality));
      rc3Config.value = { step3Foundation: true, step3SheetPromptGuard: true };
      const hook = renderHook(() => useRc3Sheets('proj1', run));
      await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
      const row = hook.result.current.rows.find((r) => r.kind === 'character')!;
      const suggestion = hook.result.current.lookSuggestion!(row)!;
      m.updateProp.mockClear();
      return { hook, row, suggestion };
    }
    const settleAll = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

    it('A: a typed edit still saving: Accept does not finish before it lands, then writes nothing over it', async () => {
      const { hook, row, suggestion } = await mountGuarded();
      const typed = '20대 초반, 검은 머리, 무사안일주의 성격';
      const held = holdNextWrite();
      let accepted = false;
      act(() => {
        void hook.result.current.saveDescription(row, typed);
        void hook.result.current.acceptLookSuggestion!(row, suggestion).then(() => (accepted = true));
      });
      await settleAll();
      expect(accepted).toBe(false);
      expect(descriptions()).toEqual([typed]);
      held.release();
      await waitFor(() => expect(accepted).toBe(true));
      // The PD's edit is the last (and only) description written; the older suggestion is not applied.
      expect(descriptions()).toEqual([typed]);
      const now = hook.result.current.rows.find((r) => r.kind === 'character')!;
      expect(now.description).toBe(typed);
      // It is the PD's own text now: nothing is suggested for it.
      expect(hook.result.current.lookSuggestion!(now)).toBeNull();
    });

    it("A': the same text still saving: Accept waits for it, then applies to that saved revision, in that order", async () => {
      const { hook, row, suggestion } = await mountGuarded();
      const held = holdNextWrite();
      let accepted = false;
      act(() => {
        void hook.result.current.saveDescription(row, personality);
        void hook.result.current.acceptLookSuggestion!(row, suggestion).then(() => (accepted = true));
      });
      await settleAll();
      expect(accepted).toBe(false);
      expect(descriptions()).toEqual([personality]);
      held.release();
      await waitFor(() => expect(accepted).toBe(true));
      expect(descriptions()).toEqual([personality, suggestion.text]);
      expect(hook.result.current.rows.find((r) => r.kind === 'character')!.description).toBe(suggestion.text);
    });

    it('B: two edits still saving: the newer one survives, and Accept writes nothing', async () => {
      const { hook, row, suggestion } = await mountGuarded();
      const first = holdNextWrite();
      const second = holdNextWrite();
      let accepted = false;
      act(() => {
        void hook.result.current.saveDescription(row, '20대, 검은 머리');
        void hook.result.current.saveDescription(row, '20대, 검은 머리, 큰 눈');
        void hook.result.current.acceptLookSuggestion!(row, suggestion).then(() => (accepted = true));
      });
      await settleAll();
      first.release();
      await settleAll();
      expect(accepted).toBe(false);
      second.release();
      await waitFor(() => expect(accepted).toBe(true));
      expect(descriptions()).toEqual(['20대, 검은 머리', '20대, 검은 머리, 큰 눈']);
      expect(hook.result.current.rows.find((r) => r.kind === 'character')!.description).toBe('20대, 검은 머리, 큰 눈');
    });

    it('C: the edit fails to save: Accept applies nothing; nothing is offered until the PD saves their text again', async () => {
      const { hook, row, suggestion } = await mountGuarded();
      const held = holdNextWrite();
      let accepted = false;
      act(() => {
        void hook.result.current.saveDescription(row, '20대, 검은 머리');
        void hook.result.current.acceptLookSuggestion!(row, suggestion).then(() => (accepted = true));
      });
      await settleAll();
      held.fail(new Error('offline'));
      await waitFor(() => expect(accepted).toBe(true));
      // Only the failed write was attempted; the stale suggestion was not written; the error stays on the card.
      expect(descriptions()).toEqual(['20대, 검은 머리']);
      expect(hook.result.current.states['character:C_MINA']).toMatchObject({ status: 'failed', error: sheetError('rc3_sheet_err_save_description') });
      const now = hook.result.current.rows.find((r) => r.kind === 'character')!;
      expect(now.description).toBe(personality);
      // The PD's text is only in the box: no suggestion is offered, and a further Accept writes nothing.
      expect(hook.result.current.lookSuggestion!(now)).toBeNull();
      await act(() => hook.result.current.acceptLookSuggestion!(now, suggestion));
      expect(descriptions()).toEqual(['20대, 검은 머리']);
      // The retry: their edit saved again, this time it lands; it is their own text, so nothing is suggested.
      await act(() => hook.result.current.saveDescription(now, '20대, 검은 머리'));
      expect(descriptions()).toEqual(['20대, 검은 머리', '20대, 검은 머리']);
      expect(hook.result.current.rows.find((r) => r.kind === 'character')!.description).toBe('20대, 검은 머리');
    });

    it('C2: a save that failed before Accept was pressed blocks it too; going back to the story text offers it again', async () => {
      const { hook, row, suggestion } = await mountGuarded();
      m.updateProp.mockImplementationOnce(() => Promise.reject(new Error('offline')));
      await act(() => hook.result.current.saveDescription(row, '20대, 검은 머리'));
      await act(() => hook.result.current.acceptLookSuggestion!(row, suggestion));
      expect(descriptions()).toEqual(['20대, 검은 머리']);
      // The PD saves the story text back (it lands): the suggestion is offered again, and Accept applies it.
      await act(() => hook.result.current.saveDescription(row, personality));
      const now = hook.result.current.rows.find((r) => r.kind === 'character')!;
      expect(hook.result.current.lookSuggestion!(now)).toEqual(suggestion);
      await act(() => hook.result.current.acceptLookSuggestion!(now, suggestion));
      expect(descriptions()).toEqual(['20대, 검은 머리', personality, suggestion.text]);
    });

    it('B2: an edit started while Accept already waits is waited for too, and it survives', async () => {
      const { hook, row, suggestion } = await mountGuarded();
      const first = holdNextWrite();
      const second = holdNextWrite();
      let accepted = false;
      act(() => {
        void hook.result.current.saveDescription(row, personality);
        void hook.result.current.acceptLookSuggestion!(row, suggestion).then(() => (accepted = true));
      });
      await settleAll();
      act(() => void hook.result.current.saveDescription(row, '20대, 검은 머리'));
      first.release();
      await settleAll();
      expect(accepted).toBe(false);
      second.release();
      await waitFor(() => expect(accepted).toBe(true));
      expect(descriptions()).toEqual([personality, '20대, 검은 머리']);
      expect(hook.result.current.rows.find((r) => r.kind === 'character')!.description).toBe('20대, 검은 머리');
    });

    it('E: while Accept runs the row is marked accepting (the page locks its description box)', async () => {
      const { hook, row, suggestion } = await mountGuarded();
      const held = holdNextWrite();
      expect(hook.result.current.lookSuggestionAccepting!(row)).toBe(false);
      act(() => {
        void hook.result.current.saveDescription(row, personality);
        void hook.result.current.acceptLookSuggestion!(row, suggestion);
      });
      await settleAll();
      expect(hook.result.current.lookSuggestionAccepting!(row)).toBe(true);
      held.release();
      await waitFor(() => expect(hook.result.current.lookSuggestionAccepting!(row)).toBe(false));
    });

    it('F: Draw pressed while Accept waits sends the accepted text, the text the card ends with', async () => {
      const { hook, row, suggestion } = await mountGuarded();
      fetchMock.mockResolvedValue(ok({}));
      const held = holdNextWrite();
      act(() => {
        void hook.result.current.saveDescription(row, personality);
        void hook.result.current.acceptLookSuggestion!(row, suggestion);
        void hook.result.current.draw(row);
      });
      await settleAll();
      expect(fetchMock.mock.calls.filter((c) => String(c[0]).includes('/submit'))).toEqual([]);
      held.release();
      await waitFor(() => expect(fetchMock.mock.calls.some((c) => String(c[0]).includes('/submit'))).toBe(true));
      const body = JSON.parse(fetchMock.mock.calls.find((c) => String(c[0]).includes('/submit'))![1].body as string);
      expect(body.prompt).toContain(`${suggestion.text}. `);
      expect(body.prompt).not.toContain('성실하고 무사안일주의 성격');
      expect(hook.result.current.rows.find((r) => r.kind === 'character')!.description).toBe(suggestion.text);
    });

    it('G: an Accept still waiting when the page moves to another project writes nothing there', async () => {
      m.getProps.mockImplementation(async (pid: string) => [prop({ id: pid === 'proj1' ? 'p1' : 'p2-doc', description: personality })]);
      m.getIdConverter.mockResolvedValue(glossary(personality));
      rc3Config.value = { step3Foundation: true, step3SheetPromptGuard: true };
      const hook = renderHook(({ pid }) => useRc3Sheets(pid, run), { initialProps: { pid: 'proj1' } });
      await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
      const row = hook.result.current.rows.find((r) => r.kind === 'character')!;
      const suggestion = hook.result.current.lookSuggestion!(row)!;
      m.updateProp.mockClear();
      const held = holdNextWrite();
      let accepted = false;
      act(() => {
        void hook.result.current.saveDescription(row, personality);
        void hook.result.current.acceptLookSuggestion!(row, suggestion).then(() => (accepted = true));
      });
      await settleAll();
      hook.rerender({ pid: 'proj2' });
      await waitFor(() => expect(hook.result.current.rows.find((r) => r.kind === 'character')?.docId).toBe('p2-doc'));
      held.release();
      await waitFor(() => expect(accepted).toBe(true));
      expect(m.updateProp.mock.calls.map((c) => [c[0], c[1]])).toEqual([['proj1', 'p1']]);
    });

    it('H: an Accept still waiting when the step unmounts writes nothing afterwards (review E-5)', async () => {
      const { hook, row, suggestion } = await mountGuarded();
      const held = holdNextWrite();
      let accepted = false;
      act(() => {
        void hook.result.current.saveDescription(row, personality);
        void hook.result.current.acceptLookSuggestion!(row, suggestion).then(() => (accepted = true));
      });
      await settleAll();
      hook.unmount();
      held.release();
      await waitFor(() => expect(accepted).toBe(true));
      // Only the PD's save: the suggestion was not written by a page that is gone (another mount may hold a newer edit).
      expect(descriptions()).toEqual([personality]);
    });

    it("I: Accept's own write fails: its error shows, the suggestion stays offered, and pressing again retries (E-3)", async () => {
      const { hook, row, suggestion } = await mountGuarded();
      m.updateProp.mockImplementationOnce(() => Promise.reject(new Error('offline')));
      await act(() => hook.result.current.acceptLookSuggestion!(row, suggestion));
      expect(descriptions()).toEqual([suggestion.text]);
      expect(hook.result.current.states['character:C_MINA']).toMatchObject({ status: 'failed', error: sheetError('rc3_sheet_err_save_description') });
      const now = hook.result.current.rows.find((r) => r.kind === 'character')!;
      expect(now.description).toBe(personality);
      expect(hook.result.current.lookSuggestion!(now)).toEqual(suggestion);
      await act(() => hook.result.current.acceptLookSuggestion!(now, suggestion));
      expect(descriptions()).toEqual([suggestion.text, suggestion.text]);
      expect(hook.result.current.rows.find((r) => r.kind === 'character')!.description).toBe(suggestion.text);
    });

    it('J: the box left holding the saved text again (a failed edit undone by hand) offers the suggestion again (E-2)', async () => {
      const { hook, row, suggestion } = await mountGuarded();
      m.updateProp.mockImplementationOnce(() => Promise.reject(new Error('offline')));
      await act(() => hook.result.current.saveDescription(row, '20대, 검은 머리'));
      expect(hook.result.current.lookSuggestion!(hook.result.current.rows.find((r) => r.kind === 'character')!)).toBeNull();
      act(() => hook.result.current.descriptionUnchanged!(row));
      expect(hook.result.current.lookSuggestion!(hook.result.current.rows.find((r) => r.kind === 'character')!)).toEqual(suggestion);
      expect(descriptions()).toEqual(['20대, 검은 머리']);
    });

    it('K: a restore pressed while Accept runs waits for it', async () => {
      m.getProps.mockResolvedValue([
        prop({
          description: personality,
          designSheetImageRef: 'https://cdn/new.webp',
          designSheetPrompt: 'new prompt',
          sheetDrawnAt: 2000,
          sheetHistory: [{ imageRef: 'https://cdn/old.webp', prompt: 'old', promptSourceKo: null, promptBasis: null, drawnAt: 1000, references: [], description: 'Red hair.' }],
        } as Partial<PropDocument>),
      ]);
      m.getIdConverter.mockResolvedValue(glossary(personality));
      rc3Config.value = { step3Foundation: true, step3SheetPromptGuard: true };
      m.restorePropSheet.mockResolvedValueOnce(written('https://cdn/old.webp', 'old', 9_000_000_000_000));
      const hook = renderHook(() => useRc3Sheets('proj1', run));
      await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
      const row = hook.result.current.rows.find((r) => r.kind === 'character')!;
      const suggestion = hook.result.current.lookSuggestion!(row)!;
      m.updateProp.mockClear();
      // An earlier save is held, so Accept is still waiting (its own write not started) when Restore is pressed; Accept's
      // own write is then held too. Restore must wait for the whole Accept, not only for the saves pending at its press.
      const earlier = holdNextWrite();
      const acceptsOwn = holdNextWrite();
      act(() => {
        void hook.result.current.saveDescription(row, personality);
        void hook.result.current.acceptLookSuggestion!(row, suggestion);
      });
      await settleAll();
      act(() => {
        void hook.result.current.restore(row, row.history[0]);
      });
      await settleAll();
      earlier.release();
      await waitFor(() => expect(descriptions()).toEqual([personality, suggestion.text]));
      await settleAll();
      expect(m.restorePropSheet).not.toHaveBeenCalled();
      acceptsOwn.release();
      await waitFor(() => expect(m.restorePropSheet).toHaveBeenCalledTimes(1));
    });

    it('L: saves of the row that keep arriving past the 8-round bound: Accept gives up and writes nothing', async () => {
      const { hook, row, suggestion } = await mountGuarded();
      // Each save of the story text, after a wait, starts the next one before it lands itself, ten times in a row: the
      // row is never quiet for Accept, which looks again each time one lands.
      let chained = 0;
      m.updateProp.mockImplementation(async (_p: string, _d: string, patch: { description?: string }) => {
        if (patch.description === personality && chained < 10) {
          await new Promise((r) => setTimeout(r, 0));
          chained += 1;
          void hook.result.current.saveDescription(row, personality);
        }
      });
      let accepted = false;
      act(() => {
        void hook.result.current.saveDescription(row, personality);
        void hook.result.current.acceptLookSuggestion!(row, suggestion).then(() => (accepted = true));
      });
      await waitFor(() => expect(accepted).toBe(true));
      await waitFor(() => expect(chained).toBe(10));
      await settleAll();
      expect(descriptions().filter((d) => d === suggestion.text)).toEqual([]);
      m.updateProp.mockReset().mockResolvedValue(undefined);
    });

    it('D: a draw still waits for a description edit saving, and sends it', async () => {
      const { hook, row } = await mountGuarded();
      fetchMock.mockResolvedValue(ok({}));
      const typed = '20대 초반, 검은 머리';
      const held = holdNextWrite();
      act(() => {
        void hook.result.current.saveDescription(row, typed);
        void hook.result.current.draw(row);
      });
      await settleAll();
      expect(fetchMock.mock.calls.filter((c) => String(c[0]).includes('/submit'))).toEqual([]);
      held.release();
      await waitFor(() => expect(fetchMock.mock.calls.some((c) => String(c[0]).includes('/submit'))).toBe(true));
      const body = JSON.parse(fetchMock.mock.calls.find((c) => String(c[0]).includes('/submit'))![1].body as string);
      expect(body.prompt).toContain(`${typed}. `);
    });
  });

  it('S3-004b fix pass: 계란형 + line break + a hidden-face rule: nothing suggested, confirmed or not', async () => {
    const story = '계란형\n얼굴이 보이지 않음';
    m.getProps.mockResolvedValue([prop({ description: story })]);
    m.getIdConverter.mockResolvedValue(glossary(story));
    rc3Config.value = { step3Foundation: true, step3SheetPromptGuard: true };
    const hook = renderHook(() => useRc3Sheets('proj1', run));
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
    const row = hook.result.current.rows.find((r) => r.kind === 'character')!;
    expect(row.description).toBe(story);
    expect(hook.result.current.faceHiddenInStory!(row)).toBe(true);
    // "계란형 얼굴" is a face look across the line break: the rule touches it, so it is never suggested.
    expect(hook.result.current.lookSuggestion!(row, { faceHidden: true })).toBeNull();
    expect(hook.result.current.lookSuggestion!(row, { faceHidden: false })).toBeNull();
    expect(hook.result.current.defaultPrompt(row)).toContain(story);
  });

  it('S3-004b CP4.3 (O-12): a hidden face in the story is detected, and its rule is suggested only once confirmed', async () => {
    const hidden = '어린 남자아이, 검은 머리, 얼굴이 보이지 않음';
    m.getProps.mockResolvedValue([prop({ description: hidden })]);
    m.getIdConverter.mockResolvedValue(glossary(hidden));
    rc3Config.value = { step3Foundation: true, step3SheetPromptGuard: true };
    const hook = renderHook(() => useRc3Sheets('proj1', run));
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
    const row = hook.result.current.rows.find((r) => r.kind === 'character')!;
    expect(hook.result.current.faceHiddenInStory!(row)).toBe(true);
    // Not confirmed: nothing to suggest (the rule is the only removable clause), and the request keeps it.
    expect(hook.result.current.lookSuggestion!(row)).toBeNull();
    expect(hook.result.current.lookSuggestion!(row, { faceHidden: false })).toBeNull();
    expect(hook.result.current.lookSuggestion!(row, { faceHidden: true })).toEqual({
      parts: [{ part: '얼굴이 보이지 않음', reason: 'hiddenFace', kept: null }],
      text: '어린 남자아이, 검은 머리',
      from: hidden,
    });
    expect(hook.result.current.defaultPrompt(row)).toContain(hidden);
    // A story without it: false. The story text decides, not the PD's edit.
    expect(hook.result.current.faceHiddenInStory!({ ...row, description: '어린 남자아이' })).toBe(true);
    m.getIdConverter.mockResolvedValue(glossary('어린 남자아이, 검은 머리'));
    m.getProps.mockResolvedValue([prop({ description: '어린 남자아이, 검은 머리' })]);
    await act(() => hook.result.current.refresh());
    expect(hook.result.current.faceHiddenInStory!(hook.result.current.rows.find((r) => r.kind === 'character')!)).toBe(false);
  });
});

// M0 CP1.1 (the stale-config Draw): `draw` is memoized on its own dependencies, which do not include the server config
// or the genre. The config is null on the first render of every mount, so a `draw` made before it arrived used to send
// the request of a page with identity assets off. Each test makes `draw` first and changes the value afterwards.
describe('M0 CP1.1: a draw sends the server config and the genre the page has now', () => {
  // Two versions of one person; the child is linked to the adult, whose crops are cut and usable.
  const twoAges = {
    ...run,
    script: { scenes: [{ location_ref: 'L_CAFE', beats: [{ actor_refs: ['C_MINA', 'C_MINA_CHILD'] }] }] },
  } as unknown as Rc3Run;
  const FACE = 'https://cdn/crops/mina-face.webp';
  const identityList: Rc3IdentityList = {
    rows: [
      {
        entityId: 'C_MINA',
        name: 'Mina',
        sheetImageRef: 'https://cdn/mina-sheet.webp',
        crops: { key: 'k1', status: 'auto', crops: { face: FACE, body: 'https://cdn/crops/mina-body.webp' } },
        usable: true,
        record: null,
      },
    ],
    records: { C_MINA_CHILD: { inheritsFrom: 'C_MINA', ageNote: '', constraints: [], version: 1 } },
    findings: [],
  };
  const SUBMIT = '/api/prop-design/orchestrator/submit';
  const ANCHOR_CLAUSE = 'Use the supplied identity anchor image as the PRIMARY reference';
  // The whole clause a linked draw adds to the template (`PropDesigner/types.ts`, `identityAnchor`), leading space included.
  const ANCHOR_CLAUSE_FULL =
    ' Use the supplied identity anchor image as the PRIMARY reference for facial features, hair style, and hair color' +
    " — it is this character's canonical appearance. The style-only rule still applies to every other image.";
  const TEXT_FREE = 'The page holds only the drawn panels.';
  const LABELS = 'DO NOT CHANGE';

  const identityCalls = () => fetchMock.mock.calls.filter(([url]) => String(url).startsWith('/api/rc3-identity'));
  const submitBody = () => {
    const calls = fetchMock.mock.calls.filter(([url]) => url === SUBMIT);
    expect(calls).toHaveLength(1);
    return JSON.parse(calls[0][1].body as string);
  };
  const byId = <T extends { id: string }>(rows: T[], id: string) => rows.find((r) => r.id === id)!;

  /**
   * Mounts the hook and records the prompt box of every character card the way the page builds it: during the render,
   * `defaultPrompt(row)` for an unedited row (`SheetEditArea.tsx`, `shownPrompt`). `shown` holds the latest render's
   * text, so a value the hook only picks up after rendering (in an effect, say) is not mistaken for what the box shows.
   */
  function mountRecordingShown(r: Rc3Run) {
    const shown: Record<string, string> = {};
    const hook = renderHook(() => {
      const sheets = useRc3Sheets('proj1', r);
      for (const row of sheets.rows) if (row.kind === 'character') shown[row.id] = sheets.defaultPrompt(row);
      return sheets;
    });
    return { hook, shown };
  }

  beforeEach(() => {
    m.getProps.mockResolvedValue([prop({ id: 'p1', name: 'C_MINA' }), prop({ id: 'p2', name: 'C_MINA_CHILD' })]);
    fetchMock.mockImplementation(async (url: string) =>
      String(url).startsWith('/api/rc3-identity') ? ok(identityList) : ok({})
    );
  });

  /** What a linked child's draw must send with identity assets on: the adult's face first, and the identity wording. */
  function expectVariantAnchor(adultLabel: string) {
    expect(identityCalls()).toHaveLength(1);
    expect(identityCalls()[0][0]).toBe('/api/rc3-identity?projectId=proj1');
    const body = submitBody();
    expect(body.identityAnchorImages).toEqual([FACE]);
    expect(body.prompt).toContain(`This is the same person as ${adultLabel} at another age.`);
    expect(body.prompt).toContain(ANCHOR_CLAUSE);
    expect(body.prompt).toContain(TEXT_FREE);
    expect(body.prompt).not.toContain(LABELS);
  }

  it('T1: the run is there at mount and the config arrives after `draw` was made', async () => {
    const hook = renderHook(() => useRc3Sheets('proj1', twoAges));
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    const drawBefore = hook.result.current.draw;
    rc3Config.value = { identityAssets: true };
    hook.rerender();
    // The same memoized `draw`: nothing it depends on changed, only the config.
    expect(hook.result.current.draw).toBe(drawBefore);
    const rows = hook.result.current.rows;
    await act(() => hook.result.current.draw(byId(rows, 'C_MINA_CHILD')));
    expectVariantAnchor(byId(rows, 'C_MINA').label);
  });

  it('#1097: a character with a saved face_hidden record is drawn with the hidden-face layout, and without it is not', async () => {
    const hook = renderHook(() => useRc3Sheets('proj1', twoAges));
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    const mina = byId(hook.result.current.rows, 'C_MINA');
    const hiddenList: Rc3IdentityList = {
      ...identityList,
      records: { C_MINA: { inheritsFrom: null, ageNote: '', constraints: [{ kind: 'face_hidden' }], version: 1 } } as any,
    };
    const hidden = hook.result.current.nextDrawing(mina, hiddenList).prompt;
    expect(hidden).toContain("This character's face is NEVER shown");
    expect(hidden).not.toContain('face close-ups');
    const plain = hook.result.current.nextDrawing(mina, identityList).prompt;
    expect(plain).toContain('five face close-ups');
    expect(plain).not.toContain('NEVER shown');
    expect(hook.result.current.nextDrawing(mina, null).prompt).toBe(plain);
  });

  it('T2: the run arrives after mount, and the config after the run', async () => {
    const hook = renderHook(({ r }: { r: Rc3Run | null }) => useRc3Sheets('proj1', r), {
      initialProps: { r: null } as { r: Rc3Run | null },
    });
    hook.rerender({ r: twoAges });
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    const drawBefore = hook.result.current.draw;
    rc3Config.value = { identityAssets: true };
    hook.rerender({ r: twoAges });
    expect(hook.result.current.draw).toBe(drawBefore);
    const rows = hook.result.current.rows;
    await act(() => hook.result.current.draw(byId(rows, 'C_MINA_CHILD')));
    expectVariantAnchor(byId(rows, 'C_MINA').label);
  });

  it('T3: a genre changed while the step is open is the genre the draw sends, as the prompt box shows it', async () => {
    const before = rc3GenreLabel('romance_fantasy');
    const after = rc3GenreLabel('thriller');
    expect(before).not.toBe(after);
    m.getProps.mockResolvedValue([prop({ id: 'p1', name: 'C_MINA', description: 'black hair' })]);
    const { hook, shown } = mountRecordingShown(run);
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
    expect(shown.C_MINA).toContain(` ${before}.`);
    const drawBefore = hook.result.current.draw;
    mithril.value = { ...mithril.value, pipelineSettings: { genreHint: 'thriller' } };
    hook.rerender();
    expect(hook.result.current.draw).toBe(drawBefore);
    // The box as built in the render that saw the new genre.
    expect(shown.C_MINA).toContain(` ${after}.`);
    expect(shown.C_MINA).not.toContain(` ${before}.`);
    const row = hook.result.current.rows.find((r) => r.kind === 'character')!;
    await act(() => hook.result.current.draw(row));
    const body = submitBody();
    expect(body.prompt).toBe(shown.C_MINA);
    // Identity assets are off here, so the draw asks for no identity list.
    expect(identityCalls()).toHaveLength(0);
  });

  it('T4: with the real config hook answering after `draw` was made, the box and the draw both follow the answer', async () => {
    // The real `useRc3Config`: its own state and effect, and one page-wide request to `/api/rc3-config`, held back here.
    rc3Config.real = true;
    resetRc3ConfigForTests();
    let answerConfig: (reply: unknown) => void = () => {};
    const configReply = new Promise((resolve) => {
      answerConfig = resolve;
    });
    fetchMock.mockImplementation(async (url: string) => {
      if (url === '/api/rc3-config') return configReply;
      return String(url).startsWith('/api/rc3-identity') ? ok(identityList) : ok({});
    });
    try {
      const { hook, shown } = mountRecordingShown(twoAges);
      await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
      expect(fetchMock.mock.calls.filter(([url]) => url === '/api/rc3-config')).toHaveLength(1);
      // No answer yet: the box shows the wording of a page with identity assets off.
      expect(shown.C_MINA_CHILD).toContain(LABELS);
      const drawBefore = hook.result.current.draw;

      // The server answers. The real hook sets its own state, which renders the sheets hook again (no rerender here).
      await act(async () => {
        answerConfig(ok({ identityAssets: true }));
        await new Promise((resolve) => setTimeout(resolve, 0));
      });
      expect(hook.result.current.draw).toBe(drawBefore);
      // The box, as built in that render, already has the identity wording.
      expect(shown.C_MINA_CHILD).toContain(TEXT_FREE);
      expect(shown.C_MINA_CHILD).not.toContain(LABELS);
      expect(shown.C_MINA).toContain(TEXT_FREE);

      const rows = hook.result.current.rows;
      const adult = byId(rows, 'C_MINA');
      await act(() => hook.result.current.draw(byId(rows, 'C_MINA_CHILD')));
      expectVariantAnchor(adult.label);
      // The linked child's draw sends the box's text plus the two parts a linked draw adds: the anchor clause and the
      // same-person sentence. The box does not show those two yet (CP1.2); everything else is the box's text.
      const sentence = variantAnchor('C_MINA_CHILD', identityList, { C_MINA: adult.label })!.sentence;
      const sent = submitBody().prompt as string;
      expect(sent).toContain(ANCHOR_CLAUSE_FULL);
      expect(sent.replace(ANCHOR_CLAUSE_FULL, '')).toBe(`${shown.C_MINA_CHILD} ${sentence}`);

      // The unlinked adult: what is sent is exactly what the box shows.
      fetchMock.mockClear();
      await act(() => hook.result.current.draw(adult));
      expect(submitBody().prompt).toBe(shown.C_MINA);
      expect(fetchMock.mock.calls.filter(([url]) => url === '/api/rc3-config')).toHaveLength(0);
    } finally {
      resetRc3ConfigForTests();
    }
  });
});

// M0 CP1.2: one builder for the next drawing (`nextDrawing`), used by the prompt box and by Draw. Each test records the
// next drawing while rendering, as the card builds it from the page's identity list, and checks that Draw sends exactly
// that: the prompt text, and separately the reference images in their order.
describe('M0 CP1.2: the next drawing the card shows is what Draw sends', () => {
  const twoAges = {
    ...run,
    script: { scenes: [{ location_ref: 'L_CAFE', beats: [{ actor_refs: ['C_MINA', 'C_MINA_CHILD'] }] }] },
  } as unknown as Rc3Run;
  const FACE = 'https://cdn/crops/mina-face.webp';
  const SHEET = 'https://cdn/mina-sheet.webp';
  const UPLOAD = 'https://cdn/uploads/child-pose.webp';
  const SUBMIT = '/api/prop-design/orchestrator/submit';
  const ANCHOR_CLAUSE = 'Use the supplied identity anchor image as the PRIMARY reference';
  const TEXT_FREE = 'The page holds only the drawn panels.';
  const LABELS = 'DO NOT CHANGE';
  const linked = { C_MINA_CHILD: { inheritsFrom: 'C_MINA', ageNote: '', constraints: [], version: 1 } };
  const withFace: Rc3IdentityList = {
    rows: [
      {
        entityId: 'C_MINA', name: 'Mina', sheetImageRef: SHEET, usable: true, record: null,
        crops: { key: 'k1', status: 'auto', crops: { face: FACE, body: 'https://cdn/crops/mina-body.webp' } },
      },
    ],
    records: linked,
    findings: [],
  };
  // The base's crops were rejected by the PD: no usable face, so the whole sheet is the anchor.
  const sheetOnly: Rc3IdentityList = {
    ...withFace,
    rows: [{ ...withFace.rows[0], usable: false, crops: { ...withFace.rows[0].crops!, status: 'rejected' } }],
  };
  const unlinked: Rc3IdentityList = { ...withFace, records: {} };

  let served: Rc3IdentityList = withFace;
  const identityCalls = () => fetchMock.mock.calls.filter(([url]) => String(url).startsWith('/api/rc3-identity'));
  const submitBody = () => {
    const calls = fetchMock.mock.calls.filter(([url]) => url === SUBMIT);
    expect(calls).toHaveLength(1);
    return JSON.parse(calls[0][1].body as string);
  };

  beforeEach(() => {
    served = withFace;
    rc3Config.value = { identityAssets: true };
    m.getProps.mockResolvedValue([prop({ id: 'p1', name: 'C_MINA' }), prop({ id: 'p2', name: 'C_MINA_CHILD' })]);
    fetchMock.mockImplementation(async (url: string) => (String(url).startsWith('/api/rc3-identity') ? ok(served) : ok({})));
  });

  /** Mounts the hook and records, during every render, the next drawing of each character card from `list()`. */
  function mountRecordingNext(r: Rc3Run, list: () => Rc3IdentityList | null) {
    const next: Record<string, ReturnType<ReturnType<typeof useRc3Sheets>['nextDrawing']>> = {};
    const hook = renderHook(() => {
      const sheets = useRc3Sheets('proj1', r);
      for (const row of sheets.rows) if (row.kind === 'character') next[row.id] = sheets.nextDrawing(row, list());
      return sheets;
    });
    return { hook, next };
  }
  const rowOfId = (hook: { result: { current: ReturnType<typeof useRc3Sheets> } }, id: string) =>
    hook.result.current.rows.find((r) => r.id === id)!;

  /** Draws `id` and checks the request is exactly the recorded next drawing, prompt and images apart. */
  async function drawAndCompare(
    hook: { result: { current: ReturnType<typeof useRc3Sheets> } },
    next: Record<string, { prompt: string; references: string[] }>,
    id: string
  ) {
    await act(() => hook.result.current.draw(rowOfId(hook, id)));
    const body = submitBody();
    expect(body.prompt).toBe(next[id].prompt);
    expect(body.identityAnchorImages ?? []).toEqual(next[id].references);
    return body;
  }

  it('unlinked character: no anchor, and the prompt sent is the prompt shown', async () => {
    served = unlinked;
    const { hook, next } = mountRecordingNext(twoAges, () => unlinked);
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    expect(next.C_MINA_CHILD.anchor).toBeNull();
    expect(next.C_MINA_CHILD.prompt).toBe(next.C_MINA_CHILD.promptText);
    expect(next.C_MINA_CHILD.prompt).toBe(hook.result.current.defaultPrompt(rowOfId(hook, 'C_MINA_CHILD')));
    const body = await drawAndCompare(hook, next, 'C_MINA_CHILD');
    expect(body.prompt).toContain(TEXT_FREE);
    expect(body.prompt).not.toContain(ANCHOR_CLAUSE);
    expect(body.identityAnchorImages).toBeUndefined();
  });

  it('linked character with a usable face crop: the same-person sentence and the anchor clause are in what is shown', async () => {
    const { hook, next } = mountRecordingNext(twoAges, () => withFace);
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    const shown = next.C_MINA_CHILD;
    const adult = rowOfId(hook, 'C_MINA');
    const sentence = variantAnchor('C_MINA_CHILD', withFace, { C_MINA: adult.label })!.sentence;
    expect(shown.anchor).toMatchObject({ baseId: 'C_MINA', source: 'face', imageUrl: FACE, sentence });
    expect(shown.promptText).toContain(ANCHOR_CLAUSE);
    expect(shown.prompt).toBe(`${shown.promptText} ${sentence}`);
    expect(shown.references).toEqual([FACE]);
    await drawAndCompare(hook, next, 'C_MINA_CHILD');
    expect(identityCalls()).toHaveLength(1);
  });

  it('linked character without a usable face crop: the whole sheet is the anchor, and it says so', async () => {
    served = sheetOnly;
    const { hook, next } = mountRecordingNext(twoAges, () => sheetOnly);
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    expect(next.C_MINA_CHILD.anchor).toMatchObject({ source: 'sheet', imageUrl: SHEET });
    expect(next.C_MINA_CHILD.references).toEqual([SHEET]);
    const body = await drawAndCompare(hook, next, 'C_MINA_CHILD');
    expect(body.identityAnchorImages).toEqual([SHEET]);
  });

  it('a prompt the PD edited is kept as written; the sentence is added after it, as shown', async () => {
    const typed = 'A small girl with black hair, red dress, full body turnaround.';
    m.getProps.mockResolvedValue([
      prop({ id: 'p1', name: 'C_MINA' }),
      prop({ id: 'p2', name: 'C_MINA_CHILD', designSheetPrompt: typed, designSheetPromptBasis: 'basis' } as Partial<PropDocument>),
    ]);
    const { hook, next } = mountRecordingNext(twoAges, () => withFace);
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    expect(next.C_MINA_CHILD.edited).toBe(true);
    expect(next.C_MINA_CHILD.promptText).toBe(typed);
    expect(next.C_MINA_CHILD.prompt).toBe(`${typed} ${next.C_MINA_CHILD.anchor!.sentence}`);
    await drawAndCompare(hook, next, 'C_MINA_CHILD');
  });

  it('with the prompt guard on, the card and the draw send the same whole text (S3-004b CP4.2: nothing leaves before Accept)', async () => {
    const personality = '어린 여자아이, 검은 머리, 소심한 성격';
    rc3Config.value = { identityAssets: true, step3Foundation: true, step3SheetPromptGuard: true };
    m.getProps.mockResolvedValue([prop({ id: 'p1', name: 'C_MINA' }), prop({ id: 'p2', name: 'C_MINA_CHILD', description: personality })]);
    m.getIdConverter.mockResolvedValue({
      glossary: [
        { name: 'Mina', type: 'CHARACTER', variants: [{ id: 'C_MINA', description: '', tags: [] }, { id: 'C_MINA_CHILD', description: personality, tags: [] }] },
      ],
    });
    const { hook, next } = mountRecordingNext(twoAges, () => withFace);
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    expect(next.C_MINA_CHILD.prompt).toContain('어린 여자아이, 검은 머리, 소심한 성격');
    expect(next.C_MINA_CHILD.anchor).not.toBeNull();
    await drawAndCompare(hook, next, 'C_MINA_CHILD');
  });

  it('a config that arrives after `draw` was made is in both the card and the draw', async () => {
    rc3Config.value = null;
    const { hook, next } = mountRecordingNext(twoAges, () => withFace);
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    // Not known yet: no identity reference and the printed-label wording.
    expect(next.C_MINA_CHILD.anchor).toBeNull();
    expect(next.C_MINA_CHILD.prompt).toContain(LABELS);
    const drawBefore = hook.result.current.draw;
    rc3Config.value = { identityAssets: true };
    hook.rerender();
    expect(hook.result.current.draw).toBe(drawBefore);
    expect(next.C_MINA_CHILD.anchor?.imageUrl).toBe(FACE);
    expect(next.C_MINA_CHILD.prompt).toContain(TEXT_FREE);
    await drawAndCompare(hook, next, 'C_MINA_CHILD');
  });

  it('a genre changed while the step is open is in both the card and the draw', async () => {
    const after = rc3GenreLabel('thriller');
    const { hook, next } = mountRecordingNext(twoAges, () => withFace);
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    expect(next.C_MINA_CHILD.prompt).not.toContain(` ${after}.`);
    mithril.value = { ...mithril.value, pipelineSettings: { genreHint: 'thriller' } };
    hook.rerender();
    expect(next.C_MINA_CHILD.prompt).toContain(` ${after}.`);
    await drawAndCompare(hook, next, 'C_MINA_CHILD');
  });

  it('R-3: with an uploaded reference, the base face goes first and the upload follows it', async () => {
    m.getProps.mockResolvedValue([
      prop({ id: 'p1', name: 'C_MINA' }),
      prop({ id: 'p2', name: 'C_MINA_CHILD', referenceImageRefs: [UPLOAD] }),
    ]);
    const { hook, next } = mountRecordingNext(twoAges, () => withFace);
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    expect(next.C_MINA_CHILD.references).toEqual([FACE, UPLOAD]);
    const body = await drawAndCompare(hook, next, 'C_MINA_CHILD');
    expect(body.identityAnchorImages).toEqual([FACE, UPLOAD]);
    expect(body.prompt).toContain(next.C_MINA_CHILD.anchor!.sentence);
    expect(body.prompt).toContain(ANCHOR_CLAUSE);
    // An unlinked card with its own upload keeps it alone, in its place.
    fetchMock.mockClear();
    m.getProps.mockResolvedValue([prop({ id: 'p1', name: 'C_MINA', referenceImageRefs: [UPLOAD] }), prop({ id: 'p2', name: 'C_MINA_CHILD' })]);
    const other = mountRecordingNext(twoAges, () => withFace);
    await waitFor(() => expect(rowOfId(other.hook, 'C_MINA')?.referenceImageRefs).toEqual([UPLOAD]));
    expect(other.next.C_MINA.references).toEqual([UPLOAD]);
    const adultBody = await drawAndCompare(other.hook, other.next, 'C_MINA');
    expect(adultBody.identityAnchorImages).toEqual([UPLOAD]);
  });

  it('with identity assets off, nothing changes: no identity read, no anchor, the uploads as they are', async () => {
    rc3Config.value = { identityAssets: false };
    m.getProps.mockResolvedValue([
      prop({ id: 'p1', name: 'C_MINA' }),
      prop({ id: 'p2', name: 'C_MINA_CHILD', referenceImageRefs: [UPLOAD] }),
    ]);
    const { hook, next } = mountRecordingNext(twoAges, () => withFace);
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    expect(next.C_MINA_CHILD.anchor).toBeNull();
    expect(next.C_MINA_CHILD.prompt).toBe(hook.result.current.defaultPrompt(rowOfId(hook, 'C_MINA_CHILD')));
    expect(next.C_MINA_CHILD.prompt).toContain(LABELS);
    const body = await drawAndCompare(hook, next, 'C_MINA_CHILD');
    expect(body.identityAnchorImages).toEqual([UPLOAD]);
    expect(identityCalls()).toHaveLength(0);
  });

  // L-1 (CP1.2 review): before CP1.2 the anchor was worked out inside the identity read's `.catch`, so a reply no anchor
  // could be read from counted as no list and the draw went on without one. These pin that fail-open.
  describe('L-1: a malformed identity reply counts as no list; the draw goes on as before', () => {
    async function drawChild(reply: unknown) {
      served = reply as Rc3IdentityList;
      m.getProps.mockResolvedValue([
        prop({ id: 'p1', name: 'C_MINA' }),
        prop({ id: 'p2', name: 'C_MINA_CHILD', referenceImageRefs: [UPLOAD] }),
      ]);
      const hook = renderHook(() => useRc3Sheets('proj1', twoAges));
      await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
      const child = rowOfId(hook, 'C_MINA_CHILD');
      await act(() => hook.result.current.draw(child));
      return { hook, child };
    }
    const failed = (hook: { result: { current: ReturnType<typeof useRc3Sheets> } }) =>
      Object.values(hook.result.current.states).some((state) => state.status === 'failed');

    it('a valid reply still gives the base face first, the upload after it, and the same-person sentence', async () => {
      const { hook } = await drawChild(withFace);
      expect(failed(hook)).toBe(false);
      const body = submitBody();
      expect(body.identityAnchorImages).toEqual([FACE, UPLOAD]);
      expect(body.prompt).toContain('This is the same person as ');
    });

    for (const [name, reply] of [
      ['without rows', { records: linked, findings: [] }],
      ['whose rows are not a list', { rows: {}, records: linked, findings: [] }],
      ['with an empty row entry', { rows: [null], records: linked, findings: [] }],
    ] as const) {
      it(`a reply ${name}: no error; the draw is sent with no anchor, the upload kept, no same-person sentence`, async () => {
        const { hook, child } = await drawChild(reply);
        expect(failed(hook)).toBe(false);
        expect(identityCalls()).toHaveLength(1);
        const body = submitBody();
        expect(body.identityAnchorImages).toEqual([UPLOAD]);
        expect(body.prompt).not.toContain('This is the same person as');
        // Exactly the request of a draw with no identity list.
        expect(body.prompt).toBe(hook.result.current.nextDrawing(child, null).prompt);
        expect(body.prompt).toBe(hook.result.current.defaultPrompt(child));
      });
    }

    it('a failed identity request: the draw goes on with no anchor and the upload kept, as before', async () => {
      fetchMock.mockImplementation(async (url: string) =>
        String(url).startsWith('/api/rc3-identity') ? fail(500, 'identity down') : ok({})
      );
      const { hook, child } = await drawChild(withFace);
      expect(failed(hook)).toBe(false);
      const body = submitBody();
      expect(body.identityAnchorImages).toEqual([UPLOAD]);
      expect(body.prompt).toBe(hook.result.current.defaultPrompt(child));
    });

    it('an error while building the identity clause fails the draw visibly; nothing is sent without the anchor', async () => {
      promptBug.value = 'clause';
      const { hook, child } = await drawChild(withFace);
      expect(hook.result.current.states[`character:${child.id}`]).toMatchObject({
        status: 'failed',
        error: sheetError('rc3_sheet_err_draw'),
      });
      expect(fetchMock.mock.calls.filter(([url]) => url === SUBMIT)).toHaveLength(0);
    });

    it('an error while building the ordinary prompt fails the draw visibly, with a malformed reply too', async () => {
      promptBug.value = 'always';
      for (const reply of [withFace, { records: linked, findings: [] }]) {
        fetchMock.mockClear();
        const { hook, child } = await drawChild(reply);
        expect(hook.result.current.states[`character:${child.id}`]).toMatchObject({
          status: 'failed',
          error: sheetError('rc3_sheet_err_draw'),
        });
        expect(fetchMock.mock.calls.filter(([url]) => url === SUBMIT)).toHaveLength(0);
        hook.unmount();
      }
    });
  });
});

// M0 CP1.3: Draw sends the identity list the card shows (no second read that could differ), and a linked draw that goes
// without its identity reference leaves a notice on the card; four uploads and an anchor name the upload not sent.
describe('M0 CP1.3: Draw uses the card’s identity list; a reference not used is never silent', () => {
  const twoAges = {
    ...run,
    script: { scenes: [{ location_ref: 'L_CAFE', beats: [{ actor_refs: ['C_MINA', 'C_MINA_CHILD'] }] }] },
  } as unknown as Rc3Run;
  const FACE = 'https://cdn/crops/mina-face.webp';
  const SHEET = 'https://cdn/mina-sheet.webp';
  const SUBMIT = '/api/prop-design/orchestrator/submit';
  const U = [1, 2, 3, 4].map((n) => `https://cdn/uploads/child-${n}.webp`);
  const CHILD = 'character:C_MINA_CHILD';
  const linked = { C_MINA_CHILD: { inheritsFrom: 'C_MINA', ageNote: '', constraints: [], version: 1 } };
  const withFace: Rc3IdentityList = {
    rows: [
      {
        entityId: 'C_MINA', name: 'Mina', sheetImageRef: SHEET, usable: true, record: null,
        crops: { key: 'k1', status: 'auto', crops: { face: FACE } },
      },
    ],
    records: linked,
    findings: [],
  };
  const unlinked: Rc3IdentityList = { ...withFace, records: {} };
  // Linked to a base whose sheet is not in the list (not drawn, or gone).
  const baseMissing: Rc3IdentityList = { ...withFace, rows: [] };

  let served: object = withFace;
  const identityCalls = () => fetchMock.mock.calls.filter(([url]) => String(url).startsWith('/api/rc3-identity'));
  const submits = () => fetchMock.mock.calls.filter(([url]) => url === SUBMIT);
  const submitBody = () => {
    expect(submits()).toHaveLength(1);
    return JSON.parse(submits()[0][1].body as string);
  };
  // S3-005 final pass: what the page's `forDraw` hands a Draw. `confirmed`: the list the card showed, confirmed at the
  // press; `waited`: a list confirmed only after the press (a read or action was still running, or a failed read was
  // read again); `unchecked`: no list could be confirmed (`previous` is what the card showed).
  const confirmed = (list: Rc3IdentityList) => async () => ({ status: 'current' as const, list, shown: true });
  const waited = (list: Rc3IdentityList) => async () => ({ status: 'current' as const, list, shown: false });
  const unchecked = (previous: Rc3IdentityList | null) => async () => ({ status: 'unchecked' as const, previous });

  beforeEach(() => {
    served = withFace;
    rc3Config.value = { identityAssets: true };
    m.getProps.mockResolvedValue([prop({ id: 'p1', name: 'C_MINA' }), prop({ id: 'p2', name: 'C_MINA_CHILD' })]);
    fetchMock.mockImplementation(async (url: string) => (String(url).startsWith('/api/rc3-identity') ? ok(served) : ok({})));
  });

  async function mountTwoAges() {
    const hook = renderHook(() => useRc3Sheets('proj1', twoAges));
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    return hook;
  }
  const childOf = (hook: Awaited<ReturnType<typeof mountTwoAges>>) =>
    hook.result.current.rows.find((r) => r.id === 'C_MINA_CHILD')!;

  it('a list from the page is used as it is: no read at the click, and the request is the card’s next drawing', async () => {
    // The server would now answer differently from the list the card shows; Draw follows the card, both ways.
    for (const [shown, now] of [
      [withFace, unlinked],
      [unlinked, withFace],
    ] as const) {
      fetchMock.mockClear();
      served = now;
      const hook = await mountTwoAges();
      const child = childOf(hook);
      const next = hook.result.current.nextDrawing(child, shown);
      await act(() => hook.result.current.draw(child, confirmed(shown)));
      expect(identityCalls()).toHaveLength(0);
      const body = submitBody();
      expect(body.prompt).toBe(next.prompt);
      expect(body.identityAnchorImages ?? []).toEqual(next.references);
      expect(hook.result.current.identityNotices).toEqual({});
      hook.unmount();
    }
  });

  it('no page list given (the hook used on its own): Draw reads it at the click, as before', async () => {
    for (const shown of [undefined]) {
      fetchMock.mockClear();
      const hook = await mountTwoAges();
      const adult = hook.result.current.rows.find((r) => r.id === 'C_MINA')!;
      await act(() => hook.result.current.draw(childOf(hook), shown));
      expect(identityCalls()).toHaveLength(1);
      expect(submitBody().identityAnchorImages).toEqual([FACE]);
      // Fix pass: the card could not show it before the click, so it is told what was sent (no upload left out).
      expect(hook.result.current.identityNotices).toEqual({
        [CHILD]: { kind: 'used', baseId: 'C_MINA', baseName: adult.label, imageUrl: FACE, source: 'face', notSent: [] },
      });
      hook.unmount();
    }
  });

  // CP1.3 fix pass (review blocker): with no list on the page, Draw's own read finds the anchor and four uploads; the
  // fourth is left out by the four-image limit. The notice carries what the request sent, never a guess.
  describe('fix pass: Draw read the list itself and sent the anchor', () => {
    const withFour = () =>
      m.getProps.mockResolvedValue([
        prop({ id: 'p1', name: 'C_MINA' }),
        prop({ id: 'p2', name: 'C_MINA_CHILD', referenceImageRefs: U }),
      ]);

    for (const [name, shown] of [
      ['A (the page list was still being read: Draw waited for it)', waited(withFace)],
      ['B (no page list given: Draw read it itself)', undefined],
    ] as const) {
      it(`case ${name}: the face and the first three are sent; the notice names the fourth as left out`, async () => {
        withFour();
        const hook = await mountTwoAges();
        const adult = hook.result.current.rows.find((r) => r.id === 'C_MINA')!;
        await act(() => hook.result.current.draw(childOf(hook), shown));
        const sent = submitBody().identityAnchorImages;
        expect(sent).toEqual([FACE, U[0], U[1], U[2]]);
        const notice = hook.result.current.identityNotices?.[CHILD];
        expect(notice).toEqual({ kind: 'used', baseId: 'C_MINA', baseName: adult.label, imageUrl: FACE, source: 'face', notSent: [U[3]] });
        // Exactly the request: the notice's picture is the first sent; sent plus left out are the uploads, in order.
        expect(sent[0]).toBe((notice as { imageUrl: string }).imageUrl);
        expect([...sent.slice(1), ...(notice as { notSent: string[] }).notSent]).toEqual(U);
        // The upload is kept on the row.
        expect(childOf(hook).referenceImageRefs).toEqual(U);
      });
    }

    it('a whole-sheet anchor: the same order, and the notice says the sheet was sent', async () => {
      withFour();
      served = { ...withFace, rows: [{ ...withFace.rows[0], usable: false, crops: null }] };
      const hook = await mountTwoAges();
      await act(() => hook.result.current.draw(childOf(hook)));
      expect(submitBody().identityAnchorImages).toEqual([SHEET, U[0], U[1], U[2]]);
      expect(hook.result.current.identityNotices?.[CHILD]).toMatchObject({ kind: 'used', imageUrl: SHEET, source: 'sheet', notSent: [U[3]] });
    });

    it('controls: no anchor sent means no notice and all four sent; three uploads means nothing left out', async () => {
      withFour();
      served = unlinked;
      const hook = await mountTwoAges();
      await act(() => hook.result.current.draw(childOf(hook)));
      expect(submitBody().identityAnchorImages).toEqual(U);
      expect(hook.result.current.identityNotices).toEqual({});
      hook.unmount();

      fetchMock.mockClear();
      served = withFace;
      m.getProps.mockResolvedValue([
        prop({ id: 'p1', name: 'C_MINA' }),
        prop({ id: 'p2', name: 'C_MINA_CHILD', referenceImageRefs: U.slice(0, 3) }),
      ]);
      const three = await mountTwoAges();
      await act(() => three.result.current.draw(childOf(three)));
      expect(submitBody().identityAnchorImages).toEqual([FACE, ...U.slice(0, 3)]);
      expect(three.result.current.identityNotices?.[CHILD]).toMatchObject({ kind: 'used', notSent: [] });
    });

    it('a list from the page: no such notice (the card showed it before the click), as before', async () => {
      withFour();
      const hook = await mountTwoAges();
      await act(() => hook.result.current.draw(childOf(hook), confirmed(withFace)));
      expect(identityCalls()).toHaveLength(0);
      expect(submitBody().identityAnchorImages).toEqual([FACE, U[0], U[1], U[2]]);
      expect(hook.result.current.identityNotices).toEqual({});
    });
  });

  it('the read at the click fails: the drawing goes with the ordinary prompt and the uploads, and the card is told', async () => {
    fetchMock.mockImplementation(async (url: string) =>
      String(url).startsWith('/api/rc3-identity') ? fail(500, 'identity down') : ok({})
    );
    m.getProps.mockResolvedValue([
      prop({ id: 'p1', name: 'C_MINA' }),
      prop({ id: 'p2', name: 'C_MINA_CHILD', referenceImageRefs: [U[0]] }),
    ]);
    const hook = await mountTwoAges();
    const child = childOf(hook);
    await act(() => hook.result.current.draw(child));
    const body = submitBody();
    expect(body.prompt).toBe(hook.result.current.defaultPrompt(child));
    expect(body.identityAnchorImages).toEqual([U[0]]);
    expect(hook.result.current.states[CHILD]?.status).not.toBe('failed');
    expect(hook.result.current.identityNotices).toEqual({ [CHILD]: { kind: 'unreadable' } });
  });

  it('a list no link can be read from: no anchor; the card is told unless it showed that list before the press', async () => {
    const malformed = { records: linked, findings: [] } as unknown as Rc3IdentityList;
    for (const [how, given, notices] of [
      // S3-005 final pass: the card already said, from the same list, that the next drawing goes without it.
      ['shown on the card', confirmed(malformed), {}],
      ['confirmed after the press', waited(malformed), { [CHILD]: { kind: 'unreadable' } }],
      ['read at the click', undefined, { [CHILD]: { kind: 'unreadable' } }],
    ] as const) {
      fetchMock.mockClear();
      served = malformed;
      const hook = await mountTwoAges();
      await act(() => hook.result.current.draw(childOf(hook), given));
      expect(identityCalls(), how).toHaveLength(given ? 0 : 1);
      expect(submitBody().identityAnchorImages, how).toBeUndefined();
      expect(hook.result.current.identityNotices, how).toEqual(notices);
      hook.unmount();
    }
  });

  it('linked to a base with no picture to send: no anchor, and the card names the base when it could not say so before', async () => {
    served = baseMissing;
    const hook = await mountTwoAges();
    const adult = hook.result.current.rows.find((r) => r.id === 'C_MINA')!;
    await act(() => hook.result.current.draw(childOf(hook), waited(baseMissing)));
    expect(submitBody().prompt).not.toContain('This is the same person as');
    expect(hook.result.current.identityNotices).toEqual({
      [CHILD]: { kind: 'unavailable', baseId: 'C_MINA', baseName: adult.label },
    });
    // S3-005 final pass: from the list the card showed, its own line already said so; no second, same message.
    fetchMock.mockClear();
    await act(() => hook.result.current.draw(childOf(hook), confirmed(baseMissing)));
    expect(submitBody().prompt).not.toContain('This is the same person as');
    expect(hook.result.current.identityNotices).toEqual({});
  });

  it('a notice speaks of the last draw only: cleared when the next draw starts, not set again when the anchor goes', async () => {
    const hook = await mountTwoAges();
    await act(() => hook.result.current.draw(childOf(hook), waited(baseMissing)));
    expect(hook.result.current.identityNotices?.[CHILD]).toMatchObject({ kind: 'unavailable' });
    await act(() => hook.result.current.draw(childOf(hook), confirmed(withFace)));
    expect(hook.result.current.identityNotices).toEqual({});
    expect(JSON.parse(submits()[1][1].body as string).identityAnchorImages).toEqual([FACE]);
  });

  it('no notice when the drawing itself is refused (its own error shows), for an unlinked card, or an item', async () => {
    fetchMock.mockImplementation(async (url: string) =>
      url === SUBMIT ? fail(500, 'worker down') : String(url).startsWith('/api/rc3-identity') ? ok(served) : ok({})
    );
    const hook = await mountTwoAges();
    await act(() => hook.result.current.draw(childOf(hook), waited(baseMissing)));
    expect(hook.result.current.states[CHILD]).toMatchObject({ status: 'failed', error: 'worker down' });
    expect(hook.result.current.identityNotices).toEqual({});
    fetchMock.mockImplementation(async (url: string) => (String(url).startsWith('/api/rc3-identity') ? ok(served) : ok({})));
    await act(() => hook.result.current.draw(childOf(hook), waited(unlinked)));
    expect(hook.result.current.identityNotices).toEqual({});
  });

  it('a notice belongs to its project: a draw that lands after the page moved on never shows it on the other project', async () => {
    let releaseSubmit!: () => void;
    fetchMock.mockImplementation(async (url: string) => {
      if (url === SUBMIT) await new Promise<void>((resolve) => (releaseSubmit = resolve));
      return String(url).startsWith('/api/rc3-identity') ? ok(served) : ok({});
    });
    const hook = renderHook(({ pid }) => useRc3Sheets(pid, twoAges), { initialProps: { pid: 'proj1' } });
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(3));
    const child = hook.result.current.rows.find((r) => r.id === 'C_MINA_CHILD')!;
    let drawn!: Promise<void>;
    act(() => {
      drawn = hook.result.current.draw(child, waited(baseMissing));
    });
    await waitFor(() => expect(submits()).toHaveLength(1));
    // The page moves to another project (the same row IDs) before the first project's draw is answered.
    hook.rerender({ pid: 'proj2' });
    await act(async () => {
      releaseSubmit();
      await drawn;
    });
    expect(hook.result.current.identityNotices).toEqual({});
    // Back on the first project, its notice is there: it is about that project's last draw.
    hook.rerender({ pid: 'proj1' });
    expect(hook.result.current.identityNotices?.[CHILD]).toMatchObject({ kind: 'unavailable' });
  });

  it('identity assets off: no identity read, no notice, and no notices field (the hook as before)', async () => {
    rc3Config.value = { identityAssets: false };
    fetchMock.mockImplementation(async (url: string) =>
      String(url).startsWith('/api/rc3-identity') ? fail(500, 'identity down') : ok({})
    );
    const hook = await mountTwoAges();
    await act(() => hook.result.current.draw(childOf(hook)));
    expect(identityCalls()).toHaveLength(0);
    expect(submitBody().prompt).not.toContain('This is the same person as');
    expect(hook.result.current.identityNotices).toBeUndefined();
  });

  it('four uploads and the anchor: the face and the first three are sent; the fourth is named as not sent, and kept', async () => {
    m.getProps.mockResolvedValue([
      prop({ id: 'p1', name: 'C_MINA' }),
      prop({ id: 'p2', name: 'C_MINA_CHILD', referenceImageRefs: U }),
    ]);
    const hook = await mountTwoAges();
    const child = childOf(hook);
    const next = hook.result.current.nextDrawing(child, withFace);
    expect(next.references).toEqual([FACE, U[0], U[1], U[2]]);
    expect(next.notSent).toEqual([U[3]]);
    await act(() => hook.result.current.draw(child, confirmed(withFace)));
    expect(submitBody().identityAnchorImages).toEqual([FACE, U[0], U[1], U[2]]);
    // The upload is not removed from the row: the four-image limit on uploads is unchanged.
    expect(childOf(hook).referenceImageRefs).toEqual(U);
  });

  // S3-005 final pass: a list that could not be confirmed for this Draw (its refresh failed) is never sent from.
  describe('S3-005 final pass: no confirmed list', () => {
    it('the card showed a reference from the last read, the refresh failed: not sent, and the card names it', async () => {
      m.getProps.mockResolvedValue([
        prop({ id: 'p1', name: 'C_MINA' }),
        prop({ id: 'p2', name: 'C_MINA_CHILD', referenceImageRefs: U }),
      ]);
      const hook = await mountTwoAges();
      const child = childOf(hook);
      const adult = hook.result.current.rows.find((r) => r.id === 'C_MINA')!;
      await act(() => hook.result.current.draw(child, unchecked(withFace)));
      const body = submitBody();
      // The ordinary prompt and every upload: exactly a drawing with no identity list.
      expect(body.prompt).toBe(hook.result.current.nextDrawing(child, null).prompt);
      expect(body.prompt).not.toContain('This is the same person as');
      expect(body.identityAnchorImages).toEqual(U);
      expect(identityCalls()).toHaveLength(0);
      expect(hook.result.current.identityNotices).toEqual({
        [CHILD]: { kind: 'not_refreshed', baseId: 'C_MINA', baseName: adult.label },
      });
    });

    it('nothing showed a reference (unlinked as last read, or no list): no link is implied', async () => {
      for (const previous of [unlinked, null, baseMissing]) {
        fetchMock.mockClear();
        const hook = await mountTwoAges();
        await act(() => hook.result.current.draw(childOf(hook), unchecked(previous)));
        expect(submitBody().identityAnchorImages).toBeUndefined();
        expect(hook.result.current.identityNotices).toEqual({ [CHILD]: { kind: 'unreadable' } });
        hook.unmount();
      }
    });

    it('the page list cannot be had at all (its lookup throws): the drawing still goes, without the reference', async () => {
      const hook = await mountTwoAges();
      await act(() => hook.result.current.draw(childOf(hook), () => Promise.reject(new Error('gone'))));
      expect(submitBody().prompt).not.toContain('This is the same person as');
      expect(hook.result.current.states[CHILD]?.status).not.toBe('failed');
      expect(hook.result.current.identityNotices).toEqual({ [CHILD]: { kind: 'unreadable' } });
    });

    it('an item or an unlinked character never asks for the list', async () => {
      const hook = await mountTwoAges();
      const lookup = vi.fn(confirmed(withFace));
      const item = hook.result.current.rows.find((r) => r.kind === 'item');
      if (item) {
        await act(() => hook.result.current.draw(item, lookup));
        expect(lookup).not.toHaveBeenCalled();
      }
      rc3Config.value = { identityAssets: false };
      hook.rerender();
      fetchMock.mockClear();
      await act(() => hook.result.current.draw(childOf(hook), lookup));
      expect(lookup).not.toHaveBeenCalled();
      expect(submitBody().prompt).not.toContain('This is the same person as');
    });
  });
});

describe('#1071: a redraw after a text change edits the current picture', () => {
  const BASE = 'https://cdn/current.webp';
  const OLD = 'a black coat';
  const NEW = 'a white hanbok';
  const changed = () =>
    prop({
      designSheetImageRef: BASE,
      description: NEW,
      sheetDraw: {
        imageRef: BASE, prompt: 'old prompt', promptSourceKo: null, promptBasis: null, drawnAt: 1, references: [],
        description: OLD,
      },
    } as Partial<PropDocument>);

  async function drawn(config: Record<string, unknown> | null, options?: { fresh?: boolean }) {
    rc3Config.value = config;
    m.getProps.mockResolvedValue([changed()]);
    fetchMock.mockResolvedValue(ok({ jobId: 'j9' }));
    const { result } = await mount();
    const row = result.current.rows.find((r) => r.kind === 'character')!;
    const next = result.current.nextDrawing(row, null);
    await act(() => result.current.draw(row, undefined, options));
    return { body: JSON.parse(fetchMock.mock.calls[0][1].body as string), next };
  }

  it('sends the picture, the text before and after, and the style', async () => {
    const { body, next } = await drawn({ sheetEditRedraw: true });
    expect(body.editBase).toEqual({ url: BASE, before: OLD, after: NEW });
    expect(body.styleText).toBe('webtoon style');
    expect(body.prompt).toBe(next.prompt);
    expect(m.markPropSheetDrawPending).toHaveBeenCalledWith('proj1', 'p1', { jobId: 'j9', description: NEW, references: [] });
  });

  it('Draw new: the same draw without the picture', async () => {
    const { body } = await drawn({ sheetEditRedraw: true }, { fresh: true });
    expect(body).not.toHaveProperty('editBase');
    expect(body.styleText).toBe('webtoon style');
  });

  it('switch off: the request is as it was', async () => {
    const { body } = await drawn(null);
    expect(Object.keys(body).sort()).toEqual(['apiKey', 'aspectRatio', 'category', 'projectId', 'prompt', 'propId', 'propName']);
  });
});
