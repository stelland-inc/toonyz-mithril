/**
 * Writes one case into the A workbook (#760, epic #733). Split out of
 * `scripts/adaptation-xlsx-export.ts` so the sheet mutation can be tested against the real
 * template without Firestore — the script keeps the CLI, the Firestore read, and case-id
 * allocation, and hands plain data here.
 *
 * Every write targets the rows the file's own formulas expect (row 8 onward, see
 * adaptationWorkbook.ts) and touches only columns the workbook marks as generated or that
 * the AI drafts. Columns the writer owns — `first_pass` after the first seed, `note`, and
 * every A5 column past `ai_draft` — are never overwritten by a re-export.
 */

import type ExcelJS from 'exceljs';
import {
  A1_COLUMNS,
  A2_COLUMNS,
  A3_COLUMNS,
  A4_COLUMNS,
  A5_COLUMNS,
  DATA_START_ROW,
  HINT_ROW,
  OUTPUT_TYPE,
  SAMPLE_ROW,
  SHEET_ROW_LIMIT,
  SHEETS,
  SOURCE_TYPE_BY_PROJECT_TYPE,
  cellText,
  generatedColumns,
  koreanGenre,
  mintSceneId,
  mintSplitId,
  readSheetHeaders,
  sceneRoleFor,
  type JoinRow,
  type PlanJoinRow,
} from './adaptationWorkbook';
import type {
  AdaptedScene,
  ProjectMetadata,
  StoryAdaptationDocument,
  StorySplitsDocument,
} from '../../src/components/Mithril/services/firestore/types';

/** Rows past the last written one that also stay unlocked, so the writer can add scenes. */
const EDITABLE_BUFFER_ROWS = 50;

const LOCKED_FILL: ExcelJS.Fill = {
  type: 'pattern',
  pattern: 'solid',
  fgColor: { argb: 'FFEFEFEF' },
};

export interface SheetContext {
  sheet: ExcelJS.Worksheet;
  headerRow: number;
  columns: Map<string, number>;
  generated: Set<number>;
}

export interface WorkbookSheets {
  a1: SheetContext;
  a2: SheetContext;
  a3: SheetContext;
  a4: SheetContext;
  a5: SheetContext;
}

export function openSheet(
  workbook: ExcelJS.Workbook,
  name: string,
  required: readonly string[]
): SheetContext {
  const sheet = workbook.getWorksheet(name);
  if (!sheet) throw new Error(`Workbook is missing required sheet: ${name}`);
  const { headerRow, columns } = readSheetHeaders(sheet, required);
  return { sheet, headerRow, columns, generated: generatedColumns(sheet, HINT_ROW) };
}

export function openWorkbookSheets(workbook: ExcelJS.Workbook): WorkbookSheets {
  return {
    a1: openSheet(workbook, SHEETS.plan, A1_COLUMNS),
    a2: openSheet(workbook, SHEETS.split, A2_COLUMNS),
    // scene_total_sec is a formula column; requiring it would be fine, but excluding it
    // keeps the required-set to columns we actually read or write.
    a3: openSheet(workbook, SHEETS.episode, A3_COLUMNS.filter((c) => c !== 'scene_total_sec')),
    a4: openSheet(workbook, SHEETS.scenes, A4_COLUMNS),
    a5: openSheet(workbook, SHEETS.pairs, A5_COLUMNS),
  };
}

/**
 * Clear the template's worked example. It sits outside every formula range, but its ids
 * (`CASE-0001` / `SC-0001-02` / `PAIR-0001`) collide with the ones we mint, and no importer
 * can tell a sample row from a real one. A0 and A4b keep the written guidance.
 */
export function clearSampleRows(sheets: WorkbookSheets): void {
  const clear = (context: SheetContext, columnCount: number) => {
    for (let col = 1; col <= columnCount; col += 1) {
      const cell = context.sheet.getCell(SAMPLE_ROW, col);
      if (typeof cell.value === 'object' && cell.value && 'formula' in cell.value) continue;
      cell.value = null;
    }
  };

  clear(sheets.a1, A1_COLUMNS.length);
  clear(sheets.a2, A2_COLUMNS.length);
  clear(sheets.a3, A3_COLUMNS.length);
  clear(sheets.a4, A4_COLUMNS.length);
  clear(sheets.a5, A5_COLUMNS.length);
}

