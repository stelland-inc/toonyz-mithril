import { describe, expect, it } from 'vitest';

import type { PanelPick } from '../../Comic/comicPanels';
import { rc3NextDrawing, type Rc3NextDrawingContext } from './nextDrawing';
import { drawFromPending, normalizeDraw } from './sheetHistory';
import { rc3PropSheetPrompt, rc3RecordSheetPrompt } from './sheetPrompt';
import { buildRc3SheetRows, type Rc3SheetRow } from './sheets';

const row = (extra: Partial<Rc3SheetRow> = {}) =>
  ({ kind: 'character', id: 'C_A', label: '아론', description: 'red jacket', referenceImageRefs: [], prompt: null, promptBasis: null, currentDraw: null, ...extra }) as Rc3SheetRow;
const pick = (n: number): PanelPick => ({ pageId: `p${n}`, box: [0, 0, 1, 1], url: `panel${n}` });
const promptCtx = { style: 'webtoon', genre: 'fantasy', identityAssets: true };
const ctx = (extra: Partial<Rc3NextDrawingContext> = {}): Rc3NextDrawingContext => ({
  defaultPrompt: (anchor, fromPanels) => rc3PropSheetPrompt(row(), anchor, { ...promptCtx, fromPanels }),
  identityAssets: false, identityList: null, baseNames: {}, maxReferences: 4, ...extra,
});
const anchor = { imageUrl: 'base', sentence: 'Same person.', baseId: 'C_B', baseName: 'B', source: 'sheet' as const };

describe('pictures sent (E8, P7)', () => {
  it('sends base, uploads, then panels, four at most, and says which are left out', () => {
    const rooms: number[] = [];
    const next = rc3NextDrawing(row({ referenceImageRefs: ['up1', 'up2'] }), ctx({
      seriesAnchor: anchor,
      panels: (room) => (rooms.push(room), [pick(1), pick(2)]),
    }));
    expect(rooms).toEqual([1]);
    expect(next.references).toEqual(['base', 'up1', 'up2', 'panel1']);
    expect(next.panels).toEqual([pick(1), pick(2)]);
    expect(next.panelRefs).toEqual(['panel1']);
    expect(next.prompt).toContain('The last 1 identity pictures are panels of the original webtoon showing 아론.');
    expect(next.prompt).not.toContain('supplied identity anchor image');
    expect(next.prompt.endsWith('Same person.')).toBe(true);
  });

  it('is unchanged without panels', () => {
    const plain = rc3NextDrawing(row({ referenceImageRefs: ['up1'] }), ctx());
    const none = rc3NextDrawing(row({ referenceImageRefs: ['up1'] }), ctx({ panels: () => [] }));
    expect(none).toEqual(plain);
    expect(plain.prompt).toContain('come only from the character description');
  });

  it("sends a person's edited prompt as written", () => {
    const next = rc3NextDrawing(row({ prompt: 'mine', promptBasis: 'x' }), ctx({ panels: () => [pick(1)] }));
    expect(next.prompt).toBe('mine');
    expect(next.references).toEqual(['panel1']);
  });

  it('draws fresh when the panels changed, and edits when they did not', () => {
    const drawnFrom = (panels: string[]) =>
      row({ currentDraw: { imageRef: 'now', description: 'blue jacket', panels } as Rc3SheetRow['currentDraw'] });
    const next = (from: string[]) => rc3NextDrawing(drawnFrom(from), ctx({ editRedraw: true, panels: () => [pick(1)] }));
    expect(next(['panel1']).edit?.baseUrl).toBe('now');
    expect(next(['panel9']).edit).toBeNull();
    expect(next([]).edit).toBeNull();
    expect(rc3NextDrawing(drawnFrom(['panel1']), ctx({ editRedraw: true })).edit).toBeNull();
  });
});

describe('the panel prompt (E18)', () => {
  const rule = "identity pictures are panels of the original webtoon showing 아론. Draw exactly this person: the same face, hair, body, clothes, accessories and colours. Where the description differs from the panels, follow the panels. Use the description only for what the panels do not show. Do not copy the panels' pose, framing, background, speech bubbles, lettering or effects.";
  const fromPanels = { count: 3, others: 0 };

  it('replaces the description-only rule, for a card and for an approved look', () => {
    for (const prompt of [
      rc3PropSheetPrompt(row(), false, { ...promptCtx, fromPanels }),
      rc3RecordSheetPrompt(row(), false, { ...promptCtx, fromPanels }, 'look'),
    ]) {
      expect(prompt).toContain(`The ${rule}`);
      expect(prompt).not.toContain('come only from the character description');
      expect(prompt).toContain('Style reference images inform art style only');
    }
  });

  it('leaves "face" out for a hidden face', () => {
    const prompt = rc3PropSheetPrompt(row(), false, { ...promptCtx, faceHidden: true, fromPanels });
    expect(prompt).toContain('the same hair, body, clothes');
    expect(prompt).toContain("face is NEVER shown");
  });
});

describe('what is kept (P5, P8)', () => {
  it('keeps the panels with the drawing', () => {
    const fallback = { description: null, references: [] };
    expect(drawFromPending({ jobId: 'j', description: 'd', references: [], panels: ['a'] }, 'j', fallback).panels).toEqual(['a']);
    expect(normalizeDraw({ imageRef: 'x', panels: ['a'] })?.panels).toEqual(['a']);
    expect(normalizeDraw({ imageRef: 'x' })).not.toHaveProperty('panels');
  });

  it("reads a person's match and picks back onto the row", () => {
    const comicPanels = [{ pageId: 'p', box: [0, 0, 1, 1], url: 'u' }];
    const [built] = buildRc3SheetRows({
      script: { scenes: [{ beats: [{ actor_refs: ['C_A'] }] }] },
      storyPack: null, glossary: null, backgrounds: [],
      props: [{ id: 'd', name: 'C_A', category: 'character', comicRosterId: '', comicPanels } as never],
    });
    expect(built).toMatchObject({ comicRosterId: '', comicPanels });
  });
});
