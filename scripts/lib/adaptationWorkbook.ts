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
  plan: 'A1_원문분석',
  split: 'A2_회차분할',
  episode: 'A3_회차',
  scenes: 'A4_씬_스크립트',
  pairs: 'A5_수정페어',
  /** Ours, not theirs — see JOIN_SHEET_HEADERS. */
  join: '_mithril',
  planJoin: '_mithril_plans',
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
  [SHEETS.plan]: 100,
  [SHEETS.split]: 400,
  [SHEETS.episode]: 300,
  [SHEETS.scenes]: 600,
  [SHEETS.pairs]: 607,
} as const;

export const A1_COLUMNS = [
  'plan_id', 'work_id', 'work_title', 'source_type', 'source_genre', 'source_volume',
  'output_type', 'target_episode_count', 'target_runtime_sec', 'source_range_used',
  'keep_axis', 'drop_axis', 'main_characters', 'series_question', 'tone_keywords',
  'plan_status', 'worker_id', 'ai_model', 'plan_date',
] as const;

export const A2_COLUMNS = [
  'split_id', 'plan_id', 'episode_no', 'source_from', 'source_to', 'episode_core_event',
  'cut_point_reason', 'carry_over', 'case_id', 'split_status',
] as const;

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

/** A1 is one row per *work* — in Mithril, one project: one uploaded source that
 *  StorySplitter cuts into episodes. `PLAN-001` / `WORK-045` per the sheet's samples. */
export function mintPlanId(sequence: number): string {
  return `PLAN-${String(sequence).padStart(3, '0')}`;
}

export function mintWorkId(sequence: number): string {
  return `WORK-${String(sequence).padStart(3, '0')}`;
}

/** `SPL-001-03` — the plan's sequence, then the episode number. */
export function mintSplitId(planId: string, episodeNo: number): string {
  return `SPL-${planId.replace(/^PLAN-/, '')}-${String(episodeNo).padStart(2, '0')}`;
}

export function planSequence(planId: string): number | null {
  const match = /^PLAN-(\d+)$/.exec(planId);
  return match ? Number(match[1]) : null;
}

/** A1/A3 `source_type`, from the project's pipeline. The sheet's own three values. */
export const SOURCE_TYPE_BY_PROJECT_TYPE: Record<string, string> = {
  'text-to-video': '웹소설',
  'text-to-video-nsfw': '웹소설',
  'text-to-video-anime-bg': '웹소설',
  'text-to-video-nsfw-anime-bg': '웹소설',
  'webnovel-trailer': '웹소설',
  'webnovel-trailer-nsfw': '웹소설',
  'webtoon-to-video': '웹툰',
  'webtoon-to-video-nsfw': '웹툰',
  'manga-to-webtoon': '망가',
  'manga-to-webtoon-nsfw': '망가',
  'manga-to-video': '망가',
  'manga-to-video-nsfw': '망가',
};

/** Every Mithril pipeline outputs animation; 숏폼 드라마 (live action) has no source here. */
export const OUTPUT_TYPE = '숏폼 애니메이션';

/**
 * Our genre values (`CharacterSheetGenerator`'s `GENRE_OPTIONS`) against the sheet's
 * dropdown. Only the unambiguous ones are mapped — `romance` splits into their
 * 로맨스판타지/현대로맨스, and `isekai`/`horror`/`slice-of-life`/`sci-fi` have no target at
 * all. Those return '' so the writer picks from the dropdown, per the file's own rule
 * ("모르면 비웁니다"): a blank the writer fills beats a wrong value they never notice.
 */
export const KOREAN_GENRE: Record<string, string> = {
  fantasy: '판타지',
  action: '액션',
  mystery: '미스터리·스릴러',
};

export function koreanGenre(genre: string | undefined): string {
  if (!genre) return '';
  return KOREAN_GENRE[genre.trim().toLowerCase()] ?? '';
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

/** Plan-level bookkeeping — A1's `plan_id`/`work_id` and A2's `split_id`, per part. */
export const PLAN_JOIN_HEADERS = [
  'plan_id', 'work_id', 'project_id', 'part_index', 'split_id',
] as const;

export interface PlanJoinRow {
  planId: string;
  workId: string;
  projectId: string;
  partIndex: number;
  splitId: string;
}

function readHiddenSheet<T>(
  workbook: ExcelJS.Workbook,
  name: string,
  headers: readonly string[],
  build: (get: (column: string) => string) => T | null
): T[] {
  const sheet = workbook.getWorksheet(name);
  if (!sheet) return [];

  const { headerRow, columns } = readSheetHeaders(sheet, headers);
  const rows: T[] = [];

  for (let rowNumber = headerRow + 1; rowNumber <= sheet.rowCount; rowNumber += 1) {
    const row = build((column) => cellText(sheet, rowNumber, columns.get(column)));
    if (row) rows.push(row);
  }

  return rows;
}

function writeHiddenSheet(
  workbook: ExcelJS.Workbook,
  name: string,
  headers: readonly string[],
  rows: (string | number)[][]
): void {
  const existing = workbook.getWorksheet(name);
  if (existing) workbook.removeWorksheet(existing.id);

  const sheet = workbook.addWorksheet(name);
  // Bookkeeping, not content: hidden so the writer never sees it, and never `veryHidden`
  // — a workbook they cannot unhide is a workbook they cannot debug.
  sheet.state = 'hidden';
  sheet.addRow([
    'Mithril bookkeeping — do not edit. Maps the workbook back to Firestore (#733).',
  ]);
  sheet.addRow([...headers]);
  for (const row of rows) sheet.addRow(row);
}

/** Read the hidden scene-level join sheet. Empty when the workbook has none. */
export function readJoinSheet(workbook: ExcelJS.Workbook): JoinRow[] {
  return readHiddenSheet(workbook, SHEETS.join, JOIN_SHEET_HEADERS, (get) => {
    const caseId = get('case_id');
    const sceneId = get('scene_id');
    if (!caseId || !sceneId) return null;
    return {
      caseId,
      projectId: get('project_id'),
      partIndex: Number(get('part_index')) || 0,
      sceneId,
      sceneUid: get('scene_uid'),
    };
  });
}

export function writeJoinSheet(workbook: ExcelJS.Workbook, rows: JoinRow[]): void {
  writeHiddenSheet(
    workbook,
    SHEETS.join,
    JOIN_SHEET_HEADERS,
    rows.map((row) => [row.caseId, row.projectId, row.partIndex, row.sceneId, row.sceneUid])
  );
}

export function readPlanJoinSheet(workbook: ExcelJS.Workbook): PlanJoinRow[] {
  return readHiddenSheet(workbook, SHEETS.planJoin, PLAN_JOIN_HEADERS, (get) => {
    const planId = get('plan_id');
    const projectId = get('project_id');
    if (!planId || !projectId) return null;
    return {
      planId,
      workId: get('work_id'),
      projectId,
      partIndex: Number(get('part_index')) || 0,
      splitId: get('split_id'),
    };
  });
}

export function writePlanJoinSheet(workbook: ExcelJS.Workbook, rows: PlanJoinRow[]): void {
  writeHiddenSheet(
    workbook,
    SHEETS.planJoin,
    PLAN_JOIN_HEADERS,
    rows.map((row) => [row.planId, row.workId, row.projectId, row.partIndex, row.splitId])
  );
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