function setCell(context: SheetContext, row: number, column: string, value: ExcelJS.CellValue) {
  const col = context.columns.get(column);
  if (col === undefined) return;
  context.sheet.getCell(row, col).value = value;
}

/**
 * Seed a column the sheet assigns to the writer (`[작업자]`) without ever overwriting what
 * they put there. A1/A2 are their sheets — we are pre-filling what Mithril happens to know,
 * not claiming the columns. A blank value is skipped entirely so an empty derivation never
 * clears a filled cell.
 */
function seedCell(context: SheetContext, row: number, column: string, value: ExcelJS.CellValue) {
  const col = context.columns.get(column);
  if (col === undefined) return;
  if (value === '' || value === null || value === undefined) return;
  if (cellText(context.sheet, row, col)) return;
  context.sheet.getCell(row, col).value = value;
}

/** First row at or after `DATA_START_ROW` with no value in `key`. */
function firstFreeRow(context: SheetContext, key: string, limit: number): number {
  const col = context.columns.get(key);
  for (let row = DATA_START_ROW; row <= limit; row += 1) {
    if (!cellText(context.sheet, row, col)) return row;
  }
  throw new Error(
    `Sheet "${context.sheet.name}" is full — the template's validated range ends at row ${limit}.`
  );
}

/** Every existing data row, keyed by the value of `key`. */
function rowsForKey(context: SheetContext, key: string, limit: number) {
  const keyCol = context.columns.get(key);
  const rows = new Map<string, number>();
  for (let row = DATA_START_ROW; row <= limit; row += 1) {
    const value = cellText(context.sheet, row, keyCol);
    if (value) rows.set(value, row);
  }
  return rows;
}

/** Existing rows for one case, keyed by the value of `key`. */
function rowsForCase(context: SheetContext, caseId: string, key: string, limit: number) {
  const caseCol = context.columns.get('case_id');
  const keyCol = context.columns.get(key);
  const rows = new Map<string, number>();
  for (let row = DATA_START_ROW; row <= limit; row += 1) {
    if (cellText(context.sheet, row, caseCol) !== caseId) continue;
    const value = cellText(context.sheet, row, keyCol);
    if (value) rows.set(value, row);
  }
  return rows;
}

/**
 * Lock the generated columns and leave the rest editable, using the file's own guidance row
 * as the authority (`[자동]`/`[AI]` = ours, `[AI→작업자]` = drafted by us and corrected by
 * them). This is what makes overwriting `ai_draft` structurally impossible rather than
 * merely discouraged, which was #760's actual ask.
 */
function protectSheet(context: SheetContext, lastRow: number, limit: number) {
  const lastEditable = Math.min(lastRow + EDITABLE_BUFFER_ROWS, limit);
  const columnCount = Math.max(...[...context.columns.values()]);

  for (let row = DATA_START_ROW; row <= lastEditable; row += 1) {
    for (let col = 1; col <= columnCount; col += 1) {
      const locked = context.generated.has(col);
      const cell = context.sheet.getCell(row, col);
      // Assign a NEW style object rather than mutating `cell.protection` / `cell.fill`.
      // exceljs hands every cell sharing an xf the same style instance, so mutating one
      // cell's protection silently re-styles the whole band — which read back as
      // "ai_draft is unlocked" because the last worker column written won.
      cell.style = {
        ...cell.style,
        protection: { locked },
        ...(locked && cell.value !== null && cell.value !== undefined ? { fill: LOCKED_FILL } : {}),
      };
    }
  }

  context.sheet.protect('', {
    selectLockedCells: true,
    selectUnlockedCells: true,
    formatCells: true,
  });
}

function sceneDraftText(scene: AdaptedScene): string {
  const parts: string[] = [scene.sceneTitle, scene.narrativeBeat].filter(Boolean);
  const actionLines = Array.isArray(scene.actionScript)
    ? scene.actionScript
    : scene.actionScript
      ? [scene.actionScript]
      : [];
  parts.push(...actionLines);
  return parts.join('\n');
}

