/**
 * Shared layout knowledge for the A workbook (`A_원문분석_각색_v1_5.xlsx`), used by both
 * `adaptation:xlsx-export` (#760) and `adaptation:xlsx-import` (#761).
 *
 * The workbook is a fixed template the adaptation writers were handed, not a shape we get
 * to choose. Everything here encodes what the file itself says, so the two scripts cannot
 * drift from it — or from each other.
 *
 * Nothing in this module imports Firebase; the exceljs-dependent helpers take a worksheet
 * and the pure ones take plain values, so the derivations stay unit-testable.
 */

import type ExcelJS from 'exceljs';

export const SHEETS = {
  episode: 'A3_회차',
  scenes: 'A4_씬_스크립트',
  pairs: 'A5_수정페어',
  /** Ours, not theirs — see JOIN_SHEET_HEADERS. */
  join: '_mithril',
} as const;

/**
 * Row layout, identical on A1/A2/A3/A4/A5:
 *   5 — column headers (`scene_id`, `case_id`, …)
 *   6 — per-column guidance (`[작업자] 씬 번호`, `[자동] 【조인 키】` …)
 *   7 — a worked example (CASE-0001 / SC-0001-02 / PAIR-0001)
 *   8+ — real data
 *
 * Row 8 is not a guess: every aggregate in the file starts there. A3's `scene_total_sec` is
 * `SUMPRODUCT(MAX(('A4_씬_스크립트'!$B$8:$B$600=$A7)*…))` and A6's first-pass rate is
 * `COUNTIF('A4_씬_스크립트'!M8:M600,"통과")/COUNTA(…)`, so the example row is deliberately
 * outside every range. Writing data at row 7 would leave it out of their own metric.
 */
export const HEADER_ROW = 5;
export const HINT_ROW = 6;
export const SAMPLE_ROW = 7;
export const DATA_START_ROW = 8;

/** Where the template's own data validation stops, so appended rows keep their dropdowns. */
export const SHEET_ROW_LIMIT = {
  [SHEETS.episode]: 300,
  [SHEETS.scenes]: 600,
  [SHEETS.pairs]: 607,
} as const;

export const A3_COLUMNS = [
  'case_id', 'plan_id', 'work_title', 'source_type', 'output_type', 'source_range',
  'episode_no', 'genre', 'runtime_sec', 'source_uri', 'ai_draft_uri', 'final_script_uri',
  'episode_question', 'dropped_elements', 'next_episode_hook', 'ref_used',
  'reference_status', 'expert_id_1', 'expert_id_2', 'input_date', 'view_count',
  'completion_rate', 'market_measured_date', 'scene_total_sec',
] as const;

export const A4_COLUMNS = [
  'scene_id', 'case_id', 'scene_no', 'start_sec', 'end_sec', 'scene_role',
  'characters_in_scene', 'source_excerpt', 'compression_note', 'scene_summary',
  'dialogue', 'source_segment_id', 'first_pass', 'note',
] as const;

export const A5_COLUMNS = [
  'pair_id', 'case_id', 'scene_id', 'ai_draft', 'expert_revision', 'reason_code',
  'why_one_line', 'adopted', 'logged_by', 'log_date',
] as const;

/** `scene_total_sec` is a formula (`SUMPRODUCT` over A4) and must never be written. */
export const A3_GENERATED_FORMULA_COLUMNS = new Set(['scene_total_sec']);

/**
 * Hidden bookkeeping sheet. The workbook has no column that can carry a Firestore
 * `projectId`/`partIndex` — `case_id` is `[자동] 시스템 부여`, so we mint the file's own
 * `CASE-0001` form for it and keep the real join here, out of the writer's way.
 *
 * This is also what lets `scene_id` stay in the sheet-native `SC-0001-02` form (its header
 * is marked 【조인 키】 B파일 B4와 연결) while the importer still resolves corrections by the
 * reorder-stable `sceneUid` from #734.
 */
export const JOIN_SHEET_HEADERS = [
  'case_id', 'project_id', 'part_index', 'scene_id', 'scene_uid',
] as const;

export interface JoinRow {
  caseId: string;
  projectId: string;
  partIndex: number;
  sceneId: string;
  sceneUid: string;
}

export function mintCaseId(sequence: number): string {
  return `CASE-${String(sequence).padStart(4, '0')}`;
}

/** `SC-0001-02` — the case's sequence, then the 1-based scene number, as the file samples. */
export function mintSceneId(caseId: string, sceneNo: number): string {
  const sequence = caseId.replace(/^CASE-/, '');
  return `SC-${sequence}-${String(sceneNo).padStart(2, '0')}`;
}

