import { variantAnchorDetails, type Rc3IdentityList, type Rc3VariantAnchorDetails } from '@/lib/rc3/rc3Identity';
import { panelRef, type PanelPick } from '../../Comic/comicPanels';
import type { PanelPictures } from '../../PropDesigner/types';
import { spellId } from './entityLabels';
import { promptDescription, type Rc3SheetRow } from './sheets';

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
  /**
   * Exactly the prompt the draw sends: `promptText`, then the same-person sentence when there is an anchor, then
   * `styleSentence` when there is one.
   */
  prompt: string;
  /** #1071 (S7): the project style the draw adds because `promptText` does not name it, or null. */
  styleSentence: string | null;
  /** #1071 (S2): the draw edits the row's current picture, from this text change; null for a fresh draw. */
  edit: Rc3SheetEdit | null;
  /** The reference images the draw sends, in order: the identity reference first when there is one. */
  references: string[];
  /** The base's identity the drawing follows, or null (not linked, identity assets off, or no base picture). */
  anchor: Rc3VariantAnchorDetails | null;
  /** M0 CP1.3: where the row's identity link stands for this drawing (see `Rc3IdentityLink`). */
  identity: Rc3IdentityLink;
  /**
   * M0 CP1.3: the row's own reference images this drawing does not send: the identity reference takes one of the
   * `maxReferences` places, so with a full set of uploads the last ones are left out. Empty when every upload is sent.
   */
  notSent: string[];
  /** #1209: the comic panels picked for the row, and those left out for room. The sent ones end `references`. */
  panels: PanelPick[];
  panelsNotSent: PanelPick[];
}

/** #1071: what an edit redraw changes: the current picture, and the text before and after the PD's change. */
export interface Rc3SheetEdit {
  baseUrl: string;
  before: string;
  after: string;
}

/**
 * M0 CP1.3: the identity link of a character row, as the next drawing sees it, so the card can say when a linked
 * reference is not used. 'none': not a linked character (or identity assets off, an item, or the anchor picture is
 * already one of the row's own references); 'unknown': no identity list yet (not read, or the read failed); 'unreadable':
 * a list no link can be read from; 'unavailable': linked to a base that has no picture to send; 'used': the anchor goes.
 */
export type Rc3IdentityLink =
  | { status: 'none' }
  | { status: 'unknown' }
  | { status: 'unreadable' }
  | { status: 'unavailable'; baseId: string; baseName: string }
  | { status: 'used' };

export interface Rc3NextDrawingContext {
  /** The row's default prompt; `true` adds the identity-anchor clause. */
  defaultPrompt: (anchor: boolean, fromPanels?: PanelPictures) => string;
  /** #1209: the row's panel picks, given the places left beside its sheets and uploads (webtoon characters only). */
  panels?: (room: number) => PanelPick[];
  /** The server's identity-assets switch, as the page has it now. */
  identityAssets: boolean;
  /** The project's identity list (variant links and crops), or null when it is not known. */
  identityList: Rc3IdentityList | null;
  /** The name the same-person sentence uses for each character, by ID. */
  baseNames: Record<string, string>;
  /** How many reference images a draw takes. */
  maxReferences: number;
  /** #1071: the server's sheet-edit-redraw switch. Absent or false: no edit and no style sentence. */
  editRedraw?: boolean;
  /** #1071: the style text a draw uses (the project's, else the run brief's). */
  style?: string;
  /** Draw all: a series sheet of this person at another age, the anchor when the project links the row to nothing. */
  seriesAnchor?: Rc3VariantAnchorDetails | null;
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
  const references = row.referenceImageRefs;
  const style = ctx.editRedraw && row.kind !== 'background' ? (ctx.style ?? '').trim() : '';
  /** The prompt, style sentence and edit of a drawing whose box holds `text` and whose unstyled prompt is `unstyled`. */
  const sentAs = (text: string, unstyled: string, panelRefs: string[]) => {
    const styleSentence = style && !text.includes(style) ? `Style: ${style}` : null;
    const prompt = styleSentence ? `${unstyled} ${styleSentence}` : unstyled;
    // #1209: a picture drawn from other panels may show another person or outfit, so it is never edited.
    const before = row.currentDraw?.panels ?? [];
    const samePanels = before.length === panelRefs.length && panelRefs.every((url) => before.includes(url));
    return { prompt, styleSentence, edit: ctx.editRedraw && samePanels ? editOf(row, edited, [unstyled, prompt]) : null };
  };
  /** The panels that fit after `others` (the base sheet and uploads). */
  const panelsAfter = (others: number) => {
    const room = Math.max(0, ctx.maxReferences - others);
    const panels = (row.kind === 'character' && ctx.panels?.(room)) || [];
    const sent = panels.slice(0, room);
    return {
      panels,
      panelsNotSent: panels.slice(room),
      panelRefs: sent.map(panelRef),
      fromPanels: sent.length > 0 ? { count: sent.length, others } : undefined,
    };
  };
  const own =
    ctx.identityAssets && row.kind === 'character' ? identityOf(row.id, ctx) : { anchor: null, link: NONE };
  // A link inside the project wins; the series sheet only stands in when there is no project anchor.
  const fromSeries = row.kind === 'character' && !own.anchor ? (ctx.seriesAnchor ?? null) : null;
  const anchor = fromSeries ?? own.anchor;
  const link: Rc3IdentityLink = fromSeries && (own.link.status === 'none' || own.link.status === 'unknown') ? { status: 'used' } : own.link;
  if (!anchor || references.includes(anchor.imageUrl)) {
    const { panels, panelsNotSent, panelRefs, fromPanels } = panelsAfter(references.length);
    const promptText = edited ? (row.prompt as string) : ctx.defaultPrompt(false, fromPanels);
    return {
      promptText, edited, ...sentAs(promptText, promptText, panelRefs),
      references: panelRefs.length > 0 ? [...references, ...panelRefs] : references,
      anchor: null, identity: anchor ? NONE : link, notSent: [], panels, panelsNotSent,
    };
  }
  const { sent, notSent } = sendOrder(anchor.imageUrl, references, ctx.maxReferences);
  const { panels, panelsNotSent, panelRefs, fromPanels } = panelsAfter(sent.length);
  const promptText = edited ? (row.prompt as string) : ctx.defaultPrompt(true, fromPanels);
  return {
    promptText, edited, ...sentAs(promptText, `${promptText} ${anchor.sentence}`, panelRefs),
    references: [...sent, ...panelRefs], anchor, identity: link, notSent, panels, panelsNotSent,
  };
}

