import { sheetLookText, statesHiddenFace, type LeftOutPart } from '@/lib/rc3/sheetLook';
import {
  getCharacterDesignSheetPrompt,
  getCharacterSheetFromRecordPrompt,
  getObjectDesignSheetPrompt,
  type PanelPictures,
} from '../../PropDesigner/types';
import type { IdConverterEntity, Rc3Run } from '../../services/firestore/types';
import { promptDescription, type Rc3SheetRow } from './sheets';

/** What the sheets step builds a character or item sheet prompt from, besides the row. */
export interface Rc3PropSheetPromptContext {
  /** The style text a draw uses (the project's, else the run brief's). */
  style: string;
  /** The genre label (`rc3GenreLabel`). */
  genre: string;
  /** Audit P1.3 (VIS-04): identity assets on, so the sheet carries no printed text. */
  identityAssets: boolean;
  /** #1097 D10: the character's face-hidden constraint is saved; the sheet uses the hidden-face layout. */
  faceHidden?: boolean;
  /** #1209: the comic panels sent with the draw (characters only). */
  fromPanels?: PanelPictures;
}

/**
 * The default prompt of a character or item sheet (#1001 D8, D2; audit P1.3), as the sheets step's `defaultPrompt`
 * built it inline before Step 3 M0: byte-identical to that (S3-008 golden). S3-004b CP4.2 (O-11): the prompt guard
 * never changes it; the row's description is sent exactly as it stands, and a part leaves it only when the PD accepts
 * the guard's suggestion (which saves the description without it, as the PD's own edit).
 */
export function rc3PropSheetPrompt(row: Rc3SheetRow, anchor: boolean, ctx: Rc3PropSheetPromptContext): string {
  const { style, genre } = ctx;
  const prop = { name: row.label, description: promptDescription(row) };
  // The object template already has its own `Style:` slot (#1001 D8).
  if (row.kind === 'item') return getObjectDesignSheetPrompt(prop, genre, style);
  // Uploaded references travel as identity anchors, so the box shows the anchor sentence (D2).
  // Audit P1.3 (VIS-04): with identity assets on, the sheet carries no printed text.
  const base = getCharacterDesignSheetPrompt(
    prop, genre, style, anchor || row.referenceImageRefs.length > 0, Boolean(ctx.identityAssets), Boolean(ctx.faceHidden),
    ctx.fromPanels
  );
  return style ? `${base} Style: ${style}` : base;
}

/**
 * C-12 (S3-202, M2): the prompt of a character sheet drawn from its approved Step 3 record version (sheets from records
 * on, and the server answered a look for the row's script ID). The look text is the whole description
 * (`getCharacterSheetFromRecordPrompt`): the card line, the PD's edited prompt and the glossary are not used. The
 * anchor sentence, the printed-text choice, the genre and the style are what `rc3PropSheetPrompt` adds for the same row.
 */
export function rc3RecordSheetPrompt(
  row: Rc3SheetRow,
  anchor: boolean,
  ctx: Rc3PropSheetPromptContext,
  lookText: string
): string {
  const { style, genre } = ctx;
  const base = getCharacterSheetFromRecordPrompt(
    row.label, lookText, genre, anchor || row.referenceImageRefs.length > 0, Boolean(ctx.identityAssets),
    Boolean(ctx.faceHidden), ctx.fromPanels
  );
  return style ? `${base} Style: ${style}` : base;
}

/**
 * C-12 (S3-202): the row a draw from the approved record builds its drawing from: the row without the PD's edited
 * prompt (so the default, the record's prompt, is sent) and without its current picture's record (so the drawing is a
 * fresh draw: a #1071 edit would carry the card line's words before and after the change). Everything else, the
 * references among it, is the row's.
 */
export function rc3RecordRow(row: Rc3SheetRow): Rc3SheetRow {
  return { ...row, prompt: null, promptSourceKo: null, promptBasis: null, currentDraw: null };
}

/** What the guard's suggestions read besides the row (S3-004b). */
export interface Rc3LookSuggestionContext {
  /** The server's `step3SheetPromptGuard` (off by default). */
  guardOn: boolean;
  /**
   * The text the story gave this character (`rc3CharacterSourceText`). The guard reads only that text: a description
   * the PD typed or edited is the PD's own, and is never filtered.
   */
  sourceDescription: string | null;
  /** The character's face-hidden constraint is saved (O-12): only then is a hidden-face rule suggested. */
  faceHidden?: boolean;
}

/**
 * S3-004b CP4.2 (O-11): what the guard suggests leaving out of a character's story description, and the description
 * without it (what Accept saves). Null when there is nothing to suggest: the guard is off, the row is not a character
 * or has no sheet entry, the description is not the story's own text, the prompt was edited by hand (it is sent as
 * typed), or the PD chose Keep for exactly this description.
 */
export interface Rc3LookSuggestion {
  /** The clauses suggested, whole and as written, in order. */
  parts: LeftOutPart[];
  /** The description without them: exactly what Accept saves. */
  text: string;
  /** The description they were found in: Accept saves nothing if it changed since. */
  from: string;
}

export function rc3LookSuggestion(row: Rc3SheetRow, ctx: Rc3LookSuggestionContext): Rc3LookSuggestion | null {
  if (!ctx.guardOn || row.kind !== 'character' || !row.docId) return null;
  if (!ctx.sourceDescription || row.description !== ctx.sourceDescription) return null;
  if (row.promptBasis && row.prompt) return null;
  if (row.lookSuggestionKept === row.description) return null;
  const { text, leftOut } = sheetLookText(row.description, { faceHidden: Boolean(ctx.faceHidden) });
  return leftOut.length > 0 ? { parts: leftOut, text, from: row.description } : null;
}

/**
 * S3-004b CP4.3 (O-12): whether the story says this character's face is hidden, so the page suggests confirming the
 * face-hidden constraint. Read from the story's own text (never the PD's edit): it is a story fact. False with the
 * guard off and for anything but a character.
 */
export function rc3FaceHiddenInStory(row: Rc3SheetRow, ctx: Pick<Rc3LookSuggestionContext, 'guardOn' | 'sourceDescription'>): boolean {
  return ctx.guardOn && row.kind === 'character' && statesHiddenFace(ctx.sourceDescription);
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
