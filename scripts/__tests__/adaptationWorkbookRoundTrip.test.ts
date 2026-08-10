/**
 * End-to-end round trip against the real template: export a case, simulate the writer
 * editing it in Excel, then read it back the way `adaptation:xlsx-import` does.
 *
 * This is the test that would have caught the original bug — the first export wrote headers
 * on row 1 while the template puts them on row 5, so a workbook filled from the real file
 * imported as zero rows and exited 0.
 */

import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import ExcelJS from 'exceljs';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {
  DATA_START_ROW,
  SHEETS,
  mintSceneId,
  readA4Rows,
  readA5Rows,
  readJoinSheet,
  readSheetHeaders,
  A5_COLUMNS,
} from '../lib/adaptationWorkbook';
import { clearSampleRows, openWorkbookSheets, writeCase } from '../lib/adaptationWorkbookWriter';
import { deriveCorrection, originalIndexOf, validateA5Coverage } from '../lib/adaptationXlsxImport';
import type {
  AdaptedClip,
  AdaptedScene,
  StoryAdaptationDocument,
} from '../../src/components/Mithril/services/firestore/types';

const TEMPLATE = path.join('scripts', 'templates', 'A_원문분석_각색_v1_5.xlsx');
const buildPairId = (projectId: string, partIndex: number, sceneUid: string) =>
  `${projectId}_${partIndex}_${sceneUid}`;

function clip(): AdaptedClip {
  return {
    clipIndex: 1,
    action: '한 걸음 나선다',
    dialogue: '(황제) 그대는 처음 보는 얼굴이군.',
    emotionalBeat: '긴장',
    charactersFeatured: ['주인공'],
    characterEmotions: {},
    shotType: 'medium_shot' as AdaptedClip['shotType'],
    cameraMovement: 'static' as AdaptedClip['cameraMovement'],
    transitionOut: 'cut' as AdaptedClip['transitionOut'],
    colorPalette: [],
    lightingMood: '',
    atmosphere: '',
    estimatedDurationSeconds: 6,
  } as AdaptedClip;
}

function scene(overrides: Partial<AdaptedScene> = {}): AdaptedScene {
  return {
    sceneUid: 'uid-1',
    sceneTitle: '연회장',
    narrativeBeat: '황제와 주인공의 시선이 마주친다.',
    hookType: 'escalation',
    charactersFeatured: ['주인공', '황제'],
    clips: [clip()],
    actionScript: ['그녀가 한 걸음 나선다.'],
    ...overrides,
  };
}

function doc(scenes: AdaptedScene[]): StoryAdaptationDocument {
  return {
    projectId: 'proj_a',
    partIndex: 0,
    adaptedScenes: scenes,
    originalScenes: scenes,
    genre: 'romance',
    adaptationNotes: '',
    estimatedTotalDuration: '90',
    characterSummary: [],
    targetDurationSeconds: 90,
    episodeGoal: '정체를 숨긴 주인공이 살아남는가',
    createdAt: null as never,
    updatedAt: null as never,
  };
}

const SCENES = [
  scene({ sceneUid: 'uid-1', sceneTitle: '복도', hookType: 'opening_hook' }),
  scene({ sceneUid: 'uid-2', sceneTitle: '연회장' }),
  scene({ sceneUid: 'uid-3', sceneTitle: '대면', hookType: 'cliffhanger' }),
];