function joinDialogue(scene: AdaptedScene): string {
  const lines = (scene.clips ?? [])
    .map((clip) => clip.dialogue?.trim())
    .filter((line): line is string => Boolean(line));
  return lines.length > 0 ? lines.join('\n') : '무대사';
}

function sceneDurationSeconds(scene: AdaptedScene): number {
  return (scene.clips ?? []).reduce((sum, clip) => sum + (clip.estimatedDurationSeconds ?? 0), 0);
}

/**
 * A2's `cut_point_reason` — 【핵심】왜 여기서 끊었는가, one sentence.
 *
 * StorySplitter returns three cliffhangers per part in a fixed order, and only the third
 * is about the cut: `_render_pass2` (`app/prompts/story_splitter.py`) asks for BEGINNING
 * (도입부 훅), MIDDLE (중반부), ENDING (절단면), with each `reason` explaining why that
 * sentence works *at that position*. Joining all three would put two mid-episode hook
 * rationales into the column the sheet cares most about.
 *
 * Takes the last entry rather than index 2: the episode-split path (#679) does not
 * guarantee exactly three, and 절단면 is last in either shape.
 */
function cutPointReason(part: { cliffhangers?: { reason?: string }[] }): string {
  const reasons = (part.cliffhangers ?? []).map((c) => c.reason?.trim()).filter(Boolean);
  return reasons.length > 0 ? (reasons[reasons.length - 1] as string) : '';
}

export interface WritePlanInput {
  projectId: string;
  planId: string;
  workId: string;
  project: ProjectMetadata | null;
  splits: StorySplitsDocument | null;
  /** Every part's adaptation doc, for the episode count and target runtime. */
  adaptations: Record<number, StoryAdaptationDocument>;
  /** Parts that reached A3, so A2 can carry the `case_id` link the sheet expects. */
  caseIdByPart: Map<number, string>;
}

/**
 * A1 (the work's adaptation plan) and A2 (where each episode cuts), from StorySplitter.
 *
 * A1 is one row per project: in Mithril a project is one uploaded source that StorySplitter
 * cuts into episodes, which is exactly what the sheet calls a work. A2 is one row per part.
 *
 * Only `plan_id` / `split_id` are `[자동]`; everything else on these two sheets belongs to
 * the writer, so it is seeded and never refreshed. Four A1 columns stay empty because
 * nothing in the pipeline records them — `keep_axis`, `drop_axis`, `series_question`,
 * `tone_keywords` — and so do A2's `source_from`/`source_to`/`episode_core_event`. Guessing
 * them would put invented planning decisions in front of the person making them.
 */
