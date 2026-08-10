import { describe, expect, it } from 'vitest';
import ExcelJS from 'exceljs';
import path from 'node:path';
import fs from 'node:fs';
import {
  A4_COLUMNS,
  A5_COLUMNS,
  DATA_START_ROW,
  HEADER_ROW,
  HINT_ROW,
  SHEETS,
  caseSequence,
  findHeaderRow,
  generatedColumns,
  mintCaseId,
  mintSceneId,
  readJoinSheet,
  readSheetHeaders,
  sceneRoleFor,
  writeJoinSheet,
} from '../lib/adaptationWorkbook';

const TEMPLATE = path.join('scripts', 'templates', 'A_원문분석_각색_v1_5.xlsx');

describe('id minting', () => {
  it('mints the sheet-native CASE-/SC- forms and round-trips the case sequence', () => {
    expect(mintCaseId(1)).toBe('CASE-0001');
    expect(mintCaseId(23)).toBe('CASE-0023');
    expect(mintSceneId('CASE-0001', 2)).toBe('SC-0001-02');
    expect(caseSequence('CASE-0023')).toBe(23);
    expect(caseSequence('not-a-case')).toBeNull();
  });
});

describe('sceneRoleFor', () => {
  it('maps hookType onto the sheet dropdown, and blanks an unknown value', () => {
    expect(sceneRoleFor('opening_hook')).toBe('훅');
    expect(sceneRoleFor('cliffhanger')).toBe('클리프행어');
    expect(sceneRoleFor('something_else')).toBe('');
    expect(sceneRoleFor(undefined)).toBe('');
  });
});

describe('findHeaderRow', () => {
  const rows: Record<number, string[]> = {
    1: ['A4 · 씬 단위 스크립트'],
    2: ['원작 원문 → 씬 …'],
    5: ['scene_id', 'case_id', 'scene_no'],
  };
  const readRow = (n: number) => rows[n] ?? [];

  it('finds the header row wherever it sits', () => {
    expect(findHeaderRow(readRow, ['scene_id', 'case_id'])).toBe(5);
  });

  it('returns -1 when a required column is absent, rather than guessing a row', () => {
    expect(findHeaderRow(readRow, ['scene_id', 'nope'])).toBe(-1);
  });
});

