import { deleteField, doc, runTransaction, updateDoc } from 'firebase/firestore';

import { db } from '@/lib/firestore';
import { withoutVariantSentence } from '@/lib/rc3/rc3Identity';
import { shouldApplyCompletion, submittedPrompt } from '../../Rc3Script/utils/sheetJobs';
import {
  drawFromPending,
  historyList,
  mediumAngleOf,
  outgoingDraw,
  RC3_BG_ANGLE,
  rawHistory,
  replaceAngle,
  replacingDraw,
  restorePatch,
  type Rc3SheetDocKind,
  type Rc3SheetRestoreCode,
  withOutgoing,
} from '../../Rc3Script/utils/sheetHistory';
import type { JobQueueDocument } from './jobQueue';
import type {
  BackgroundAngleImage,
  BackgroundDocument,
  PropDocument,
  Rc3SheetDraw,
  Rc3SheetDrawPending,
} from './types';

/**
 * RC3 sheets step (#1020): every write that lands or restores an RC3 sheet image, each in one
 * transaction, so a sheet image never goes without a record and the same image is never kept
 * twice. Kept out of `propDesigner.ts` / `bgSheet.ts` so pipeline A writers stay unchanged; the
 * paths are the same docs those modules write.
 */

const propRef = (projectId: string, propId: string) =>
  doc(db, 'projects', projectId, 'propDesigner', 'settings', 'props', propId);

const backgroundRef = (projectId: string, bgId: string) =>
  doc(db, 'projects', projectId, 'bgSheet', 'settings', 'backgrounds', bgId);

/** A restore the doc refused (S7). The hook reloads the rows on either code. */
export class Rc3SheetRestoreError extends Error {
  constructor(readonly code: Rc3SheetRestoreCode) {
    super(code === 'sheet_changed' ? 'The sheet changed since it was loaded.' : 'That earlier sheet is gone.');
    this.name = 'Rc3SheetRestoreError';
  }
}

/** What a draw or restore left on the doc, in the row's terms, so the page can patch its row. */
export interface Rc3SheetWriteResult {
  imageRef: string;
  prompt: string | null;
  promptSourceKo: string | null;
  promptBasis: string | null;
  sheetDrawnAt: number;
  currentDraw: Rc3SheetDraw;
  history: Rc3SheetDraw[];
}