export function writePlan(sheets: WorkbookSheets, input: WritePlanInput): PlanJoinRow[] {
  const { a1, a2 } = sheets;
  const { projectId, planId, workId, project, splits, adaptations, caseIdByPart } = input;

  const partIndexes = Object.keys(adaptations).map(Number).sort((a, b) => a - b);
  const firstAdaptation = partIndexes.length > 0 ? adaptations[partIndexes[0]] : undefined;

  const a1Row =
    rowsForKey(a1, 'plan_id', SHEET_ROW_LIMIT[SHEETS.plan]).get(planId) ??
    firstFreeRow(a1, 'plan_id', SHEET_ROW_LIMIT[SHEETS.plan]);

  setCell(a1, a1Row, 'plan_id', planId);
  seedCell(a1, a1Row, 'work_id', workId);
  seedCell(a1, a1Row, 'work_title', project?.name ?? '');
  seedCell(a1, a1Row, 'source_type', SOURCE_TYPE_BY_PROJECT_TYPE[project?.projectType ?? ''] ?? '');
  seedCell(a1, a1Row, 'source_genre', koreanGenre(firstAdaptation?.genre));
  seedCell(a1, a1Row, 'output_type', OUTPUT_TYPE);
  if (splits?.parts?.length) seedCell(a1, a1Row, 'target_episode_count', splits.parts.length);
  if (firstAdaptation?.targetDurationSeconds) {
    seedCell(a1, a1Row, 'target_runtime_sec', firstAdaptation.targetDurationSeconds);
  }

  // The sheet wants "5명 — 주인공, 황제, …". characterSummary is per-episode, so the union
  // across every adapted part is the closest thing to a series cast we hold.
  const cast = [...new Set(partIndexes.flatMap((part) => adaptations[part]?.characterSummary ?? []))];
  if (cast.length > 0) seedCell(a1, a1Row, 'main_characters', `${cast.length}명 — ${cast.join(', ')}`);

  const joinRows: PlanJoinRow[] = [];
  const parts = splits?.parts ?? [];

  parts.forEach((part, index) => {
    const episodeNo = part.episodeNumber ?? index + 1;
    const splitId = mintSplitId(planId, episodeNo);
    const row =
      rowsForKey(a2, 'split_id', SHEET_ROW_LIMIT[SHEETS.split]).get(splitId) ??
      firstFreeRow(a2, 'split_id', SHEET_ROW_LIMIT[SHEETS.split]);

    setCell(a2, row, 'split_id', splitId);
    setCell(a2, row, 'plan_id', planId);
    seedCell(a2, row, 'episode_no', episodeNo);
    seedCell(a2, row, 'cut_point_reason', cutPointReason(part));
    // The sheet wants 다음 화로 넘긴 미해결 질문 — a description of the unresolved thread.
    // `cliffhangerSentence` is a verbatim source sentence, so this is the right moment in
    // the wrong shape. Kept because it points the writer at the cut; they rewrite in place
    // and seedCell will not fight them.
    seedCell(a2, row, 'carry_over', part.cliffhangerSentence ?? '');

    const caseId = caseIdByPart.get(index);
    if (caseId) seedCell(a2, row, 'case_id', caseId);
    // 분할확정 the moment StorySplitter froze the cut; 각색진행 once a case exists. The
    // writer moves it to 각색완료 — that is their sign-off, not ours to make.
    seedCell(a2, row, 'split_status', caseId ? '각색진행' : '분할확정');

    joinRows.push({ planId, workId, projectId, partIndex: index, splitId });
  });

  return joinRows;
}

export interface WriteCaseInput {
  projectId: string;
  partIndex: number;
  caseId: string;
  doc: StoryAdaptationDocument;
  /** `buildPairId` from services/firestore/adaptationPairs, injected to keep this pure. */
  buildPairId: (projectId: string, partIndex: number, sceneUid: string) => string;
  /** Project-level context for A3's seeded columns. All optional — a case exports without
   *  them, it just leaves more for the writer. */
  planId?: string;
  workTitle?: string;
  projectType?: string;
  /** `parts[partIndex].episodeNumber` from StorySplitter; falls back to `partIndex + 1`. */
  episodeNo?: number;
  /** `parts[partIndex].cliffhangerSentence` — A3's 다음 화로 넘긴 것. */
  nextEpisodeHook?: string;
}

export interface WriteCaseResult {
  caseId: string;
  partIndex: number;
  sceneCount: number;
  joinRows: JoinRow[];
}

