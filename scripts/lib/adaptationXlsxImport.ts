/**
 * Pure derivation logic for `npm run adaptation:xlsx-import` (#761, epic #733).
 *
 * Kept out of the script entry point so it can be unit-tested: the script itself may not
 * be imported from a test, because loading it runs `main()` and reaches Firestore. Nothing
 * here touches Firebase or the filesystem — it takes parsed sheet rows and the live
 * `originalScenes` array and returns what should be written.
 */

import type { AdaptationPairOp, AdaptedScene, ReasonCode } from '../../src/components/Mithril/services/firestore/types';
import { REASON_CODES } from '../../src/components/Mithril/StoryAdaptation/constants/reasonCodes';

export const REASON_CODE_SET = new Set<string>(REASON_CODES.map((option) => option.code));

/**
 * A5's 채택 column. The template's dropdown is 채택/미채택/**보류** — 보류 ("on hold") is a
 * third state, not a rejection, and maps to `undefined`: `AdaptationPairDocument.adopted`
 * already reads absent as "not reviewed yet", which is exactly what 보류 means. Only an
 * explicit 미채택 excludes the pair from the aggregate.
 *
 * Y/N is accepted too, so workbooks produced by the pre-template export still import.
 */
export const ADOPTED_VALUES = new Map<string, boolean | undefined>([
  ['채택', true],
  ['미채택', false],
  ['보류', undefined],
  ['Y', true],
  ['N', false],
]);

export interface A5Row {
  rowNumber: number;
  /** The sheet's own `scene_id` (`SC-0001-02`), not a `sceneUid` — the caller resolves it
   *  through the workbook's hidden join sheet before deriving anything. */
  sceneId: string;
  aiDraft: string;
  expertRevision: string;
  reasonCode: string;
  whyOneLine: string;
  adopted: string;
  /** A5's `logged_by`. The workbook records the writer per row, so it beats a CLI flag
   *  that stamps one identity across the whole file. */
  loggedBy: string;
}

export interface RowError {
  sheet: string;
  row: number;
  message: string;
}

export interface DerivedCorrection {
  sceneUid: string;
  op: AdaptationPairOp;
  /** `null` for delete. Otherwise a clone of `original` — see the function doc below for
   *  why a patch only ever touches `actionScript`. */
  edited: AdaptedScene | null;
  fromIndex: number | null;
  toIndex: number | null;
  reasonCode: ReasonCode | null;
  reasonNote: string;
  adopted: boolean | undefined;
}

/** Position of a scene in the frozen original, by the stable `sceneUid` from #734. The
 *  caller maps the sheet's `SC-` id to a `sceneUid` first, via the hidden join sheet. */
export function originalIndexOf(scenes: AdaptedScene[], sceneUid: string): number {
  return scenes.findIndex((scene) => scene.sceneUid === sceneUid);
}

/**
 * Physical A5 row order is the only record of where a scene moved to (`toIndex`), so it is
 * trustworthy only when every scene is still present exactly once. Deleting a row in Excel
 * — the obvious way to express "cut this scene", and not the one the sheet asks for —
 * shifts every row below it and would import each of them as a spurious `op: 'reorder'`.
 *
 * So: a missing scene is a hard error naming the scene and telling the worker to leave the
 * row in place with `reason_code: CUT-01`; a duplicated `scene_id` is a hard error naming
 * the offending row. Both are reported against the sheet rather than coerced.
 *
 * Works in the sheet's own id space (`SC-0001-02`); `expectedSceneIds` is the case's scene
 * list in frozen-original order.
 */
export function validateA5Coverage(
  rows: Pick<A5Row, 'rowNumber' | 'sceneId'>[],
  expectedSceneIds: readonly string[]
): RowError[] {
  const errors: RowError[] = [];
  const seen = new Map<string, number>();

  for (const row of rows) {
    const firstRow = seen.get(row.sceneId);
    if (firstRow !== undefined) {
      errors.push({
        sheet: 'A5_수정페어',
        row: row.rowNumber,
        message: `Duplicate scene_id "${row.sceneId}" — already present on row ${firstRow}. Each scene must appear exactly once.`,
      });
      continue;
    }
    seen.set(row.sceneId, row.rowNumber);
  }

  expectedSceneIds.forEach((sceneId, index) => {
    if (seen.has(sceneId)) return;
    errors.push({
      sheet: 'A5_수정페어',
      row: 1,
      message:
        `Scene "${sceneId}" (scene_no ${index + 1}) is missing from the sheet. Do not delete rows — ` +
        'row order is how a reorder is recorded, so a deleted row silently moves every scene below it. ' +
        'To cut a scene, leave its row in place with expert_revision blank and reason_code CUT-01.',
    });
  });

  return errors;
}