function text(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

/**
 * The stored history plus the outgoing record, unless the outgoing image is the one landing or
 * history already holds an entry for it (`withOutgoing`).
 */
function appendOutgoing(
  kind: Rc3SheetDocKind,
  data: PropDocument | BackgroundDocument | null,
  incomingImageRef: string
): unknown[] {
  if (!data) return [];
  const outgoing = kind === 'prop' ? outgoingDraw('prop', data as PropDocument) : outgoingDraw('background', data as BackgroundDocument);
  return withOutgoing(rawHistory(data), outgoing, incomingImageRef);
}

/**
 * C-12 review C12-R-M2: `sheetDraw` as a merge write stores it. A `fromRecord: null` in the record (`replacingDraw`: the
 * stored picture had one, the new one has none) removes the stored key (`deleteField()`); a record that never names
 * one is written exactly as before. A new `fromRecord` always carries every key (`fromRecordOf`), so a key-by-key merge
 * leaves none of the replaced one's.
 */
function sheetDrawForMerge(draw: Rc3SheetDraw): Rc3SheetDraw | Record<string, unknown> {
  if (draw.fromRecord !== null && draw.descriptionEn !== null && draw.imageModel !== null && draw.panels !== null) return draw;
  return {
    ...draw,
    ...(draw.fromRecord === null && { fromRecord: deleteField() }),
    ...(draw.panels === null && { panels: deleteField() }),
    // #1097 D12: the same rule for the English copy (`replacingDraw`).
    ...(draw.descriptionEn === null && { descriptionEn: deleteField() }),
    ...(draw.imageModel === null && { imageModel: deleteField() }),
  };
}

/** The record as the page holds it: no `fromRecord: null`, `descriptionEn: null` or `imageModel: null` (only a write's instruction). */
function held(draw: Rc3SheetDraw): Rc3SheetDraw {
  if (draw.fromRecord !== null && draw.descriptionEn !== null && draw.imageModel !== null && draw.panels !== null) return draw;
  const { fromRecord, descriptionEn, imageModel, panels, ...rest } = draw;
  return {
    ...rest,
    ...(fromRecord !== null && fromRecord !== undefined && { fromRecord }),
    ...(panels && { panels }),
    ...(descriptionEn !== null && descriptionEn !== undefined && { descriptionEn }),
    ...(imageModel !== null && imageModel !== undefined && { imageModel }),
  };
}

function result(draw: Rc3SheetDraw, sheetDrawnAt: number, sheetHistory: unknown[]): Rc3SheetWriteResult {
  return {
    imageRef: draw.imageRef,
    // R-6: an edit recorded before this fix can end with the sentence the draw adds itself.
    prompt: draw.promptBasis && draw.prompt ? withoutVariantSentence(draw.prompt) : draw.prompt,
    promptSourceKo: draw.promptSourceKo,
    promptBasis: draw.promptBasis,
    sheetDrawnAt,
    currentDraw: draw,
    history: historyList({ sheetHistory: sheetHistory as Rc3SheetDraw[] }),
  };
}

/**
 * S3: record what a character/item draw started from, right after submit returns the job id.
 * The job's completion reads it back by `jobId`; a stale record for an older job is ignored.
 * `updateDoc`, not a merge `setDoc`: a prop deleted since submit must fail here rather than
 * come back as a ghost doc holding only this field. The caller logs the failure.
 */
export async function markPropSheetDrawPending(
  projectId: string,
  propId: string,
  pending: Rc3SheetDrawPending
): Promise<void> {
  const value: Rc3SheetDrawPending = {
    jobId: pending.jobId,
    description: pending.description,
    ...(pending.descriptionEn && { descriptionEn: pending.descriptionEn }),
    references: [...pending.references],
    ...(pending.panels?.length && { panels: [...pending.panels] }),
    // C-12 (S3-202): only a draw made with sheets from records on carries it, so a draw with it off writes as before.
    ...(pending.fromRecord && { fromRecord: pending.fromRecord }),
  };
  await updateDoc(propRef(projectId, propId), { sheetDrawPending: value });
}

/**
 * S4: land a completed Prop Designer job on its prop. Re-checks `shouldApplyCompletion` on the
 * fresh doc, so a replay (reload, second tab) is a no-op and returns null. Otherwise keeps the
 * outgoing image (S2), writes the image as `updatePropDesignSheetImage` does, stamps the job's
 * own `completed_at`, records `sheetDraw` and clears `sheetDrawPending`.
 * S3-005 review R-6: a prompt the PD edited stays as they wrote it. The job's prompt is what was sent, which for a linked
 * character ends with the same-person sentence the draw adds each time: storing it made the sentence part of the edit
 * (sent twice by the next draw, and still sent after the link changed), and an edit saved while the drawing ran was lost.
 * `fallback` is the row's description and references, used when the pending record is for
 * another job (S3).
 */
export async function applyPropSheetDraw(
  projectId: string,
  propId: string,
  job: JobQueueDocument,
  fallback: { description: string | null; descriptionEn?: string | null; references: string[] }
): Promise<Rc3SheetWriteResult | null> {
  const ref = propRef(projectId, propId);
  return runTransaction(db, async (transaction) => {
    const snap = await transaction.get(ref);
    if (!snap.exists()) return null;
    const data = snap.data() as PropDocument;
    const stamp = typeof data.sheetDrawnAt === 'number' ? data.sheetDrawnAt : null;
    if (!shouldApplyCompletion(job, { sheetDrawnAt: stamp })) return null;

    const imageRef = job.image_url as string;
    const drawnAt = Date.parse(job.completed_at as string);
    const sent = submittedPrompt(job);
    const edit = text(data.designSheetPromptBasis) ? text(data.designSheetPrompt) : '';
    const prompt = edit ? withoutVariantSentence(sent) : sent;
    // The record's Korean belongs to the words drawn: an edit saved while the drawing ran has its own (as for a background
    // below), or a later restore would show one text and send another.
    const sameEdit = !edit || prompt === withoutVariantSentence(edit);
    const started = drawFromPending(data.sheetDrawPending, job.id, fallback);
    const sheetDraw: Rc3SheetDraw = {
      imageRef,
      prompt: text(prompt) || null,
      promptSourceKo: sameEdit ? text(data.designSheetPromptSourceKo) || null : null,
      promptBasis: text(data.designSheetPromptBasis) || null,
      drawnAt,
      references: started.references,
      ...(started.panels?.length && { panels: started.panels }),
      description: started.description,
      // #1097 D12: only when the prompt used an English copy, so a record without one is written as before.
      ...(started.descriptionEn && { descriptionEn: started.descriptionEn }),
      ...(job.image_model && { imageModel: job.image_model }),
      // C-12 (S3-202): what the drawing was drawn from, kept from its pending record; absent for a draw with it off.
      ...(started.fromRecord && { fromRecord: started.fromRecord }),
    };
    const sheetHistory = appendOutgoing('prop', data, imageRef);

    transaction.set(
      ref,
      {
        designSheetImageRef: imageRef,
        ...(edit ? {} : { designSheetPrompt: prompt }),
        pushedToAssets: true,
        identitySheetSource: 'local',
        sheetDrawnAt: drawnAt,
        sheetDraw: sheetDrawForMerge(replacingDraw(sheetDraw, data.sheetDraw)),
        sheetHistory,
        sheetDrawPending: null,
      },
      { merge: true }
    );
    const written = result(held(sheetDraw), drawnAt, sheetHistory);
    return edit
      ? { ...written, prompt: withoutVariantSentence(edit), promptSourceKo: text(data.designSheetPromptSourceKo) || null }
      : written;
  });
}

/**
 * #1161 D10: record what a place draw started from, right after submit returns the job id (as for a prop). `updateDoc`:
 * a place deleted since submit fails here rather than coming back as a ghost doc. The caller logs the failure.
 */
export async function markBackgroundSheetDrawPending(
  projectId: string,
  bgId: string,
  pending: { jobId: string; description: string; descriptionEn?: string; prompt: string }
): Promise<void> {
  const value: Rc3SheetDrawPending = {
    jobId: pending.jobId,
    description: pending.description,
    ...(pending.descriptionEn && { descriptionEn: pending.descriptionEn }),
    references: [],
    prompt: pending.prompt,
  };
  await updateDoc(backgroundRef(projectId, bgId), { sheetDrawPending: value });
}

/**
 * S4 / #1161 D12: land a completed RC3 place job. Re-checks `shouldApplyCompletion` on the fresh doc (against the
 * medium angle's `sheetDrawnAt`), so a replay (reload, second tab) writes nothing and returns null. Otherwise rebuilds
 * only the medium angle with the rules of `updateBackgroundAngleImage` (the edit basis survives, the Korean source only
 * when the prompt is unchanged), sets `referenceImageRef` to the image as `updateBackgroundReferenceData` did, keeps the
 * outgoing image (S2), stamps the job's own `completed_at`, records `sheetDraw` and clears `sheetDrawPending`. The
 * pending record gives the description the draw started from; `fallback` (the row's text) is used when it is for
 * another job. A prompt the PD edited (also while this drew) stays as they wrote it. Creates the doc when missing, as
 * the A writer does.
 */
export async function applyBackgroundSheetDraw(
  projectId: string,
  bgId: string,
  job: JobQueueDocument,
  fallback: { description: string | null; descriptionEn?: string | null; bgName?: string }
): Promise<Rc3SheetWriteResult | null> {
  const ref = backgroundRef(projectId, bgId);
  return runTransaction(db, async (transaction) => {
    const snap = await transaction.get(ref);
    const exists = snap.exists();
    const data = exists ? (snap.data() as BackgroundDocument) : null;

    const previous = data ? mediumAngleOf(data) : undefined;
    const stamp = typeof previous?.sheetDrawnAt === 'number' ? previous.sheetDrawnAt : null;
    if (!shouldApplyCompletion(job, { sheetDrawnAt: stamp })) return null;

    const imageRef = job.image_url as string;
    const drawnAt = Date.parse(job.completed_at as string);
    const sent = submittedPrompt(job);
    const started = drawFromPending(data?.sheetDrawPending, job.id, {
      description: fallback.description,
      descriptionEn: fallback.descriptionEn,
      references: [],
    });
    const medium: BackgroundAngleImage = { angle: RC3_BG_ANGLE, imageRef, prompt: sent };
    if (previous?.promptBasis !== undefined) medium.promptBasis = previous.promptBasis;
    if (previous?.promptSourceKo !== undefined && previous.prompt === sent) {
      medium.promptSourceKo = previous.promptSourceKo;
    }
    medium.sheetDrawnAt = drawnAt;

    const sheetDraw: Rc3SheetDraw = {
      imageRef,
      prompt: text(sent) || null,
      promptSourceKo: text(medium.promptSourceKo) || null,
      promptBasis: text(medium.promptBasis) || null,
      drawnAt,
      references: [],
      description: started.description,
      ...(started.descriptionEn && { descriptionEn: started.descriptionEn }),
      ...(job.image_model && { imageModel: job.image_model }),
    };
    const sheetHistory = appendOutgoing('background', data, imageRef);
    const edit = text(previous?.promptBasis) ? text(previous?.prompt) : '';
    if (edit && previous) {
      // The record above says what was drawn; the angle keeps the PD's own words, with their Korean.
      medium.prompt = previous.prompt;
      if (previous.promptSourceKo !== undefined) medium.promptSourceKo = previous.promptSourceKo;
    }

    const docData: Record<string, unknown> = {
      angles: replaceAngle(data?.angles, medium),
      referenceImageRef: imageRef,
      // #1097 D12: a merge write, so a picture with no English copy removes the replaced picture's.
      sheetDraw: sheetDrawForMerge(replacingDraw(sheetDraw, data?.sheetDraw)),
      sheetHistory,
      sheetDrawPending: null,
    };
    // Same placeholders as bgSheet.ts `identityPatch`: only when this write creates the doc.
    if (fallback.bgName) docData.name = fallback.bgName;
    else if (!exists) docData.name = `Background ${bgId}`;
    if (!exists) docData.description = '';

    transaction.set(ref, docData, { merge: true });
    const written = result(sheetDraw, drawnAt, sheetHistory);
    return edit ? { ...written, prompt: edit, promptSourceKo: text(medium.promptSourceKo) || null } : written;
  });
}

type RestoreArgs = { entryImageRef: string; baseImageRef: string | null; stamp: number };

/** S5: swap an earlier character/item sheet back in. Throws `Rc3SheetRestoreError` on S7 refusals. */
export async function restorePropSheet(
  projectId: string,
  propId: string,
  args: RestoreArgs
): Promise<Rc3SheetWriteResult> {
  const ref = propRef(projectId, propId);
  return runTransaction(db, async (transaction) => {
    const snap = await transaction.get(ref);
    if (!snap.exists()) throw new Rc3SheetRestoreError('sheet_changed');
    const outcome = restorePatch('prop', snap.data() as PropDocument, args);
    if (!outcome.ok) throw new Rc3SheetRestoreError(outcome.code);
    const { sheetDraw } = outcome.patch;
    transaction.set(ref, { ...outcome.patch, sheetDraw: sheetDrawForMerge(sheetDraw) }, { merge: true });
    return result(held(sheetDraw), outcome.stamp, outcome.patch.sheetHistory);
  });
}

/** S5: swap an earlier background sheet back in (medium angle + `referenceImageRef`). */
export async function restoreBackgroundSheet(
  projectId: string,
  bgId: string,
  args: RestoreArgs
): Promise<Rc3SheetWriteResult> {
  const ref = backgroundRef(projectId, bgId);
  return runTransaction(db, async (transaction) => {
    const snap = await transaction.get(ref);
    if (!snap.exists()) throw new Rc3SheetRestoreError('sheet_changed');
    const outcome = restorePatch('background', snap.data() as BackgroundDocument, args);
    if (!outcome.ok) throw new Rc3SheetRestoreError(outcome.code);
    const { sheetDraw } = outcome.patch;
    transaction.set(ref, { ...outcome.patch, sheetDraw: sheetDrawForMerge(sheetDraw) }, { merge: true });
    return result(held(sheetDraw), outcome.stamp, outcome.patch.sheetHistory);
  });
}

/**
 * #1097 D1/D5: writes the English copy of a sheet row's description and the exact description it was made from, and
 * nothing else, so the PD's own text is never touched. Both fields in one write.
 *
 * #1121: a background's copy also says how it was made (`mode`) and, for a set rewrite, its Korean (`setKo`, removed
 * otherwise). Without `mode` the write is exactly the two fields (characters and items never pass one).
 */
export async function writeDescriptionEn(
  projectId: string,
  kind: 'character' | 'background' | 'item',
  docId: string,
  copy: { text: string; basis: string; mode?: 'set:v1' | 'literal'; setKo?: string }
): Promise<void> {
  const ref = kind === 'background' ? backgroundRef(projectId, docId) : propRef(projectId, docId);
  await updateDoc(ref, {
    descriptionEn: copy.text,
    descriptionEnBasis: copy.basis,
    ...(copy.mode && {
      descriptionEnMode: copy.mode,
      descriptionSetKo: copy.mode === 'set:v1' && copy.setKo ? copy.setKo : deleteField(),
    }),
  });
}
