import { describe, expect, it } from 'vitest';
import {
  deriveCorrection,
  expectedFirstPass,
  originalIndexOf,
  validateA5Coverage,
  type A5Row,
  type RowError,
} from '../lib/adaptationXlsxImport';
import type { AdaptedScene } from '../../src/components/Mithril/services/firestore/types';

function scene(overrides: Partial<AdaptedScene> = {}): AdaptedScene {
  return {
    sceneUid: 'uid-1',
    sceneTitle: 'The Confrontation',
    narrativeBeat: 'She finally says what she meant.',
    hookType: 'reveal',
    clips: [],
    charactersFeatured: ['Mira'],
    actionScript: ['She steps forward.', 'The room goes quiet.'],
    ...overrides,
  };
}

function row(overrides: Partial<A5Row> = {}): A5Row {
  return {
    rowNumber: 2,
    sceneId: 'uid-1',
    aiDraft: 'The Confrontation\nShe finally says what she meant.\nShe steps forward.\nThe room goes quiet.',
    expertRevision: '',
    reasonCode: '',
    whyOneLine: '',
    adopted: '',
    ...overrides,
  };
}

describe('originalIndexOf', () => {
  it('matches by sceneUid', () => {
    const scenes = [scene({ sceneUid: 'a' }), scene({ sceneUid: 'b' })];
    expect(originalIndexOf(scenes, 'b')).toBe(1);
  });

  it('falls back to the pos_N convention for legacy scenes without a sceneUid', () => {
    const scenes = [scene({ sceneUid: undefined }), scene({ sceneUid: undefined })];
    expect(originalIndexOf(scenes, 'pos_1')).toBe(1);
  });

  it('returns -1 for an unknown scene id', () => {
    expect(originalIndexOf([scene()], 'nope')).toBe(-1);
  });
});

describe('deriveCorrection', () => {
  it('returns null for an untouched row (no text change, no move)', () => {
    const errors: RowError[] = [];
    const result = deriveCorrection(row(), scene(), 0, 0, errors);
    expect(result).toBeNull();
    expect(errors).toEqual([]);
  });

  it('derives op=patch on a real text edit', () => {
    const errors: RowError[] = [];
    const result = deriveCorrection(
      row({ expertRevision: 'She steps forward and grabs the letter.', reasonCode: 'EMO-01', whyOneLine: 'beat needed a prop' }),
      scene(),
      0,
      0,
      errors
    );

    expect(errors).toEqual([]);
    expect(result?.op).toBe('patch');
    expect(result?.edited?.actionScript).toEqual(['She steps forward and grabs the letter.']);
    expect(result?.reasonCode).toBe('EMO-01');
    expect(result?.fromIndex).toBeNull();
    expect(result?.toIndex).toBeNull();
  });

  it('ignores a revision that merely echoes ai_draft verbatim', () => {
    const errors: RowError[] = [];
    const result = deriveCorrection(
      row({ expertRevision: row().aiDraft }),
      scene(),
      0,
      0,
      errors
    );
    expect(result).toBeNull();
  });

  it('derives op=reorder when only the row position moved', () => {
    const errors: RowError[] = [];
    const original = scene();
    const result = deriveCorrection(row(), original, 3, 0, errors);

    expect(result?.op).toBe('reorder');
    expect(result?.fromIndex).toBe(3);
    expect(result?.toIndex).toBe(0);
    // A pure reorder leaves original and edited identical (types.ts field comment).
    expect(result?.edited).toBe(original);
  });

  it('derives op=patch and still records the move when both text and position changed', () => {
    const errors: RowError[] = [];
    const result = deriveCorrection(
      row({ expertRevision: 'Rewritten beat.' }),
      scene(),
      3,
      0,
      errors
    );

    expect(result?.op).toBe('patch');
    expect(result?.fromIndex).toBe(3);
    expect(result?.toIndex).toBe(0);
  });

  it('derives op=delete when expert_revision is blank and reason_code is CUT-01', () => {
    const errors: RowError[] = [];
    const result = deriveCorrection(
      row({ expertRevision: '', reasonCode: 'CUT-01', whyOneLine: 'adds nothing' }),
      scene(),
      2,
      2,
      errors
    );

    expect(result?.op).toBe('delete');
    expect(result?.edited).toBeNull();
    expect(result?.fromIndex).toBeNull();
    expect(result?.toIndex).toBeNull();
  });

  it('rejects an unknown reason_code loudly, naming the row', () => {
    const errors: RowError[] = [];
    const result = deriveCorrection(
      row({ rowNumber: 7, expertRevision: 'x', reasonCode: 'NOT-A-CODE' }),
      scene(),
      0,
      0,
      errors
    );

    expect(result).toBeNull();
    expect(errors).toEqual([
      expect.objectContaining({ row: 7, message: expect.stringContaining('NOT-A-CODE') }),
    ]);
  });

  it('rejects an unknown adopted value loudly', () => {
    const errors: RowError[] = [];
    const result = deriveCorrection(
      row({ rowNumber: 9, expertRevision: 'x', adopted: 'maybe' }),
      scene(),
      0,
      0,
      errors
    );

    expect(result).toBeNull();
    expect(errors).toEqual([expect.objectContaining({ row: 9 })]);
  });

  it('parses 채택/미채택 and legacy Y/N adopted into booleans, blank into undefined', () => {
    const errors: RowError[] = [];
    const adoptedOf = (value: string) =>
      deriveCorrection(row({ expertRevision: 'x', adopted: value }), scene(), 0, 0, errors)?.adopted;

    expect(adoptedOf('채택')).toBe(true);
    expect(adoptedOf('미채택')).toBe(false);
    expect(adoptedOf('Y')).toBe(true);
    expect(adoptedOf('n')).toBe(false);
    expect(adoptedOf('')).toBeUndefined();
    expect(errors).toEqual([]);
  });

  it('fails loudly on a scene with no sceneUid (predates #734)', () => {
    const errors: RowError[] = [];
    const result = deriveCorrection(
      row({ expertRevision: 'x' }),
      scene({ sceneUid: undefined }),
      0,
      0,
      errors
    );

    expect(result).toBeNull();
    expect(errors).toEqual([expect.objectContaining({ message: expect.stringContaining('#734') })]);
  });

  // Acceptance criterion: "original sourced from originalScenes, verified by a test where
  // ai_draft in the sheet has been tampered with."
  it('ignores a tampered ai_draft cell — original always comes from the caller-supplied scene, never the sheet', () => {
    const errors: RowError[] = [];
    const realOriginal = scene({ narrativeBeat: 'The real AI draft.' });
    const tamperedAiDraft = row({
      aiDraft: 'Something the AI never wrote.',
      expertRevision: 'A genuine director correction.',
    });

    const result = deriveCorrection(tamperedAiDraft, realOriginal, 0, 0, errors);

    expect(errors).toEqual([]);
    expect(result?.op).toBe('patch');
    // The edited scene is cloned from the real original, not reconstructed from ai_draft.
    expect(result?.edited?.narrativeBeat).toBe('The real AI draft.');
    expect(result?.edited?.sceneTitle).toBe(realOriginal.sceneTitle);
  });

  it('a tampered ai_draft that matches the tampered text exactly still detects no edit, since aiDraft itself is untrusted only for identity — the comparison is intentionally sheet-internal', () => {
    // If someone tampers with ai_draft AND leaves expert_revision equal to that tampered
    // text, there is no way to tell "no edit" from "edited to match the tamper" from the
    // sheet alone — the guarantee this test protects is narrower: `original` (the scene
    // content the pair is built from) never comes from ai_draft, which the test above
    // covers. This test documents the boundary rather than asserting a stronger property.
    const errors: RowError[] = [];
    const result = deriveCorrection(
      row({ aiDraft: 'tampered', expertRevision: 'tampered' }),
      scene(),
      0,
      0,
      errors
    );
    expect(result).toBeNull();
  });
});

