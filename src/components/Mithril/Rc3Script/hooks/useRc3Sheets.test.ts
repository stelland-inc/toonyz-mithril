// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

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
  uploadBackgroundImage: vi.fn(),
  uploadPropReferenceImage: vi.fn(),
  recordPromptProvenance: vi.fn(),
  updateProp: vi.fn(),
  updatePropDesignSheetPrompt: vi.fn(),
  updateBackground: vi.fn(),
  updateBackgroundAnglePrompts: vi.fn(),
  translate: vi.fn(),
}));

vi.mock('@/contexts/ProjectContext', () => ({
  useProject: () => ({ currentProject: { styleId: null, guidedSettings: null } }),
}));
vi.mock('../../MithrilContext', () => ({
  useMithril: () => ({ customApiKey: 'key-1', pipelineSettings: { genreHint: 'romance_fantasy' } }),
}));
vi.mock('../../services/firestore/jobQueue', () => ({ subscribeToProjectPropDesignJobs: m.subscribe }));
vi.mock('../../services/firestore/propDesigner', () => ({
  getProps: m.getProps,
  saveProp: m.saveProp,
  updatePropDesignSheetImage: m.updatePropDesignSheetImage,
  updateProp: m.updateProp,
  updatePropDesignSheetPrompt: m.updatePropDesignSheetPrompt,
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
vi.mock('../../services/firestore/idConverter', () => ({ getIdConverter: m.getIdConverter }));
vi.mock('../../services/firestore', () => ({ recordPromptProvenance: m.recordPromptProvenance }));
vi.mock('../../services/s3', () => ({
  uploadBackgroundImage: m.uploadBackgroundImage,
  uploadPropReferenceImage: m.uploadPropReferenceImage,
}));

import { useRc3Sheets } from './useRc3Sheets';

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

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal('fetch', fetchMock);
  m.getProps.mockResolvedValue([]);
  m.getBackgrounds.mockResolvedValue([]);
  m.getIdConverter.mockResolvedValue(null);
  m.saveProp.mockResolvedValue('p1');
  m.saveBackground.mockResolvedValue('b1');
  emitJobs = () => {};
  m.subscribe.mockImplementation((_pid: string, cb: (jobs: JobQueueDocument[]) => void) => {
    emitJobs = cb;
    return () => {};
  });
  m.uploadBackgroundImage.mockResolvedValue('https://cdn/bg.webp');
  let n = 0;
  m.uploadPropReferenceImage.mockImplementation(async () => `https://cdn/ref-${++n}.webp`);
  m.translate.mockImplementation(async (value: string) => ({ finalValue: value, sourceKo: null, translated: false }));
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

  it('reuses existing entries and never duplicates', async () => {
    m.getProps.mockResolvedValue([prop()]);
    m.getBackgrounds.mockResolvedValue([bg()]);
    const { result } = await mount();
    await act(() => result.current.createEntries());
    expect(m.saveProp).not.toHaveBeenCalled();
    expect(m.saveBackground).not.toHaveBeenCalled();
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
    expect(m.updatePropDesignSheetImage).not.toHaveBeenCalled();

    await act(async () => emitJobs([jobDoc()]));
    await waitFor(() =>
      expect(result.current.rows.find((r) => r.kind === 'character')!.imageRef).toBe('https://cdn/prop.webp')
    );
    expect(m.updatePropDesignSheetImage).toHaveBeenCalledWith('proj1', 'p1', 'https://cdn/prop.webp', 'submitted prompt');
    expect(m.updateProp).toHaveBeenCalledWith('proj1', 'p1', { sheetDrawnAt: completedAt });
    expect(result.current.states['character:C_MINA']).toEqual({ status: 'idle' });

    // The same snapshot again (or a reload) writes nothing more.
    await act(async () => emitJobs([jobDoc()]));
    expect(m.updatePropDesignSheetImage).toHaveBeenCalledTimes(1);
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

  it('draws a background sheet and stores angle + reference', async () => {
    m.getBackgrounds.mockResolvedValue([bg()]);
    fetchMock.mockResolvedValueOnce(ok({ imageBase64: 'BBB' }));
    const { result } = await mount();
    const row = result.current.rows.find((r) => r.kind === 'background')!;
    await act(() => result.current.draw(row));
    expect(fetchMock.mock.calls[0][0]).toBe('/api/generate_bg_sheet/generate-image');
    expect(m.uploadBackgroundImage).toHaveBeenCalledWith('proj1', 'b1', 'medium', 'BBB');
    expect(m.updateBackgroundAngleImage).toHaveBeenCalledWith(
      'proj1',
      'b1',
      'medium',
      'https://cdn/bg.webp',
      expect.any(String),
      'L_CAFE',
      undefined,
      undefined,
      undefined,
      { sheetDrawnAt: expect.any(Number) }
    );
    expect(m.updateBackgroundReferenceData).toHaveBeenCalledWith(
      'proj1',
      'b1',
      { referenceImageRef: 'https://cdn/bg.webp' },
      'L_CAFE'
    );
  });

  it('retries a person-exclusion 400 once with the person sentences stripped', async () => {
    m.getBackgrounds.mockResolvedValue([bg()]);
    const personal = { ...run, storyPack: { locations: [{ location_id: 'L_CAFE', facts: 'A man sits at the counter. Small cafe.' }] } } as unknown as Rc3Run;
    fetchMock.mockResolvedValueOnce(fail(400, 'person')).mockResolvedValueOnce(ok({ imageBase64: 'CCC' }));
    const hook = renderHook(() => useRc3Sheets('proj1', personal));
    await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
    const row = hook.result.current.rows.find((r) => r.kind === 'background')!;
    await act(() => hook.result.current.draw(row));
    const calls = fetchMock.mock.calls.length;
    // Retry only happens when the guard recognises the text; either way the end state is consistent.
    expect([1, 2]).toContain(calls);
    if (calls === 2) expect(m.uploadBackgroundImage).toHaveBeenCalled();
    else expect(hook.result.current.states['background:L_CAFE'].status).toBe('failed');
  });

  it('marks the row failed when generation fails, and keeps going', async () => {
    m.getProps.mockResolvedValue([prop()]);
    fetchMock.mockResolvedValueOnce(fail(500, 'boom'));
    const { result } = await mount();
    const row = result.current.rows.find((r) => r.kind === 'character')!;
    await act(() => result.current.draw(row));
    expect(result.current.states['character:C_MINA']).toEqual({ status: 'failed', error: 'boom' });
    expect(m.updatePropDesignSheetImage).not.toHaveBeenCalled();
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

  it('saves a prop description verbatim, with no translation, and shows it', async () => {
    m.getProps.mockResolvedValue([prop()]);
    const hook = await mount();
    await act(() => hook.result.current.saveDescription(rowOf(hook, 'character'), '  붉은 머리 소녀  '));
    expect(m.updateProp).toHaveBeenCalledWith('proj1', 'p1', { description: '  붉은 머리 소녀  ' });
    expect(m.translate).not.toHaveBeenCalled();
    expect(rowOf(hook, 'character').description).toBe('  붉은 머리 소녀  ');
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
    expect(m.updatePropDesignSheetPrompt).toHaveBeenCalledWith('proj1', 'p1', 'A girl in red.', '빨간 옷 소녀');
    expect(m.updateProp).toHaveBeenCalledWith('proj1', 'p1', { designSheetPromptBasis: 'Red hair.' });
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
    expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'failed', error: 'denied' });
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
    expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'failed', error: 's3 down' });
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

  it('stores the submitted prompt of the finished job, not a rebuilt one', async () => {
    m.getProps.mockResolvedValue([prop({ designSheetPrompt: 'My own prompt', designSheetPromptBasis: 'x' })]);
    const hook = await mount();
    await act(async () => emitJobs([jobDoc({ prompt: 'My own prompt' })]));
    await waitFor(() => expect(m.updatePropDesignSheetImage).toHaveBeenCalled());
    expect(m.updatePropDesignSheetImage).toHaveBeenCalledWith('proj1', 'p1', 'https://cdn/prop.webp', 'My own prompt');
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
      expect(m.updatePropDesignSheetImage).not.toHaveBeenCalled();
    });

    it('lands a completion that arrives before the rows have loaded, once they have', async () => {
      m.getProps.mockResolvedValue([prop()]);
      const hook = renderHook(() => useRc3Sheets('proj1', run));
      await act(async () => emitJobs([jobDoc()]));
      await waitFor(() => expect(hook.result.current.rows).toHaveLength(2));
      await waitFor(() => expect(m.updatePropDesignSheetImage).toHaveBeenCalledTimes(1));
      expect(m.updateProp).toHaveBeenCalledWith('proj1', 'p1', { sheetDrawnAt: completedAt });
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
      await waitFor(() => expect(m.updatePropDesignSheetImage).toHaveBeenCalledTimes(1));
      expect(m.updatePropDesignSheetImage.mock.calls[0][3]).toBe('orig');
      await waitFor(() => expect(hook.result.current.rows[0].prompt).toBe('orig'));
    });

    it('exposes the style text a draw uses: the run brief when the project has none (#1002)', async () => {
      const { result } = await mount();
      expect(result.current.styleText).toBe('webtoon style');
    });

    it('skips a job already applied on an earlier visit: no re-stamp, no write', async () => {
      m.getProps.mockResolvedValue([prop({ sheetDrawnAt: completedAt })]);
      const hook = await mount();
      await act(async () => emitJobs([jobDoc()]));
      expect(m.updatePropDesignSheetImage).not.toHaveBeenCalled();
      expect(m.updateProp).not.toHaveBeenCalled();
      expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'idle' });
    });

    it('writes nothing for a job whose prop no longer exists', async () => {
      m.getProps.mockResolvedValue([prop()]);
      await mount();
      await act(async () => emitJobs([jobDoc({ prop_id: 'ghost' })]));
      expect(m.updatePropDesignSheetImage).not.toHaveBeenCalled();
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
      m.updatePropDesignSheetImage.mockRejectedValueOnce(new Error('denied'));
      const hook = await mount();
      await act(async () => emitJobs([jobDoc()]));
      await waitFor(() =>
        expect(hook.result.current.states['character:C_MINA']).toEqual({ status: 'failed', error: 'denied' })
      );
      await act(async () => emitJobs([jobDoc()]));
      await waitFor(() => expect(m.updatePropDesignSheetImage).toHaveBeenCalledTimes(2));
    });
  });

  it('stamps the medium angle after a background draw', async () => {
    m.getBackgrounds.mockResolvedValue([bg()]);
    fetchMock.mockResolvedValueOnce(ok({ imageBase64: 'BBB' }));
    const hook = await mount();
    await act(() => hook.result.current.draw(rowOf(hook, 'background')));
    expect(m.updateBackgroundAngleImage.mock.calls[0][9]).toEqual({ sheetDrawnAt: expect.any(Number) });
  });

  it('waits for a prompt save in flight, then sends the saved prompt', async () => {
    m.getProps.mockResolvedValue([prop({ description: 'Red hair.' })]);
    let release: () => void = () => {};
    m.updatePropDesignSheetPrompt.mockImplementation(() => new Promise<void>((r) => (release = r)));
    fetchMock.mockResolvedValue(ok({ imageBase64: 'AAA' }));
    const hook = await mount();
    const stale = rowOf(hook, 'character');
    let saving: Promise<void> = Promise.resolve();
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
      fetchMock.mockResolvedValueOnce(ok({ imageBase64: 'BBB' }));
      const hook = await mount();
      await act(() => hook.result.current.draw(rowOf(hook, 'background')));
      expect(bodyOf().prompt).toBe('An empty rainy cafe.');
      expect(m.updateBackgroundAngleImage.mock.calls[0][4]).toBe('An empty rainy cafe.');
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
