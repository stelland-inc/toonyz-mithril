import { variantAnchorDetails, type Rc3IdentityList, type Rc3VariantAnchorDetails } from '@/lib/rc3/rc3Identity';
import type { Rc3SheetRow } from './sheets';

/**
 * M0 CP1.2: what the next Draw of a character or item sheet sends, built once for both the prompt box and the draw,
 * so the box never shows less than the draw adds.
 */
export interface Rc3NextDrawing {
  /**
   * The instructions the prompt box holds: the PD's own edit, else the default prompt (with the identity clause when
   * the row is drawn on its base's identity).
   */
  promptText: string;
  /** `promptText` is the PD's own edit. */
  edited: boolean;
  /** Exactly the prompt the draw sends: `promptText`, then the same-person sentence when there is an anchor. */
  prompt: string;
  /** The reference images the draw sends, in order: the identity reference first when there is one. */
  references: string[];
  /** The base's identity the drawing follows, or null (not linked, identity assets off, or no base picture). */
  anchor: Rc3VariantAnchorDetails | null;
}

export interface Rc3NextDrawingContext {
  /** The row's default prompt; `true` adds the identity-anchor clause. */
  defaultPrompt: (anchor: boolean) => string;
  /** The server's identity-assets switch, as the page has it now. */
  identityAssets: boolean;
  /** The project's identity list (variant links and crops), or null when it is not known. */
  identityList: Rc3IdentityList | null;
  /** The name the same-person sentence uses for each character, by ID. */
  baseNames: Record<string, string>;
  /** How many reference images a draw takes. */
  maxReferences: number;
}

/**
 * Audit P1.3 (VIS-08, SER-04): a variant (child, adult) is drawn on its base character's face, with one sentence that
 * keeps the colours: the anchor picture goes first and the sentence after the prompt. An edited prompt is sent as the
 * PD wrote it, plus the sentence. When the anchor picture is already one of the row's own references, nothing is added.
 * Without a list (not read, or the read failed) nothing is added either: the draw goes as before. A list no anchor can
 * be read from (a malformed reply) counts as no list (`anchorOf`); every other error is the builder's own and is thrown.
 */
export function rc3NextDrawing(row: Rc3SheetRow, ctx: Rc3NextDrawingContext): Rc3NextDrawing {
  const edited = Boolean(row.promptBasis && row.prompt);
  const ownPrompt = edited ? (row.prompt as string) : ctx.defaultPrompt(false);
  const references = row.referenceImageRefs;
  const anchor = ctx.identityAssets && row.kind === 'character' ? anchorOf(row.id, ctx) : null;
  if (!anchor || references.includes(anchor.imageUrl)) {
    return { promptText: ownPrompt, edited, prompt: ownPrompt, references, anchor: null };
  }
  const promptText = edited ? ownPrompt : ctx.defaultPrompt(true);
  return {
    promptText,
    edited,
    prompt: `${promptText} ${anchor.sentence}`,
    references: [anchor.imageUrl, ...references].slice(0, ctx.maxReferences),
    anchor,
  };
}

/**
 * CP1.2 review L-1: the anchor read from the identity list, or null when none can be read from it. Before CP1.2 the draw
 * worked the anchor out inside the identity read's `.catch`, so a malformed reply (no `rows`, rows that are not a list,
 * an empty row) meant no anchor and the draw went on; that fail-open is kept here, for this lookup only.
 */
function anchorOf(entityId: string, ctx: Rc3NextDrawingContext): Rc3VariantAnchorDetails | null {
  try {
    return variantAnchorDetails(entityId, ctx.identityList, ctx.baseNames);
  } catch {
    return null;
  }
}
