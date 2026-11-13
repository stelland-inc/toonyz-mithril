import type {
  BackgroundAngleImage,
  BackgroundDocument,
  PropDocument,
  Rc3SheetDraw,
  Rc3SheetDrawPending,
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
    description: typeof entry.description === 'string' ? entry.description : null,
  };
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

/** S9: earlier entries newest first by `drawnAt`, D6 entries (null) last; entries with no image left out. */
export function historyList(
  doc: Pick<PropDocument, 'sheetHistory'> | Pick<BackgroundDocument, 'sheetHistory'>
): Rc3SheetDraw[] {
  return rawHistory(doc)
    .map(normalizeDraw)
    .filter((e): e is Rc3SheetDraw => e !== null)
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
  | { ok: true; patch: K extends 'prop' ? Rc3PropRestorePatch : Rc3BackgroundRestorePatch }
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

  const outgoing = outgoingDraw(kind, doc);
  const sheetHistory = stored.filter((_, i) => i !== index);
  if (outgoing) sheetHistory.push(outgoing);

  if (kind === 'prop') {
    const patch: Rc3PropRestorePatch = {
      designSheetImageRef: entry.imageRef,
      designSheetPrompt: entry.prompt ?? '',
      designSheetPromptSourceKo: entry.promptSourceKo ?? '',
      designSheetPromptBasis: entry.promptBasis ?? '',
      sheetDrawnAt: args.stamp,
      pushedToAssets: true,
      identitySheetSource: 'local',
      sheetDraw: entry,
      sheetHistory,
    };
    return { ok: true, patch } as Rc3RestorePatchResult<K>;
  }

  const medium: BackgroundAngleImage = {
    angle: RC3_BG_ANGLE,
    imageRef: entry.imageRef,
    prompt: entry.prompt ?? '',
    sheetDrawnAt: args.stamp,
  };
  if (entry.promptSourceKo !== null) medium.promptSourceKo = entry.promptSourceKo;
  if (entry.promptBasis !== null) medium.promptBasis = entry.promptBasis;
  const patch: Rc3BackgroundRestorePatch = {
    angles: replaceAngle((doc as BackgroundDocument).angles, medium),
    referenceImageRef: entry.imageRef,
    sheetDraw: entry,
    sheetHistory,
  };
  return { ok: true, patch } as Rc3RestorePatchResult<K>;
}

/**
 * S3: what a character/item draw started from. The pending record written at submit when it is
 * for this job, else the row's values at completion (the job finished before the pending write).
 */
export function drawFromPending(
  pending: Rc3SheetDrawPending | null | undefined,
  jobId: string,
  fallback: { description: string | null; references: string[] }
): { description: string | null; references: string[] } {
  if (pending && typeof pending === 'object' && pending.jobId === jobId) {
    return {
      description: typeof pending.description === 'string' ? pending.description : fallback.description,
      references: Array.isArray(pending.references)
        ? pending.references.filter((u): u is string => typeof u === 'string' && u.trim() !== '')
        : [...fallback.references],
    };
  }
  return { description: fallback.description, references: [...fallback.references] };
}
