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
  A3_COLUMNS,
  A4_COLUMNS,
  A5_COLUMNS,
  DATA_START_ROW,
  HINT_ROW,
  SAMPLE_ROW,
  SHEET_ROW_LIMIT,
  SHEETS,
  cellText,
  generatedColumns,
  mintSceneId,
  readSheetHeaders,
  sceneRoleFor,
  type JoinRow,
} from './adaptationWorkbook';
import type { AdaptedScene, StoryAdaptationDocument } from '../../src/components/Mithril/services/firestore/types';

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

  clear(sheets.a3, A3_COLUMNS.length);
  clear(sheets.a4, A4_COLUMNS.length);
  clear(sheets.a5, A5_COLUMNS.length);
}

function setCell(context: SheetContext, row: number, column: string, value: ExcelJS.CellValue) {
  const col = context.columns.get(column);
  if (col === undefined) return;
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

export interface WriteCaseInput {
  projectId: string;
  partIndex: number;
  caseId: string;
  doc: StoryAdaptationDocument;
  /** `buildPairId` from services/firestore/adaptationPairs, injected to keep this pure. */
  buildPairId: (projectId: string, partIndex: number, sceneUid: string) => string;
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
  setCell(a3, a3Row, 'episode_no', partIndex + 1);
  setCell(a3, a3Row, 'genre', doc.genre ?? '');
  if (doc.targetDurationSeconds !== undefined && doc.targetDurationSeconds !== null) {
    setCell(a3, a3Row, 'runtime_sec', doc.targetDurationSeconds);
  }
  if (doc.episodeGoal) setCell(a3, a3Row, 'episode_question', doc.episodeGoal);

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