describe('expectedFirstPass', () => {
  it('expects 수정 for a patch', () => {
    const derived = deriveCorrection(row({ expertRevision: 'edit' }), scene(), 0, 0, [])!;
    expect(expectedFirstPass(derived)).toBe('수정');
  });

  // A moved scene was touched. #762 counts it against the first-pass rate, so the
  // cross-check has to agree — 통과 here would let the two metrics disagree by design.
  it('expects 수정 for a pure reorder', () => {
    const derived = deriveCorrection(row(), scene(), 3, 0, [])!;
    expect(derived.op).toBe('reorder');
    expect(expectedFirstPass(derived)).toBe('수정');
  });

  it('expects 수정 for a delete', () => {
    const derived = deriveCorrection(row({ reasonCode: 'CUT-01' }), scene(), 0, 0, [])!;
    expect(expectedFirstPass(derived)).toBe('수정');
  });

  it('expects 통과 only when no correction was derived', () => {
    expect(expectedFirstPass(deriveCorrection(row(), scene(), 0, 0, []))).toBe('통과');
  });
});

describe('validateA5Coverage', () => {
  const scenes = [scene({ sceneUid: 'a' }), scene({ sceneUid: 'b' }), scene({ sceneUid: 'c' })];
  const rowFor = (sceneId: string, rowNumber: number) => row({ sceneId, rowNumber });

  it('passes when every scene appears exactly once, in any order', () => {
    expect(
      validateA5Coverage([rowFor('c', 2), rowFor('a', 3), rowFor('b', 4)], scenes)
    ).toEqual([]);
  });

  it('rejects a deleted row, naming the scene and the CUT-01 alternative', () => {
    const errors = validateA5Coverage([rowFor('a', 2), rowFor('c', 3)], scenes);

    expect(errors).toEqual([
      expect.objectContaining({ message: expect.stringContaining('"b"') }),
    ]);
    expect(errors[0].message).toContain('CUT-01');
  });

  it('rejects a duplicated scene_id, naming the offending row and the first one', () => {
    const errors = validateA5Coverage(
      [rowFor('a', 2), rowFor('b', 3), rowFor('c', 4), rowFor('b', 5)],
      scenes
    );

    expect(errors).toEqual([
      expect.objectContaining({ row: 5, message: expect.stringContaining('row 3') }),
    ]);
  });

  it('accepts the pos_N fallback ids the export mints for pre-#734 scenes', () => {
    const legacy = [scene({ sceneUid: undefined }), scene({ sceneUid: undefined })];
    expect(validateA5Coverage([rowFor('pos_0', 2), rowFor('pos_1', 3)], legacy)).toEqual([]);
  });
});