export function writeCase(sheets: WorkbookSheets, input: WriteCaseInput): WriteCaseResult {
  const { a3, a4, a5 } = sheets;
  const { projectId, partIndex, caseId, doc, buildPairId } = input;
  const scenes = doc.originalScenes ?? [];

  // A3 — one row per case. Only the columns Firestore actually knows; the rest belong to
  // the writer (source_uri, expert ids, market numbers) and stay blank rather than guessed.
  const a3Row =
    rowsForCase(a3, caseId, 'case_id', SHEET_ROW_LIMIT[SHEETS.episode]).get(caseId) ??
    firstFreeRow(a3, 'case_id', SHEET_ROW_LIMIT[SHEETS.episode]);
  setCell(a3, a3Row, 'case_id', caseId);
  seedCell(a3, a3Row, 'episode_no', input.episodeNo ?? partIndex + 1);
  // Their dropdown, not our enum — `koreanGenre` blanks anything it cannot map cleanly
  // rather than writing an English value into a Korean list.
  seedCell(a3, a3Row, 'genre', koreanGenre(doc.genre));
  seedCell(a3, a3Row, 'source_type', SOURCE_TYPE_BY_PROJECT_TYPE[input.projectType ?? ''] ?? '');
  seedCell(a3, a3Row, 'output_type', OUTPUT_TYPE);
  seedCell(a3, a3Row, 'work_title', input.workTitle ?? '');
  seedCell(a3, a3Row, 'plan_id', input.planId ?? '');
  // ragSkipped is the only 레퍼런스 signal we hold; reference_status is a 2-person sign-off
  // and stays the writer's.
  if (doc.ragSkipped !== undefined) seedCell(a3, a3Row, 'ref_used', doc.ragSkipped ? '미사용' : '사용');
  if (doc.targetDurationSeconds !== undefined && doc.targetDurationSeconds !== null) {
    seedCell(a3, a3Row, 'runtime_sec', doc.targetDurationSeconds);
  }
  if (doc.episodeGoal) seedCell(a3, a3Row, 'episode_question', doc.episodeGoal);
  if (input.nextEpisodeHook) seedCell(a3, a3Row, 'next_episode_hook', input.nextEpisodeHook);

  const existingA4 = rowsForCase(a4, caseId, 'scene_id', SHEET_ROW_LIMIT[SHEETS.scenes]);
  const existingA5 = rowsForCase(a5, caseId, 'scene_id', SHEET_ROW_LIMIT[SHEETS.pairs]);

  const joinRows: JoinRow[] = [];
  let cursorSec = 0;
  let lastA4Row = DATA_START_ROW;
  let lastA5Row = DATA_START_ROW;

  scenes.forEach((scene, index) => {
    const sceneNo = index + 1;
    const sceneId = mintSceneId(caseId, sceneNo);
    const startSec = cursorSec;
    const endSec = cursorSec + sceneDurationSeconds(scene);
    cursorSec = endSec;

    const row = existingA4.get(sceneId) ?? firstFreeRow(a4, 'scene_id', SHEET_ROW_LIMIT[SHEETS.scenes]);
    lastA4Row = Math.max(lastA4Row, row);

    setCell(a4, row, 'scene_id', sceneId);
    setCell(a4, row, 'case_id', caseId);
    setCell(a4, row, 'scene_no', sceneNo);
    setCell(a4, row, 'start_sec', startSec);
    setCell(a4, row, 'end_sec', endSec);
    setCell(a4, row, 'scene_role', sceneRoleFor(scene.hookType));
    setCell(a4, row, 'characters_in_scene', (scene.charactersFeatured ?? []).join(', '));
    setCell(a4, row, 'source_excerpt', scene.sourceExcerpt ?? '');
    setCell(a4, row, 'compression_note', scene.compressionNote ?? '');
    setCell(a4, row, 'scene_summary', scene.narrativeBeat);
    setCell(a4, row, 'dialogue', joinDialogue(scene));
    setCell(a4, row, 'source_segment_id', scene.sourceSegmentId ?? '');
    // Seeded once and never refreshed — A6's success metric reads this column
    // (`COUNTIF(A4!M8:M600,"통과")`), so overwriting it would reset their dashboard.
    if (!existingA4.has(sceneId)) setCell(a4, row, 'first_pass', '통과');

    // A5 — one seeded row per scene. ai_draft is refreshed (it mirrors the frozen original,
    // which does not move); every worker column is left exactly as found.
    const pairRow =
      existingA5.get(sceneId) ?? firstFreeRow(a5, 'scene_id', SHEET_ROW_LIMIT[SHEETS.pairs]);
    lastA5Row = Math.max(lastA5Row, pairRow);
    setCell(a5, pairRow, 'pair_id', scene.sceneUid ? buildPairId(projectId, partIndex, scene.sceneUid) : '');
    setCell(a5, pairRow, 'case_id', caseId);
    setCell(a5, pairRow, 'scene_id', sceneId);
    setCell(a5, pairRow, 'ai_draft', sceneDraftText(scene));

    joinRows.push({ caseId, projectId, partIndex, sceneId, sceneUid: scene.sceneUid ?? '' });
  });

  protectSheet(a4, lastA4Row, SHEET_ROW_LIMIT[SHEETS.scenes]);
  protectSheet(a5, lastA5Row, SHEET_ROW_LIMIT[SHEETS.pairs]);

  return { caseId, partIndex, sceneCount: scenes.length, joinRows };
}