describe('workbook round trip', () => {
  let dir: string;
  let file: string;

  beforeAll(async () => {
    dir = fs.mkdtempSync(path.join(os.tmpdir(), 'adaptation-xlsx-'));
    file = path.join(dir, 'A.xlsx');
    fs.copyFileSync(TEMPLATE, file);

    const workbook = new ExcelJS.Workbook();
    await workbook.xlsx.readFile(file);
    const sheets = openWorkbookSheets(workbook);
    clearSampleRows(sheets);
    const { joinRows } = writeCase(sheets, {
      projectId: 'proj_a',
      partIndex: 0,
      caseId: 'CASE-0001',
      doc: doc(SCENES),
      buildPairId,
    });
    const { writeJoinSheet } = await import('../lib/adaptationWorkbook');
    writeJoinSheet(workbook, joinRows);
    await workbook.xlsx.writeFile(file);
  });

  afterAll(() => {
    fs.rmSync(dir, { recursive: true, force: true });
  });

  const reload = async () => {
    const workbook = new ExcelJS.Workbook();
    await workbook.xlsx.readFile(file);
    return workbook;
  };

  it('writes scene rows starting at the row the file\'s formulas read', async () => {
    const workbook = await reload();
    const rows = readA4Rows(workbook);

    expect(rows).toHaveLength(3);
    expect(rows[0].rowNumber).toBe(DATA_START_ROW);
    expect(rows.map((row) => row.sceneId)).toEqual(['SC-0001-01', 'SC-0001-02', 'SC-0001-03']);
    expect(rows.every((row) => row.firstPass === '통과')).toBe(true);
  });

  it('seeds one A5 row per scene with the AI draft and blank worker columns', async () => {
    const workbook = await reload();
    const rows = readA5Rows(workbook);

    expect(rows).toHaveLength(3);
    expect(rows[1].sceneId).toBe('SC-0001-02');
    expect(rows[1].aiDraft).toContain('연회장');
    expect(rows[1].expertRevision).toBe('');
    expect(rows[1].reasonCode).toBe('');
    expect(rows[1].adopted).toBe('');
  });

  it('keeps the Firestore join out of the visible sheets', async () => {
    const workbook = await reload();
    expect(readJoinSheet(workbook)).toEqual([
      { caseId: 'CASE-0001', projectId: 'proj_a', partIndex: 0, sceneId: 'SC-0001-01', sceneUid: 'uid-1' },
      { caseId: 'CASE-0001', projectId: 'proj_a', partIndex: 0, sceneId: 'SC-0001-02', sceneUid: 'uid-2' },
      { caseId: 'CASE-0001', projectId: 'proj_a', partIndex: 0, sceneId: 'SC-0001-03', sceneUid: 'uid-3' },
    ]);
    expect(workbook.getWorksheet(SHEETS.join)!.state).toBe('hidden');
  });

  it('leaves the other six sheets untouched, so A6 keeps working', async () => {
    const workbook = await reload();
    expect(workbook.worksheets.map((sheet) => sheet.name)).toContain('A6_진행현황');
    const firstPass = workbook.getWorksheet('A6_진행현황')!.getCell('B5').value as { formula: string };
    expect(firstPass.formula).toContain('COUNTIF');
  });

  it('locks ai_draft and leaves expert_revision writable', async () => {
    const workbook = await reload();
    const a5 = workbook.getWorksheet(SHEETS.pairs)!;
    const { columns } = readSheetHeaders(a5, A5_COLUMNS);

    // `locked` is the xlsx default, so a locked cell writes no <protection> element at all
    // and reads back as undefined. Only an unlocked cell is recorded explicitly — asserting
    // `=== true` here would be asserting an encoding detail, not the guarantee.
    expect(a5.getCell(DATA_START_ROW, columns.get('ai_draft')!).protection?.locked).not.toBe(false);
    expect(a5.getCell(DATA_START_ROW, columns.get('expert_revision')!).protection?.locked).toBe(false);
    expect((a5 as unknown as { sheetProtection?: unknown }).sheetProtection).toBeDefined();
  });

  // The writer's turn: correct scene 2, then read it back the way the importer does.
  it('reads a correction back and derives op=patch against the frozen original', async () => {
    const workbook = await reload();
    const a5 = workbook.getWorksheet(SHEETS.pairs)!;
    const { columns } = readSheetHeaders(a5, A5_COLUMNS);
    const targetRow = readA5Rows(workbook).find((row) => row.sceneId === 'SC-0001-02')!.rowNumber;

    a5.getCell(targetRow, columns.get('expert_revision')!).value = '복도 씬 삭제하고 바로 대면으로';
    a5.getCell(targetRow, columns.get('reason_code')!).value = 'CUT-01';
    a5.getCell(targetRow, columns.get('why_one_line')!).value = '90초에 분위기 씬은 사치';
    a5.getCell(targetRow, columns.get('adopted')!).value = '채택';
    a5.getCell(targetRow, columns.get('logged_by')!).value = 'EXP-01';
    await workbook.xlsx.writeFile(file);

    const reloaded = await reload();
    const rows = readA5Rows(reloaded);
    const join = readJoinSheet(reloaded);
    const sceneUidBySceneId = new Map(join.map((row) => [row.sceneId, row.sceneUid]));

    const expectedSceneIds = SCENES.map((_, index) => mintSceneId('CASE-0001', index + 1));
    expect(validateA5Coverage(rows, expectedSceneIds)).toEqual([]);

    const errors: Parameters<typeof deriveCorrection>[4] = [];
    const derived = rows.map((row, position) => {
      const sceneUid = sceneUidBySceneId.get(row.sceneId)!;
      const fromIndex = originalIndexOf(SCENES, sceneUid);
      return deriveCorrection(row, SCENES[fromIndex], fromIndex, position, errors);
    });

    expect(errors).toEqual([]);
    expect(derived.filter(Boolean)).toHaveLength(1);
    expect(derived[1]).toMatchObject({
      sceneUid: 'uid-2',
      op: 'patch',
      reasonCode: 'CUT-01',
      adopted: true,
      fromIndex: null,
    });
    // original is the frozen scene, never the sheet's ai_draft column.
    expect(derived[1]!.edited?.sceneTitle).toBe('연회장');
  });

  it('re-exporting the case refreshes generated columns without touching the correction', async () => {
    const workbook = await reload();
    const sheets = openWorkbookSheets(workbook);
    writeCase(sheets, {
      projectId: 'proj_a',
      partIndex: 0,
      caseId: 'CASE-0001',
      doc: doc(SCENES),
      buildPairId,
    });
    await workbook.xlsx.writeFile(file);

    const reloaded = await reload();
    const rows = readA5Rows(reloaded);

    expect(rows).toHaveLength(3);
    expect(rows[1].expertRevision).toBe('복도 씬 삭제하고 바로 대면으로');
    expect(rows[1].reasonCode).toBe('CUT-01');
    expect(rows[1].adopted).toBe('채택');
    // ai_draft is regenerated, and still matches the frozen original.
    expect(rows[1].aiDraft).toContain('연회장');
  });
});