export function caseSequence(caseId: string): number | null {
  const match = /^CASE-(\d+)$/.exec(caseId);
  return match ? Number(match[1]) : null;
}

/**
 * A4's `scene_role` is a six-item Korean dropdown; we track `hookType` on three separate
 * axes (`hookType`, `scenePurpose`, `narrativeFunction`). This maps the one axis the sheet
 * has and is deliberately lossy — #760: "do not invent a fourth field". Export-only; the
 * importer never reads `scene_role` back.
 */
export const SCENE_ROLE_BY_HOOK_TYPE: Record<string, string> = {
  opening_hook: '훅',
  escalation: '전개',
  reveal: '전환',
  climax: '보상',
  resolution: '감정',
  cliffhanger: '클리프행어',
};

export function sceneRoleFor(hookType: string | undefined): string {
  return (hookType && SCENE_ROLE_BY_HOOK_TYPE[hookType]) || '';
}

/**
 * Locate the header row instead of assuming row 5, so a workbook whose banner rows were
 * edited still imports. Returns -1 when no row carries every required column.
 *
 * `readRow` takes a 1-based row number and returns that row's cell text, 0-indexed.
 */
export function findHeaderRow(
  readRow: (rowNumber: number) => string[],
  required: readonly string[],
  maxScanRows = 12
): number {
  for (let rowNumber = 1; rowNumber <= maxScanRows; rowNumber += 1) {
    const cells = new Set(readRow(rowNumber).map((cell) => cell.trim()));
    if (required.every((name) => cells.has(name))) return rowNumber;
  }
  return -1;
}

/** Cell text, flattened out of exceljs's richText/formula/date shapes. */
export function cellText(sheet: ExcelJS.Worksheet, row: number, col: number | undefined): string {
  if (col === undefined) return '';
  const value = sheet.getCell(row, col).value;
  if (value === null || value === undefined) return '';
  if (typeof value === 'object') {
    if ('richText' in value) {
      return (value as { richText: { text: string }[] }).richText.map((part) => part.text).join('').trim();
    }
    if ('text' in value) return String((value as { text: unknown }).text ?? '').trim();
    if ('result' in value) return String((value as { result: unknown }).result ?? '').trim();
    if (value instanceof Date) return value.toISOString().slice(0, 10);
    return '';
  }
  return String(value).trim();
}

export function rowText(sheet: ExcelJS.Worksheet, rowNumber: number): string[] {
  const values = sheet.getRow(rowNumber).values as unknown[];
  return values.slice(1).map((value) => {
    if (value === null || value === undefined) return '';
    if (typeof value === 'object' && 'richText' in (value as object)) {
      return (value as { richText: { text: string }[] }).richText.map((part) => part.text).join('');
    }
    return String(value);
  });
}

export interface SheetHeaders {
  headerRow: number;
  /** Column name -> 1-based column number. */
  columns: Map<string, number>;
}

/**
 * Header lookup that fails loudly. A missing column used to read as an empty string on
 * every row, which made a layout mismatch look like "no corrections found" and exit 0.
 */
export function readSheetHeaders(
  sheet: ExcelJS.Worksheet,
  required: readonly string[]
): SheetHeaders {
  const headerRow = findHeaderRow((rowNumber) => rowText(sheet, rowNumber), required);
  if (headerRow === -1) {
    throw new Error(
      `Sheet "${sheet.name}" has no header row carrying all of: ${required.join(', ')}. ` +
        `Expected them on row ${HEADER_ROW} of the A workbook — is this the right file?`
    );
  }

  const columns = new Map<string, number>();
  sheet.getRow(headerRow).eachCell((cell, colNumber) => {
    const text = String(cell.value ?? '').trim();
    if (text) columns.set(text, colNumber);
  });

  return { headerRow, columns };
}

/** Read the hidden join sheet. Returns an empty list when the workbook has none. */
export function readJoinSheet(workbook: ExcelJS.Workbook): JoinRow[] {
  const sheet = workbook.getWorksheet(SHEETS.join);
  if (!sheet) return [];

  const { headerRow, columns } = readSheetHeaders(sheet, JOIN_SHEET_HEADERS);
  const rows: JoinRow[] = [];

  for (let rowNumber = headerRow + 1; rowNumber <= sheet.rowCount; rowNumber += 1) {
    const caseId = cellText(sheet, rowNumber, columns.get('case_id'));
    const sceneId = cellText(sheet, rowNumber, columns.get('scene_id'));
    if (!caseId || !sceneId) continue;
    rows.push({
      caseId,
      projectId: cellText(sheet, rowNumber, columns.get('project_id')),
      partIndex: Number(cellText(sheet, rowNumber, columns.get('part_index'))) || 0,
      sceneId,
      sceneUid: cellText(sheet, rowNumber, columns.get('scene_uid')),
    });
  }

  return rows;
}

