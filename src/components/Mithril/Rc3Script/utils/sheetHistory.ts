import type {
  BackgroundAngleImage,
  BackgroundDocument,
  PropDocument,
  Rc3SheetDraw,
  Rc3SheetDrawPending,
  Rc3SheetFromRecord,
} from '../../services/firestore/types';

/**
 * Pure rules for the RC3 sheet history (#1020). A sheet's current image has a record
 * (`sheetDraw`), and the images it replaced are kept in `sheetHistory`. The Firestore
 * transactions in `services/firestore/rc3Sheets.ts` call these, so every rule is testable
 * without Firestore. Pipeline A never reads or writes these fields.
 */

/** Which doc a sheet lives on: character and item sheets are props, backgrounds their own doc. */
export type Rc3SheetDocKind = 'prop' | 'background';

/** Why a restore was refused (S7). */
export type Rc3SheetRestoreCode = 'sheet_changed' | 'entry_not_found';

/** RC3 draws and restores only this background angle. */
export const RC3_BG_ANGLE = 'medium';

type SheetDoc<K extends Rc3SheetDocKind> = K extends 'prop' ? PropDocument : BackgroundDocument;

function text(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

function textOrNull(value: unknown): string | null {
  return text(value) || null;
}

/** A stored entry in the `Rc3SheetDraw` shape, or null when it has no image (Firestore data is untyped). */
export function normalizeDraw(raw: unknown): Rc3SheetDraw | null {
  if (!raw || typeof raw !== 'object') return null;
  const entry = raw as Record<string, unknown>;
  const imageRef = text(entry.imageRef);
  if (!imageRef) return null;
  return {
    imageRef,
    prompt: textOrNull(entry.prompt),
    promptSourceKo: textOrNull(entry.promptSourceKo),
    promptBasis: textOrNull(entry.promptBasis),
    drawnAt: typeof entry.drawnAt === 'number' && Number.isFinite(entry.drawnAt) ? entry.drawnAt : null,
    references: Array.isArray(entry.references)
      ? entry.references.filter((u): u is string => typeof u === 'string' && u.trim() !== '')
      : [],
    // #1209: the comic crops the picture was drawn from; absent for every other picture.
    ...(Array.isArray(entry.panels) && { panels: entry.panels.filter((u): u is string => typeof u === 'string') }),
    ...(text(entry.styleImage) && { styleImage: text(entry.styleImage) }),
    description: typeof entry.description === 'string' ? entry.description : null,
    // #1097 D12: the English copy the picture's prompt used; absent on records made before it.
    ...(text(entry.descriptionEn) && { descriptionEn: text(entry.descriptionEn) }),
    // C-12 review C12-R-M2: what a picture drawn with sheets from records on was drawn from stays with that picture, in
    // the current record and in its history entry, so a restore brings back its own. Absent for every other picture.
    ...(isFromRecord(entry.fromRecord) && { fromRecord: entry.fromRecord }),
    ...(text(entry.imageModel) && { imageModel: text(entry.imageModel) }),
  };
}

/**
 * C-12 review C12-R-M2: the record of a picture that replaces the stored `sheetDraw`. A merge write keeps every key the
 * new record does not name, so when the stored record has a `fromRecord` and the new picture has none, the patch names
 * it as `null` (the writer removes the key). A document that never had one gets the record unchanged.
 * #1097 D12: the same for `descriptionEn`, or a picture drawn from the description itself would keep the English of the
 * picture it replaced, and the next edit-redraw would compare with words that picture was never drawn from.
 * #1200: and for `imageModel`, or a picture would be named after the model that drew the one it replaced.
 * #1209: and for `panels` and `styleImage`, or a picture drawn from the text would keep those of the one it replaced.
 */
export function replacingDraw(draw: Rc3SheetDraw, stored: unknown): Rc3SheetDraw {
  const had = (key: string) => typeof stored === 'object' && stored !== null && key in stored;
  const clearFrom = had('fromRecord') && !isFromRecord(draw.fromRecord);
  const clearEn = had('descriptionEn') && !text(draw.descriptionEn);
  const clearModel = had('imageModel') && !text(draw.imageModel);
  const clearPanels = had('panels') && !draw.panels;
  const clearStyle = had('styleImage') && !draw.styleImage;
  if (!clearFrom && !clearEn && !clearModel && !clearPanels && !clearStyle) return draw;
  return {
    ...draw,
    ...(clearFrom && { fromRecord: null }),
    ...(clearEn && { descriptionEn: null }),
    ...(clearModel && { imageModel: null }),
    ...(clearPanels && { panels: null }),
    ...(clearStyle && { styleImage: null }),
  };
}

/** A stored `fromRecord` (C-12): a plain map; anything else is read as none. */
export function isFromRecord(value: unknown): value is Rc3SheetFromRecord {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function mediumAngleOf(background: Pick<BackgroundDocument, 'angles'>): BackgroundAngleImage | undefined {
  return (background.angles ?? []).find((a) => a?.angle === RC3_BG_ANGLE);
}

/** The sheet image on the doc now: prop `designSheetImageRef`, background medium angle `imageRef`. */
export function currentSheetImage<K extends Rc3SheetDocKind>(kind: K, doc: SheetDoc<K>): string | null {
  if (kind === 'prop') return textOrNull((doc as PropDocument).designSheetImageRef);
  return textOrNull(mediumAngleOf(doc as BackgroundDocument)?.imageRef);
}

/** `sheetDraw` only while it still describes the current image, else null. */
export function currentDrawOf<K extends Rc3SheetDocKind>(kind: K, doc: SheetDoc<K>): Rc3SheetDraw | null {
  const image = currentSheetImage(kind, doc);
  const draw = normalizeDraw(doc.sheetDraw);
  return image && draw && draw.imageRef === image ? draw : null;
}

/**
 * S2: the record of the image a redraw or restore replaces. `sheetDraw` when it still describes
 * the current image; else a D6 snapshot of the image and the doc's prompt fields and description
 * (`drawnAt: null`, no references). No current image: nothing to keep.
 */
export function outgoingDraw<K extends Rc3SheetDocKind>(kind: K, doc: SheetDoc<K>): Rc3SheetDraw | null {
  const image = currentSheetImage(kind, doc);
  if (!image) return null;
  const recorded = currentDrawOf(kind, doc);
  if (recorded) return recorded;
  const fields =
    kind === 'prop'
      ? {
          prompt: (doc as PropDocument).designSheetPrompt,
          promptSourceKo: (doc as PropDocument).designSheetPromptSourceKo,
          promptBasis: (doc as PropDocument).designSheetPromptBasis,
        }
      : (mediumAngleOf(doc as BackgroundDocument) ?? {});
  return {
    imageRef: image,
    prompt: textOrNull(fields.prompt),
    promptSourceKo: textOrNull(fields.promptSourceKo),
    promptBasis: textOrNull(fields.promptBasis),
    drawnAt: null,
    references: [],
    description: textOrNull(doc.description),
  };
}

/** The stored `sheetHistory` array as written, entries untouched; [] when absent or not an array. */
export function rawHistory(doc: Pick<PropDocument, 'sheetHistory'> | Pick<BackgroundDocument, 'sheetHistory'>): unknown[] {
  return Array.isArray(doc.sheetHistory) ? [...doc.sheetHistory] : [];
}

/** Whether a stored history already holds an entry for this image. */
export function historyHasImage(history: unknown[], imageRef: string): boolean {
  const wanted = text(imageRef);
  return wanted !== '' && history.some((raw) => normalizeDraw(raw)?.imageRef === wanted);
}

/**
 * S2: `history` plus the outgoing record, unless the outgoing image is the one landing
 * (`incomingImageRef`) or history already holds it. A D6 snapshot points at a fixed S3 key
 * (a background's `medium.webp`), so the same URL can leave twice; the existing entry is kept.
 */
export function withOutgoing(
  history: unknown[],
  outgoing: Rc3SheetDraw | null,
  incomingImageRef: string | null
): unknown[] {
  const next = [...history];
  if (!outgoing) return next;
  if (outgoing.imageRef === (text(incomingImageRef) || null)) return next;
  if (historyHasImage(next, outgoing.imageRef)) return next;
  next.push(outgoing);
  return next;
}

/**
 * S9: earlier entries newest first by `drawnAt`, D6 entries (null) last; entries with no image
 * left out. An image stored twice (a doc written before the dedupe) is listed once, the first
 * stored entry kept, so the list's React keys (`imageRef`) stay unique.
 */
export function historyList(
  doc: Pick<PropDocument, 'sheetHistory'> | Pick<BackgroundDocument, 'sheetHistory'>
): Rc3SheetDraw[] {
  const seen = new Set<string>();
  return rawHistory(doc)
    .map(normalizeDraw)
    .filter((e): e is Rc3SheetDraw => {
      if (e === null || seen.has(e.imageRef)) return false;
      seen.add(e.imageRef);
      return true;
    })
    .map((entry, index) => ({ entry, index }))
    .sort((a, b) => {
      const x = a.entry.drawnAt;
      const y = b.entry.drawnAt;
      if (x === null && y === null) return a.index - b.index;
      if (x === null) return 1;
      if (y === null) return -1;
      return y - x || a.index - b.index;
    })
    .map(({ entry }) => entry);
}

/**
 * S6: a restore stamp newer than anything already on the sheet, so the direction goes stale and
 * the job the restore replaced never lands again (`shouldApplyCompletion`).
 * `latestJobCompletedAt` is the newest Prop Designer job's `completed_at` (props only).
 */
export function restoreStamp(args: {
  now: number;
  sheetDrawnAt: number | null | undefined;
  latestJobCompletedAt?: string | null;
}): number {
  let stamp = args.now;
  if (typeof args.sheetDrawnAt === 'number' && Number.isFinite(args.sheetDrawnAt)) {
    stamp = Math.max(stamp, args.sheetDrawnAt + 1);
  }
  const completedAt = Date.parse(args.latestJobCompletedAt ?? '');
  if (!Number.isNaN(completedAt)) stamp = Math.max(stamp, completedAt + 1);
  return stamp;
}

/** The fields a prop restore writes (S5). Cleared prompt fields are `''`, as `updateProp` does. */
export interface Rc3PropRestorePatch {
  designSheetImageRef: string;
  designSheetPrompt: string;
  designSheetPromptSourceKo: string;
  designSheetPromptBasis: string;
  sheetDrawnAt: number;
  pushedToAssets: true;
  identitySheetSource: 'local';
  sheetDraw: Rc3SheetDraw;
  sheetHistory: unknown[];
}

/** The fields a background restore writes (S5): the whole `angles` array with only medium rebuilt. */
export interface Rc3BackgroundRestorePatch {
  angles: BackgroundAngleImage[];
  referenceImageRef: string;
  sheetDraw: Rc3SheetDraw;
  sheetHistory: unknown[];
}

export type Rc3RestorePatchResult<K extends Rc3SheetDocKind> =
  | { ok: true; patch: K extends 'prop' ? Rc3PropRestorePatch : Rc3BackgroundRestorePatch; stamp: number }
  | { ok: false; code: Rc3SheetRestoreCode };

/** Replace the angle with the same `angle` name, or add it; every other angle stays as it is. */
export function replaceAngle(angles: BackgroundAngleImage[] | undefined, next: BackgroundAngleImage): BackgroundAngleImage[] {
  const list = [...(angles ?? [])];
  const index = list.findIndex((a) => a?.angle === next.angle);
  if (index >= 0) list[index] = next;
  else list.push(next);
  return list;
}

/**
 * S5 / S7: the swap a restore writes, or why it is refused. `baseImageRef` is the current image
 * the PD saw; the doc must still show it (`sheet_changed`) and still hold an entry with the
 * entry's image (`entry_not_found`). The stored entry, not the caller's copy, is restored.
 * `description` and the row's references are never touched (D4, D5).
 * The stamp written (`stamp`) is `args.stamp`, raised past the fresh doc's own stamp (prop
 * `sheetDrawnAt`, background medium angle `sheetDrawnAt`) when the page's copy was behind.
 */
export function restorePatch<K extends Rc3SheetDocKind>(
  kind: K,
  doc: SheetDoc<K>,
  args: { entryImageRef: string; baseImageRef: string | null; stamp: number }
): Rc3RestorePatchResult<K> {
  if (currentSheetImage(kind, doc) !== (text(args.baseImageRef) || null)) {
    return { ok: false, code: 'sheet_changed' };
  }
  const stored = rawHistory(doc);
  const wanted = text(args.entryImageRef);
  const index = wanted ? stored.findIndex((raw) => normalizeDraw(raw)?.imageRef === wanted) : -1;
  const entry = index >= 0 ? normalizeDraw(stored[index]) : null;
  if (!entry) return { ok: false, code: 'entry_not_found' };

  // Every copy of the restored image leaves history (a doc written before the dedupe may hold two).
  const remaining = stored.filter((raw, i) => i !== index && normalizeDraw(raw)?.imageRef !== entry.imageRef);
  const sheetHistory = withOutgoing(remaining, outgoingDraw(kind, doc), entry.imageRef);
  const docStamp =
    kind === 'prop' ? (doc as PropDocument).sheetDrawnAt : mediumAngleOf(doc as BackgroundDocument)?.sheetDrawnAt;
  const stamp = restoreStamp({ now: args.stamp, sheetDrawnAt: docStamp });

  if (kind === 'prop') {
    const patch: Rc3PropRestorePatch = {
      designSheetImageRef: entry.imageRef,
      designSheetPrompt: entry.prompt ?? '',
      designSheetPromptSourceKo: entry.promptSourceKo ?? '',
      designSheetPromptBasis: entry.promptBasis ?? '',
      sheetDrawnAt: stamp,
      pushedToAssets: true,
      identitySheetSource: 'local',
      // C-12 review C12-R-M2: the restored picture's own `fromRecord`, never the outgoing picture's.
      sheetDraw: replacingDraw(entry, (doc as PropDocument).sheetDraw),
      sheetHistory,
    };
    return { ok: true, patch, stamp } as Rc3RestorePatchResult<K>;
  }

  const medium: BackgroundAngleImage = {
    angle: RC3_BG_ANGLE,
    imageRef: entry.imageRef,
    prompt: entry.prompt ?? '',
    sheetDrawnAt: stamp,
  };
  if (entry.promptSourceKo !== null) medium.promptSourceKo = entry.promptSourceKo;
  if (entry.promptBasis !== null) medium.promptBasis = entry.promptBasis;
  const patch: Rc3BackgroundRestorePatch = {
    angles: replaceAngle((doc as BackgroundDocument).angles, medium),
    referenceImageRef: entry.imageRef,
    // #1097 D12: the restored picture's own `descriptionEn`, never the outgoing picture's.
    sheetDraw: replacingDraw(entry, (doc as BackgroundDocument).sheetDraw),
    sheetHistory,
  };
  return { ok: true, patch, stamp } as Rc3RestorePatchResult<K>;
}

/**
 * S3: what a character/item draw started from. The pending record written at submit when it is
 * for this job, else the row's values at completion (the job finished before the pending write).
 */
export function drawFromPending(
  pending: Rc3SheetDrawPending | null | undefined,
  jobId: string,
  fallback: { description: string | null; descriptionEn?: string | null; references: string[] }
): {
  description: string | null;
  descriptionEn?: string;
  references: string[];
  panels?: string[];
  styleImage?: string;
  fromRecord?: Rc3SheetFromRecord;
} {
  if (pending && typeof pending === 'object' && pending.jobId === jobId) {
    const fromRecord = pending.fromRecord;
    return {
      description: typeof pending.description === 'string' ? pending.description : fallback.description,
      ...(text(pending.descriptionEn)
        ? { descriptionEn: text(pending.descriptionEn) }
        : typeof pending.description !== 'string' && fallback.descriptionEn
          ? { descriptionEn: fallback.descriptionEn }
          : {}),
      references: Array.isArray(pending.references)
        ? pending.references.filter((u): u is string => typeof u === 'string' && u.trim() !== '')
        : [...fallback.references],
      ...(Array.isArray(pending.panels) && { panels: pending.panels }),
      ...(text(pending.styleImage) && { styleImage: text(pending.styleImage) }),
      // C-12 (S3-202): carried only when this job's pending record has it (a draw made with sheets from records on).
      ...(isFromRecord(fromRecord) && { fromRecord }),
    };
  }
  return {
    description: fallback.description,
    ...(fallback.descriptionEn ? { descriptionEn: fallback.descriptionEn } : {}),
    references: [...fallback.references],
  };
}
