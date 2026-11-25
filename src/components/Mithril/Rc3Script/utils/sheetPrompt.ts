import { sheetLookText, type LeftOutPart } from '@/lib/rc3/sheetLook';
import { getCharacterDesignSheetPrompt, getObjectDesignSheetPrompt } from '../../PropDesigner/types';
import type { IdConverterEntity, Rc3Run } from '../../services/firestore/types';
import type { Rc3SheetRow } from './sheets';

/** What the sheets step builds a character or item sheet prompt from, besides the row. */
export interface Rc3PropSheetPromptContext {
  /** The style text a draw uses (the project's, else the run brief's). */
  style: string;
  /** The genre label (`rc3GenreLabel`). */
  genre: string;
  /** Audit P1.3 (VIS-04): identity assets on, so the sheet carries no printed text. */
  identityAssets: boolean;
  /**
   * Step 3 M0 (S3-004 b): a character's description leaves out its personality-only and scene-only parts
   * (`sheetLookText`). The server's `step3SheetPromptGuard`; off until a paid check (PV-1) passes.
   */
  leaveOutNonLook?: boolean;
  /**
   * The text the story gave this character (`rc3CharacterSourceText`). The guard reads only that text: a
   * description the PD typed or edited is the PD's own, and is sent as written.
   */
  sourceDescription?: string | null;
}

/**
 * The default prompt of a character or item sheet (#1001 D8, D2; audit P1.3), as the sheets step's `defaultPrompt`
 * built it inline before Step 3 M0. Without `leaveOutNonLook` it is byte-identical to that (S3-008 golden).
 */
export function rc3PropSheetPrompt(row: Rc3SheetRow, anchor: boolean, ctx: Rc3PropSheetPromptContext): string {
  const { style, genre } = ctx;
  const description = guardApplies(row, ctx) ? sheetLookText(row.description).text : row.description;
  const prop = { name: row.label, description };
  // The object template already has its own `Style:` slot (#1001 D8).
  if (row.kind === 'item') return getObjectDesignSheetPrompt(prop, genre, style);
  // Uploaded references travel as identity anchors, so the box shows the anchor sentence (D2).
  // Audit P1.3 (VIS-04): with identity assets on, the sheet carries no printed text.
  const base = getCharacterDesignSheetPrompt(
    prop, genre, style, anchor || row.referenceImageRefs.length > 0, Boolean(ctx.identityAssets)
  );
  return style ? `${base} Style: ${style}` : base;
}

/** The guard reads only a character's own story text (never a description the PD typed), and only when it is on. */
function guardApplies(row: Rc3SheetRow, ctx: Pick<Rc3PropSheetPromptContext, 'leaveOutNonLook' | 'sourceDescription'>) {
  const fromStory = Boolean(ctx.sourceDescription) && row.description === ctx.sourceDescription;
  return Boolean(ctx.leaveOutNonLook) && row.kind === 'character' && fromStory;
}

/**
 * Step 3 M0 (S3-004 b): the clauses the guard leaves out of this row's sheet prompt, exactly as written; [] when the
 * guard is off, the row is not a character, or its description is not the story's own text. The sheets step shows
 * them under the prompt box, so a removal is never silent.
 */
export function rc3PropSheetLeftOut(
  row: Rc3SheetRow,
  ctx: Pick<Rc3PropSheetPromptContext, 'leaveOutNonLook' | 'sourceDescription'>
): LeftOutPart[] {
  return guardApplies(row, ctx) ? sheetLookText(row.description).leftOut : [];
}

const text = (value: unknown): string => (typeof value === 'string' ? value.trim() : '');

/**
 * Step 3 M0 (S3-004 b): the description the story gives a character ID, picked as `buildRc3SheetRows` picks a
 * card's fallback: the first glossary variant with that ID, else the story pack's `facts`; '' when neither has one.
 */
export function rc3CharacterSourceText(
  id: string,
  glossary: IdConverterEntity[] | null | undefined,
  storyPack: Rc3Run['storyPack']
): string {
  for (const entity of glossary ?? []) {
    for (const variant of entity?.variants ?? []) {
      if (text(variant?.id) === id) {
        const own = text(variant.description);
        if (own) return own;
        return factsOf(id, storyPack);
      }
    }
  }
  return factsOf(id, storyPack);
}

function factsOf(id: string, storyPack: Rc3Run['storyPack']): string {
  const entities = Array.isArray(storyPack?.entities) ? (storyPack.entities as Array<Record<string, unknown>>) : [];
  const entity = entities.find((e) => text(e?.entity_id) === id);
  return entity ? text(entity.facts) : '';
}
