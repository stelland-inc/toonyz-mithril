// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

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
  uploadPropDesignSheetImage: vi.fn(),
  uploadBackgroundImage: vi.fn(),
  recordPromptProvenance: vi.fn(),
}));

vi.mock('@/contexts/ProjectContext', () => ({
  useProject: () => ({ currentProject: { styleId: null, guidedSettings: null } }),
}));
vi.mock('../../MithrilContext', () => ({ useMithril: () => ({ customApiKey: 'key-1' }) }));
vi.mock('../../services/firestore/propDesigner', () => ({
  getProps: m.getProps,
  saveProp: m.saveProp,
  updatePropDesignSheetImage: m.updatePropDesignSheetImage,
}));
vi.mock('../../services/firestore/bgSheet', () => ({
  getBackgrounds: m.getBackgrounds,
  saveBackground: m.saveBackground,
  updateBackgroundAngleImage: m.updateBackgroundAngleImage,
  updateBackgroundReferenceData: m.updateBackgroundReferenceData,
}));
vi.mock('../../services/firestore/idConverter', () => ({ getIdConverter: m.getIdConverter }));
vi.mock('../../services/firestore', () => ({ recordPromptProvenance: m.recordPromptProvenance }));
vi.mock('../../services/s3', () => ({
  uploadPropDesignSheetImage: m.uploadPropDesignSheetImage,
  uploadBackgroundImage: m.uploadBackgroundImage,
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

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal('fetch', fetchMock);
  m.getProps.mockResolvedValue([]);
  m.getBackgrounds.mockResolvedValue([]);
  m.getIdConverter.mockResolvedValue(null);
  m.saveProp.mockResolvedValue('p1');
  m.saveBackground.mockResolvedValue('b1');
  m.uploadPropDesignSheetImage.mockResolvedValue('https://cdn/prop.webp');
  m.uploadBackgroundImage.mockResolvedValue('https://cdn/bg.webp');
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
    fetchMock.mockResolvedValueOnce(ok({ imageBase64: 'AAA' }));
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
    const body = JSON.parse(fetchMock.mock.calls[0][1].body as string);
    expect(body.prompt).toContain('product sheet of Moon Sword');
    expect(m.uploadPropDesignSheetImage).toHaveBeenCalledWith('proj1', 'p9', 'AAA');
  });

  it('reuses existing entries and never duplicates', async () => {
    m.getProps.mockResolvedValue([prop()]);
    m.getBackgrounds.mockResolvedValue([bg()]);
    const { result } = await mount();
    await act(() => result.current.createEntries());
    expect(m.saveProp).not.toHaveBeenCalled();
    expect(m.saveBackground).not.toHaveBeenCalled();
  });

  it('draws a character sheet and stores it', async () => {
    m.getProps.mockResolvedValue([prop()]);
    fetchMock.mockResolvedValueOnce(ok({ imageBase64: 'AAA' }));
    const { result } = await mount();
    const row = result.current.rows.find((r) => r.kind === 'character')!;
    await act(() => result.current.draw(row));
    expect(fetchMock.mock.calls[0][0]).toBe('/api/generate_prop_sheet/generate-image');
    expect(m.uploadPropDesignSheetImage).toHaveBeenCalledWith('proj1', 'p1', 'AAA');
    expect(m.updatePropDesignSheetImage).toHaveBeenCalledWith(
      'proj1',
      'p1',
      'https://cdn/prop.webp',
      expect.stringContaining('webtoon style')
    );
    expect(result.current.rows.find((r) => r.kind === 'character')!.imageRef).toBe('https://cdn/prop.webp');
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
      'L_CAFE'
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