/** What the worker appends to a fresh job's prompt on a style retry (`_build_corrective_prompt`). */
const STYLE_CORRECTION_MARK = '\n\nSTYLE CORRECTION:';

/**
 * #1071 (S2, S3): the edit the next drawing makes, or null for a fresh draw (no current picture, nothing known to
 * compare with, or nothing changed: the PD wants another take). With the PD's own instructions in force the text is
 * the instructions, else the description. `sends` is what a draw of the unchanged instructions would send, the
 * prompt as sent last: the stored prompt carries the sentences the draw added, so matching one of these is no change
 * either. With the instructions, `after` is that sent prompt too, so both sides carry the added sentences and the
 * style (or the same-person sentence) never reads as part of the change (#1071 review).
 */
function editOf(row: Rc3SheetRow, edited: boolean, sends: string[]): Rc3SheetEdit | null {
  const current = row.currentDraw;
  if (row.kind === 'background' || !current) return null;
  // #1097 D12: the instruction goes to the image model, so the descriptions compared are the English copies (the
  // current picture's own, else its description as before). The same Korean description is no change, whatever copy
  // either side has (a record made before copies existed would otherwise read as changed by the language alone).
  if (!edited && current.description?.trim() === row.description.trim()) return null;
  const before = (edited ? current.prompt?.split(STYLE_CORRECTION_MARK)[0] : current.descriptionEn ?? current.description)?.trim();
  const after = (edited ? sends[sends.length - 1] : promptDescription(row))?.trim();
  if (!before || !after || before === after) return null;
  if (edited && sends.some((sent) => sent.trim() === before)) return null;
  return { baseUrl: current.imageRef, before, after };
}

/**
 * The images a drawing with an identity reference sends, in order (the identity reference first, then the row's own
 * references, up to `max`), and the row's references left out. CP1.3 fix pass: the card also uses it to mark, from
 * the identity reference a Draw actually sent, which upload that reference leaves out.
 */
export function sendOrder(anchorUrl: string, references: string[], max: number): { sent: string[]; notSent: string[] } {
  const sent = [anchorUrl, ...references].slice(0, max);
  return { sent, notSent: references.filter((url) => !sent.includes(url)) };
}

const NONE: Rc3IdentityLink = { status: 'none' };
const UNREADABLE = { anchor: null, link: { status: 'unreadable' } } as const;

const isRecordMap = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

/**
 * CP1.2 review L-1: the anchor read from the identity list, or none when none can be read from it. Before CP1.2 the draw
 * worked the anchor out inside the identity read's `.catch`, so a malformed reply (no `rows`, rows that are not a list,
 * an empty row) meant no anchor and the draw went on; that fail-open is kept here, for this lookup only. CP1.3: with
 * the link's status, so a linked row that goes without its anchor is never silent ('unreadable', 'unavailable').
 */
function identityOf(
  entityId: string,
  ctx: Rc3NextDrawingContext
): { anchor: Rc3VariantAnchorDetails | null; link: Rc3IdentityLink } {
  const list = ctx.identityList;
  if (!list) return { anchor: null, link: { status: 'unknown' } };
  try {
    if (!Array.isArray(list.rows) || !isRecordMap(list.records)) return UNREADABLE;
    const anchor = variantAnchorDetails(entityId, list, ctx.baseNames);
    if (anchor) return { anchor, link: { status: 'used' } };
    const record: unknown = list.records[entityId];
    // CC-12: with the server's age switch the base is the record's (`variantBases`), never `inheritsFrom`
    const variant: unknown = isRecordMap(list.variantBases) ? list.variantBases[entityId] : undefined;
    const baseId = list.variantBases !== undefined
      ? (isRecordMap(variant) ? variant.baseId : null)
      : isRecordMap(record) ? record.inheritsFrom : null;
    if (baseId === null || baseId === undefined || baseId === '') return { anchor: null, link: NONE };
    if (typeof baseId !== 'string') return UNREADABLE;
    const base = list.rows.find((r) => r?.entityId === baseId);
    return {
      anchor: null,
      // S3-005 final pass: a base the page does not name is spelled out, never shown as a raw ID.
      link: { status: 'unavailable', baseId, baseName: ctx.baseNames[baseId] || base?.name || spellId(baseId) },
    };
  } catch {
    return UNREADABLE;
  }
}