/**
 * Op derivation (#761 "Derive, do not trust"):
 *   - delete: expert_revision blank AND reason_code is CUT-01 (the taxonomy's own
 *     "unnecessary scene" code — there is no separate cut checkbox on the sheet)
 *   - reorder: only the row's physical position changed (text unchanged)
 *   - patch: text changed (a position change, if any, is still recorded on the pair —
 *     see AdaptationPairDocument.fromIndex's field comment on why a later patch must not
 *     erase an earlier move)
 *   - no correction: neither text nor position changed — returns `null`, the row is skipped
 *
 * `edited` for a patch is lossy by construction: the sheet captures free-text prose, not a
 * re-authored clip breakdown, so the revision replaces `actionScript` on a clone of
 * `original` and every other field (clips, characters, cinematics) is carried over
 * unchanged. This is a deliberate simplification — full clip-level re-authoring stays in
 * the in-app editor.
 *
 * `original` is always the live `originalScenes[fromIndex]` the caller passes in — the
 * sheet's own `ai_draft` column is read only to detect whether the worker actually changed
 * anything (`expertRevision !== aiDraft`), never as the source of truth for scene content.
 * A tampered `ai_draft` cell therefore cannot smuggle a different "original" into the pair.
 */
export function deriveCorrection(
  row: A5Row,
  original: AdaptedScene,
  fromIndex: number,
  toIndex: number,
  errors: RowError[]
): DerivedCorrection | null {
  let reasonCode: ReasonCode | null = null;
  if (row.reasonCode) {
    if (!REASON_CODE_SET.has(row.reasonCode)) {
      errors.push({
        sheet: 'A5_수정페어',
        row: row.rowNumber,
        message: `Unknown reason_code "${row.reasonCode}" — must be one of ${[...REASON_CODE_SET].join(', ')}`,
      });
      return null;
    }
    reasonCode = row.reasonCode as ReasonCode;
  }

  let adopted: boolean | undefined;
  if (row.adopted) {
    const key = row.adopted.trim().toUpperCase();
    if (!ADOPTED_VALUES.has(key)) {
      errors.push({
        sheet: 'A5_수정페어',
        row: row.rowNumber,
        message: `Unknown adopted value "${row.adopted}" — must be ${[...ADOPTED_VALUES.keys()].join(', ')}, or blank`,
      });
      return null;
    }
    adopted = ADOPTED_VALUES.get(key);
  }

  const expertRevision = row.expertRevision.trim();
  const aiDraft = row.aiDraft.trim();
  const hasTextEdit = expertRevision !== '' && expertRevision !== aiDraft;
  const moved = fromIndex !== toIndex;
  const isCut = expertRevision === '' && reasonCode === 'CUT-01';

  if (!original.sceneUid) {
    errors.push({
      sheet: 'A5_수정페어',
      row: row.rowNumber,
      message: `Scene at position ${fromIndex} has no sceneUid (document predates #734) — cannot import corrections for this scene.`,
    });
    return null;
  }

  if (isCut) {
    return {
      sceneUid: original.sceneUid,
      op: 'delete',
      edited: null,
      fromIndex: null,
      toIndex: null,
      reasonCode,
      reasonNote: row.whyOneLine,
      adopted,
    };
  }

  if (moved && !hasTextEdit) {
    return {
      sceneUid: original.sceneUid,
      op: 'reorder',
      edited: original,
      fromIndex,
      toIndex,
      reasonCode,
      reasonNote: row.whyOneLine,
      adopted,
    };
  }

  if (hasTextEdit) {
    return {
      sceneUid: original.sceneUid,
      op: 'patch',
      edited: { ...original, actionScript: [expertRevision] },
      fromIndex: moved ? fromIndex : null,
      toIndex: moved ? toIndex : null,
      reasonCode,
      reasonNote: row.whyOneLine,
      adopted,
    };
  }

  // Untouched row — nothing to import.
  return null;
}

/**
 * first_pass is a cross-check the worker fills in, not the source of truth (#761) — the
 * importer derives the expected value itself and only warns on mismatch.
 *
 * Any correction at all means the scene did not pass untouched, a reorder included: A6
 * defines the metric as "감독이 손대지 않고 그대로 통과시킨 씬 비율", and #762's rate counts
 * every scene with a pair against it. Reporting a moved scene as 통과 here would put the
 * cross-check and the metric in disagreement. `null` — no correction derived for the
 * scene — is the only 통과.
 */
export function expectedFirstPass(correction: DerivedCorrection | null): '통과' | '수정' {
  return correction === null ? '통과' : '수정';
}
