// @vitest-environment jsdom
/**
 * 12-17 (OpenAI migration): the pages that read an adult (NSFW) project's panels mark their requests with the
 * X-Mithril-Adult header, so the server keeps them on Gemini. The mark is a header only: the request body is
 * byte-identical whether the project is adult or not, and nothing is added when the flag is false or unknown.
 * No network: fetch and the Firestore/S3 services are stand-ins. Invented story material only.
 */
import fs from 'fs';
import path from 'path';
import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ADULT_HEADER, withAdultHeader } from '@/lib/ai/adultRequest';
import { isAdultRequest } from '@/lib/ai/routing';

const meta = vi.hoisted(() => ({ getPanelColorizerMeta: vi.fn() }));
vi.mock('@/components/Mithril/services/firestore/panelColorizer', () => ({
  getPanelColorizerMeta: meta.getPanelColorizerMeta,
  saveCharacterRoster: vi.fn(),
  updateCharacterPaletteColors: vi.fn(async () => undefined),
  updateCharacterSheetUrl: vi.fn(),
}));
vi.mock('@/components/Mithril/services/firestore/imageSplitter', () => ({ updateCharacterIdsAcrossPanels: vi.fn() }));
vi.mock('@/components/Mithril/services/s3/images', () => ({
  uploadI2VCharacterRefImage: vi.fn(),
  uploadI2VCharacterSheetImage: vi.fn(),
  deleteI2VCharacterSheetImage: vi.fn(),
}));
vi.mock('@/components/Mithril/CostContext', () => ({ useCostTracker: () => ({ trackImageGeneration: vi.fn() }) }));
vi.mock('@/components/Mithril/services/firestore', () => ({ recordPromptProvenance: vi.fn(async () => undefined) }));

import { useCharacterRoster } from '@/components/Mithril/ImageToVideo/CharacterDesigner/useCharacterRoster';

describe('withAdultHeader', () => {
  it('adds X-Mithril-Adult: 1 only when the flag is true; otherwise the same headers object', () => {
    const base = { 'Content-Type': 'application/json' };
    expect(withAdultHeader(base, true)).toEqual({ 'Content-Type': 'application/json', 'X-Mithril-Adult': '1' });
    expect(withAdultHeader(base, false)).toBe(base);
    expect(withAdultHeader(base, undefined)).toBe(base);
    expect(withAdultHeader(base, null)).toBe(base);
    expect(base).toEqual({ 'Content-Type': 'application/json' }); // never mutated
  });

  it('the server reads the mark the client sends', () => {
    expect(ADULT_HEADER).toBe('X-Mithril-Adult');
    expect(isAdultRequest(new Headers(withAdultHeader({}, true)), {})).toBe(true);
    expect(isAdultRequest(new Headers(withAdultHeader({}, false)), {})).toBe(false);
  });
});

describe('useCharacterRoster.suggestPalette', () => {
  type Sent = { url: string; init?: RequestInit };
  let sent: Sent[] = [];

  beforeEach(() => {
    sent = [];
    meta.getPanelColorizerMeta.mockResolvedValue({
      characterPalettes: [{ id: 'CHAR_001', name: 'Haneul', description: 'ferry clerk, red scarf', referenceS3Url: 'https://s3.test/ref.png' }],
    });
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        sent.push({ url, init });
        if (url.startsWith('/api/mithril/s3/proxy')) return { blob: async () => new Blob(['png-bytes'], { type: 'image/png' }) };
        return new Response(JSON.stringify({ success: true, palettes: [] }), { status: 200 });
      })
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  async function suggest(isNsfw?: boolean) {
    sent = [];
    const params = { projectId: 'p1', pages: [], cropPanelFromSource: vi.fn(), customApiKey: undefined, toast: vi.fn() };
    const { result } = renderHook(() => useCharacterRoster(isNsfw === undefined ? params : { ...params, isNsfw }));
    await act(async () => {
      await result.current.reloadRoster();
    });
    await act(async () => {
      await result.current.suggestPalette();
    });
    const call = sent.find((s) => s.url === '/api/manga/suggest-palette');
    expect(call).toBeDefined();
    return call!.init!;
  }

  it('an adult project sends the header; the body is the same as for any project', async () => {
    const adult = await suggest(true);
    const plain = await suggest(false);
    const unknown = await suggest(undefined);
    expect(adult.headers).toEqual({ 'Content-Type': 'application/json', 'X-Mithril-Adult': '1' });
    expect(plain.headers).toEqual({ 'Content-Type': 'application/json' });
    expect(unknown.headers).toEqual({ 'Content-Type': 'application/json' });
    expect(adult.body).toBe(plain.body);
    expect(unknown.body).toBe(plain.body);
    expect(String(plain.body)).not.toContain('isNsfw');
  });
});

/**
 * The other four call sites need a whole page (contexts, jobs, Firestore) to render, so their wiring is checked in
 * the source: each fetch to a moved route marks the request with the page's adult flag, and its body never carries
 * the flag.
 */
describe('call-site wiring', () => {
  const root = path.resolve(__dirname, '..', '..');
  const read = (rel: string) => fs.readFileSync(path.join(root, rel), 'utf8');

  function fetchCall(source: string, url: string): string {
    const start = source.indexOf(`fetch(${url}`);
    expect(start, `fetch(${url}`).toBeGreaterThan(-1);
    expect(source.indexOf(`fetch(${url}`, start + 1), `a second fetch(${url}`).toBe(-1);
    return source.slice(start, source.indexOf('});', start));
  }

  it.each([
    ['ImageToVideo/CharacterDesigner/useCharacterDesigner.ts', "'/api/manga/extract-characters'", 'isNsfw'],
    ['ImageToVideo/CharacterDesigner/useCharacterDesigner.ts', "'/api/manga/suggest-palette'", 'isNsfw'],
    ['ImageToVideo/CharacterDesigner/useCharacterRoster.ts', "'/api/manga/suggest-palette'", 'isNsfw'],
    ['ImageToVideo/ImageToScriptWriter/useScriptWriter.ts', "'/api/manga/split-start-end'", 'isNsfw'],
    ['NsfwImageGenerator/index.tsx', '"/api/nano_banana"', 'true'],
  ])('%s %s: header marked with %s, body unchanged', (file, url, flag) => {
    const call = fetchCall(read(file), url);
    expect(call).toMatch(new RegExp(`headers: withAdultHeader\\(\\{ ["']Content-Type["']: ["']application/json["'] \\}, ${flag}\\)`));
    expect(call.slice(call.indexOf('body:'))).not.toContain('isNsfw');
  });

  it('each page takes the flag from the project type', () => {
    expect(read('ImageToVideo/CharacterDesigner/index.tsx')).toContain('isNsfw: getProjectTypeConfig(projectType).isNsfw,');
    expect(read('ImageToVideo/ImageToScriptWriter/useScriptWriter.ts')).toContain(
      'const isNsfw = getProjectTypeConfig(projectType).isNsfw;'
    );
    expect(read('ImageToVideo/CharacterDesigner/useCharacterDesigner.ts')).toMatch(/useCharacterRoster\(\{[^}]*isNsfw,\s*\}\)/);
  });
});