/** Replace the hidden join sheet with `rows`, creating it if absent. */
export function writeJoinSheet(workbook: ExcelJS.Workbook, rows: JoinRow[]): void {
  const existing = workbook.getWorksheet(SHEETS.join);
  if (existing) workbook.removeWorksheet(existing.id);

  const sheet = workbook.addWorksheet(SHEETS.join);
  // Bookkeeping, not content: hidden so the writer never sees it, and never `veryHidden`
  // — a workbook they cannot unhide is a workbook they cannot debug.
  sheet.state = 'hidden';
  sheet.addRow([
    'Mithril bookkeeping — do not edit. Maps the workbook back to Firestore (#733).',
  ]);
  sheet.addRow([...JOIN_SHEET_HEADERS]);
  for (const row of rows) {
    sheet.addRow([row.caseId, row.projectId, row.partIndex, row.sceneId, row.sceneUid]);
  }
}

export interface A4SheetRow {
  rowNumber: number;
  caseId: string;
  sceneId: string;
  firstPass: string;
}

export interface A5SheetRow {
  rowNumber: number;
  caseId: string;
  sceneId: string;
  aiDraft: string;
  expertRevision: string;
  reasonCode: string;
  whyOneLine: string;
  adopted: string;
  loggedBy: string;
}

/** Data rows of A4, in sheet order, skipping the banner/hint/example rows and blanks. */
export function readA4Rows(workbook: ExcelJS.Workbook): A4SheetRow[] {
  const sheet = workbook.getWorksheet(SHEETS.scenes);
  if (!sheet) throw new Error(`Workbook is missing required sheet: ${SHEETS.scenes}`);

  const { columns } = readSheetHeaders(sheet, A4_COLUMNS);
  const rows: A4SheetRow[] = [];

  for (let row = DATA_START_ROW; row <= SHEET_ROW_LIMIT[SHEETS.scenes]; row += 1) {
    const sceneId = cellText(sheet, row, columns.get('scene_id'));
    if (!sceneId) continue;
    rows.push({
      rowNumber: row,
      caseId: cellText(sheet, row, columns.get('case_id')),
      sceneId,
      firstPass: cellText(sheet, row, columns.get('first_pass')),
    });
  }
  return rows;
}

/** Data rows of A5, in sheet order — the order itself is what records a reorder. */
export function readA5Rows(workbook: ExcelJS.Workbook): A5SheetRow[] {
  const sheet = workbook.getWorksheet(SHEETS.pairs);
  if (!sheet) throw new Error(`Workbook is missing required sheet: ${SHEETS.pairs}`);

  const { columns } = readSheetHeaders(sheet, A5_COLUMNS);
  const rows: A5SheetRow[] = [];

  for (let row = DATA_START_ROW; row <= SHEET_ROW_LIMIT[SHEETS.pairs]; row += 1) {
    const sceneId = cellText(sheet, row, columns.get('scene_id'));
    if (!sceneId) continue;
    rows.push({
      rowNumber: row,
      caseId: cellText(sheet, row, columns.get('case_id')),
      sceneId,
      aiDraft: cellText(sheet, row, columns.get('ai_draft')),
      expertRevision: cellText(sheet, row, columns.get('expert_revision')),
      reasonCode: cellText(sheet, row, columns.get('reason_code')),
      whyOneLine: cellText(sheet, row, columns.get('why_one_line')),
      adopted: cellText(sheet, row, columns.get('adopted')),
      loggedBy: cellText(sheet, row, columns.get('logged_by')),
    });
  }
  return rows;
}

/**
 * Columns the file marks as generated — `[자동]` (system) or `[AI]` (model output, never
 * the writer's). Read off the guidance row rather than hardcoded, so the file stays the
 * authority on who owns which column. `[AI→작업자]` is *not* generated-only: the model
 * drafts it and the writer corrects it, which is the whole point of the exercise.
 */
export function generatedColumns(sheet: ExcelJS.Worksheet, hintRow: number): Set<number> {
  const generated = new Set<number>();
  sheet.getRow(hintRow).eachCell((cell, colNumber) => {
    const text = String(cell.value ?? '');
    if (text.startsWith('[자동]') || text.startsWith('[AI]')) generated.add(colNumber);
  });
  return generated;
}