// The template is the contract. If any of this drifts, both scripts are wrong — which is
// the failure the CSV export hid: headers on row 5, not row 1.
describe('the shipped template', () => {
  const workbook = new ExcelJS.Workbook();
  const load = async () => {
    if (workbook.worksheets.length === 0) await workbook.xlsx.readFile(TEMPLATE);
    return workbook;
  };

  it('is present in the repo', () => {
    expect(fs.existsSync(TEMPLATE)).toBe(true);
  });

  it('carries all nine sheets', async () => {
    const wb = await load();
    expect(wb.worksheets.map((sheet) => sheet.name)).toEqual([
      'A0_사용안내',
      'A1_원문분석',
      'A2_회차분할',
      'A3_회차',
      'A4_씬_스크립트',
      'A4b_원작별_작성규칙',
      'A5_수정페어',
      'A5b_사유코드',
      'A6_진행현황',
    ]);
  });

  it('puts A4/A5 headers on the row our constants assume', async () => {
    const wb = await load();
    expect(readSheetHeaders(wb.getWorksheet(SHEETS.scenes)!, A4_COLUMNS).headerRow).toBe(HEADER_ROW);
    expect(readSheetHeaders(wb.getWorksheet(SHEETS.pairs)!, A5_COLUMNS).headerRow).toBe(HEADER_ROW);
  });

  // A6's own metric reads M8:M600 and A3's scene_total_sec sums B8:B600 — writing data at
  // row 7 would put it outside every formula in the file.
  it('excludes the example row from its aggregate formulas, confirming data starts at row 8', async () => {
    const wb = await load();
    const firstPass = wb.getWorksheet('A6_진행현황')!.getCell('B5').value as { formula: string };
    expect(firstPass.formula).toContain(`M${DATA_START_ROW}:M600`);

    const total = wb.getWorksheet(SHEETS.episode)!.getCell('X7').value as { formula: string };
    expect(total.formula).toContain(`$B$${DATA_START_ROW}:$B$600`);
  });

  it('marks scene_id and ai_draft as generated, and the worker columns as not', async () => {
    const wb = await load();
    const a4 = wb.getWorksheet(SHEETS.scenes)!;
    const a5 = wb.getWorksheet(SHEETS.pairs)!;
    const a4Generated = generatedColumns(a4, HINT_ROW);
    const a5Generated = generatedColumns(a5, HINT_ROW);

    const col = (columns: readonly string[], name: string) => columns.indexOf(name) + 1;

    expect(a4Generated.has(col(A4_COLUMNS, 'scene_id'))).toBe(true);
    expect(a4Generated.has(col(A4_COLUMNS, 'first_pass'))).toBe(false);
    expect(a4Generated.has(col(A4_COLUMNS, 'note'))).toBe(false);
    // [AI→작업자] is drafted by the model and corrected by the writer — not locked.
    expect(a4Generated.has(col(A4_COLUMNS, 'scene_summary'))).toBe(false);

    expect(a5Generated.has(col(A5_COLUMNS, 'ai_draft'))).toBe(true);
    expect(a5Generated.has(col(A5_COLUMNS, 'pair_id'))).toBe(true);
    expect(a5Generated.has(col(A5_COLUMNS, 'expert_revision'))).toBe(false);
  });

  it('still lists exactly the 8 reason codes we generate against', async () => {
    const wb = await load();
    const a5 = wb.getWorksheet(SHEETS.pairs)!;
    const validations = (a5 as unknown as {
      dataValidations: { model: Record<string, { formulae?: string[] }> };
    }).dataValidations.model;

    expect(validations.F8?.formulae?.[0]).toBe(
      '"CUT-01,HOOK-01,ORDER-01,EMO-01,CHAR-01,SRC-01,END-01,LEN-01"'
    );
    expect(validations.H8?.formulae?.[0]).toBe('"채택,미채택,보류"');
  });
});

describe('join sheet', () => {
  it('round-trips the Firestore mapping and hides itself from the writer', async () => {
    const wb = new ExcelJS.Workbook();
    const rows = [
      { caseId: 'CASE-0001', projectId: 'proj_a', partIndex: 0, sceneId: 'SC-0001-01', sceneUid: 'uid-a' },
      { caseId: 'CASE-0002', projectId: 'proj_b', partIndex: 2, sceneId: 'SC-0002-01', sceneUid: 'uid-b' },
    ];

    writeJoinSheet(wb, rows);
    expect(wb.getWorksheet(SHEETS.join)!.state).toBe('hidden');
    expect(readJoinSheet(wb)).toEqual(rows);
  });

  it('replaces rather than appends, so a re-export cannot leave two mappings for one scene', async () => {
    const wb = new ExcelJS.Workbook();
    writeJoinSheet(wb, [
      { caseId: 'CASE-0001', projectId: 'proj_a', partIndex: 0, sceneId: 'SC-0001-01', sceneUid: 'old' },
    ]);
    writeJoinSheet(wb, [
      { caseId: 'CASE-0001', projectId: 'proj_a', partIndex: 0, sceneId: 'SC-0001-01', sceneUid: 'new' },
    ]);

    expect(readJoinSheet(wb)).toEqual([
      { caseId: 'CASE-0001', projectId: 'proj_a', partIndex: 0, sceneId: 'SC-0001-01', sceneUid: 'new' },
    ]);
  });

  it('returns nothing for a workbook that was never exported by us', () => {
    expect(readJoinSheet(new ExcelJS.Workbook())).toEqual([]);
  });
});
