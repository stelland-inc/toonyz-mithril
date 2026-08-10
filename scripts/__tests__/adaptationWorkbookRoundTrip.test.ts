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
  A1_COLUMNS,
  A2_COLUMNS,
  A5_COLUMNS,
  DATA_START_ROW,
  SHEETS,
  cellText,
  mintSceneId,
  readA4Rows,
  readA5Rows,
  readJoinSheet,
  readSheetHeaders,
} from '../lib/adaptationWorkbook';
import { clearSampleRows, openWorkbookSheets, writeCase, writePlan } from '../lib/adaptationWorkbookWriter';
import { deriveCorrection, originalIndexOf, validateA5Coverage } from '../lib/adaptationXlsxImport';
import type {
  AdaptedClip,
  AdaptedScene,
  ProjectMetadata,
  StoryAdaptationDocument,
  StorySplitsDocument,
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

const SPLITS: StorySplitsDocument = {
  guidelines: '',
  generatedAt: null as never,
  parts: [
    {
      text: '…',
      episodeNumber: 1,
      cliffhangerSentence: '황제가 이미 정체를 알고 있다는 암시',
      // StorySplitter's pass-2 shape: exactly three, BEGINNING / MIDDLE / ENDING.
      cliffhangers: [
        { sentence: '…', reason: '도입부에서 독자를 끌어들이는 문장' },
        { sentence: '…', reason: '중반부 긴장을 유지하는 문장' },
        { sentence: '…', reason: '황제가 정체를 언급하기 직전에서 끊어야 다음 화를 보게 된다' },
      ],
    },
    {
      text: '…',
      episodeNumber: 2,
      cliffhangerSentence: '자객이 황후의 사람이라는 사실',
      cliffhangers: [{ sentence: '…', reason: '자객의 정체가 드러나기 전에 끊는다' }],
    },
  ],
};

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
    writePlan(sheets, {
      projectId: 'proj_a',
      planId: 'PLAN-001',
      workId: 'WORK-001',
      project: {
        id: 'proj_a',
        name: '황궁의 이방인',
        projectType: 'text-to-video',
      } as ProjectMetadata,
      splits: SPLITS,
      adaptations: { 0: doc(SCENES) },
      caseIdByPart: new Map([[0, 'CASE-0001']]),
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

  it('writes the A1 plan row from the project and the split', async () => {
    const workbook = await reload();
    const a1 = workbook.getWorksheet(SHEETS.plan)!;
    const { columns } = readSheetHeaders(a1, A1_COLUMNS);
    const read = (name: string) => cellText(a1, DATA_START_ROW, columns.get(name));

    expect(read('plan_id')).toBe('PLAN-001');
    expect(read('work_id')).toBe('WORK-001');
    expect(read('work_title')).toBe('황궁의 이방인');
    expect(read('source_type')).toBe('웹소설');
    expect(read('output_type')).toBe('숏폼 애니메이션');
    expect(read('target_episode_count')).toBe('2');
    expect(read('target_runtime_sec')).toBe('90');
    // 'romance' has no unambiguous target in their dropdown, so it stays the writer's.
    expect(read('source_genre')).toBe('');
    // Planning decisions nothing in the pipeline records — never guessed.
    expect(read('keep_axis')).toBe('');
    expect(read('drop_axis')).toBe('');
    expect(read('series_question')).toBe('');
  });

  it('writes one A2 row per episode, carrying the cut reason and the case link', async () => {
    const workbook = await reload();
    const a2 = workbook.getWorksheet(SHEETS.split)!;
    const { columns } = readSheetHeaders(a2, A2_COLUMNS);
    const read = (row: number, name: string) => cellText(a2, row, columns.get(name));

    expect(read(DATA_START_ROW, 'split_id')).toBe('SPL-001-01');
    expect(read(DATA_START_ROW, 'plan_id')).toBe('PLAN-001');
    expect(read(DATA_START_ROW, 'episode_no')).toBe('1');
    // Only 절단면 (the last of the three) explains the cut. The BEGINNING/MIDDLE hook
    // rationales belong to the middle of the episode and must not land here.
    expect(read(DATA_START_ROW, 'cut_point_reason')).toBe(
      '황제가 정체를 언급하기 직전에서 끊어야 다음 화를 보게 된다'
    );
    expect(read(DATA_START_ROW, 'cut_point_reason')).not.toContain('도입부');
    // A single-cliffhanger part (the #679 episode path) still yields that one.
    expect(read(DATA_START_ROW + 1, 'cut_point_reason')).toBe('자객의 정체가 드러나기 전에 끊는다');
    expect(read(DATA_START_ROW, 'carry_over')).toBe('황제가 이미 정체를 알고 있다는 암시');
    // Part 0 reached A3, so it carries the link and moves to 각색진행.
    expect(read(DATA_START_ROW, 'case_id')).toBe('CASE-0001');
    expect(read(DATA_START_ROW, 'split_status')).toBe('각색진행');

    // Part 1 was split but never adapted — a planned episode, no case yet.
    expect(read(DATA_START_ROW + 1, 'split_id')).toBe('SPL-001-02');
    expect(read(DATA_START_ROW + 1, 'case_id')).toBe('');
    expect(read(DATA_START_ROW + 1, 'split_status')).toBe('분할확정');
    // Not stored anywhere in the pipeline.
    expect(read(DATA_START_ROW + 1, 'source_from')).toBe('');
  });

  it('never overwrites what the writer put in an A1/A2 column', async () => {
    const workbook = await reload();
    const a2 = workbook.getWorksheet(SHEETS.split)!;
    const { columns } = readSheetHeaders(a2, A2_COLUMNS);
    a2.getCell(DATA_START_ROW, columns.get('split_status')!).value = '각색완료';
    a2.getCell(DATA_START_ROW, columns.get('source_from')!).value = '12';
    await workbook.xlsx.writeFile(file);

    const reopened = await reload();
    writePlan(openWorkbookSheets(reopened), {
      projectId: 'proj_a',
      planId: 'PLAN-001',
      workId: 'WORK-001',
      project: { id: 'proj_a', name: '황궁의 이방인', projectType: 'text-to-video' } as ProjectMetadata,
      splits: SPLITS,
      adaptations: { 0: doc(SCENES) },
      caseIdByPart: new Map([[0, 'CASE-0001']]),
    });
    await reopened.xlsx.writeFile(file);

    const after = await reload();
    const sheet = after.getWorksheet(SHEETS.split)!;
    const cols = readSheetHeaders(sheet, A2_COLUMNS).columns;
    expect(cellText(sheet, DATA_START_ROW, cols.get('split_status'))).toBe('각색완료');
    expect(cellText(sheet, DATA_START_ROW, cols.get('source_from'))).toBe('12');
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
