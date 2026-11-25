/**
 * S3-008 (Step 3 M0): with the Step 3 switch off, every Step 3 request and every older Prop Designer prompt built
 * for the recorded runs is byte-identical to before M0.
 *
 * Inputs: the 2026-11-20 live audit runs and sheet cards (`recorded_2026-11-20.json`) and the two stored runs of
 * the same episode (`rc3_source_checks`). Each built text's SHA-256 is compared with `golden_frontend.json`, which
 * was written from the code before M0: `defaultPrompt` copied verbatim from useRc3Sheets.ts at 2b390aba. A
 * mismatch means a change reached a request with the switch off: fix the change, never the golden.
 *
 * The background prompt still comes from the hook's own line (`buildBgImagePrompt`), unchanged by M0.
 */
import crypto from 'crypto';
import fs from 'fs';
import path from 'path';
import { describe, expect, it, vi } from 'vitest';

// The background prompt lives in a hook module; its React and Firestore imports are not used here.
vi.mock('../../MithrilContext', () => ({ useMithril: () => ({}) }));
vi.mock('@/contexts/ProjectContext', () => ({ useProject: () => ({}) }));
vi.mock('@/contexts/LanguageContext', () => ({ useLanguage: () => ({ language: 'en' }) }));
vi.mock('../../services/firestore', () => ({ recordPromptProvenance: async () => undefined }));
vi.mock('../../services/firestore/idConverter', () => ({ getIdConverter: async () => null }));

import {
  buildCharacterIdentitySheetPrompt,
  getCharacterDesignSheetPrompt,
  getEasyModeCharacterPrompt,
  getObjectDesignSheetPrompt,
  isIdentitySheetPrompt,
} from '../../PropDesigner/types';
import { buildBgImagePrompt } from '../../Studio/hooks/useGuidedPropBgDesign';
import { variantAnchor, type Rc3IdentityList } from '@/lib/rc3/rc3Identity';
import type { IdConverterEntity } from '../../services/firestore/types';
import { rc3CharacterSourceText, rc3PropSheetPrompt } from './sheetPrompt';
import { buildRc3SheetRows, type Rc3SheetRow } from './sheets';

const FIX = path.join(process.cwd(), 'mithril-backend/tests/fixtures');
const recorded = JSON.parse(fs.readFileSync(path.join(FIX, 'rc3_step3_regression/recorded_2026-11-20.json'), 'utf8'));
const stored: Record<string, any> = {
  storedA: JSON.parse(fs.readFileSync(path.join(FIX, 'rc3_source_checks/sabangsin_paid_check.json'), 'utf8')),
  storedB: JSON.parse(fs.readFileSync(path.join(FIX, 'rc3_source_checks/sabangsin_runtime_444b36b9.json'), 'utf8')),
};
const golden: Record<string, { sha256: string; bytes: number }> = JSON.parse(
  fs.readFileSync(path.join(FIX, 'rc3_step3_regression/golden_frontend.json'), 'utf8')
).requests;

/** The sheets step's `defaultPrompt` with the server's switches as given (the Step 3 ones off unless set). */
function stepPrompt(
  row: Rc3SheetRow,
  anchor: boolean,
  ctx: { style: string; genre: string; identityAssets: boolean; leaveOutNonLook?: boolean; sourceDescription?: string | null }
): string {
  if (row.kind === 'background') return buildBgImagePrompt(ctx.style, row.description || row.label);
  return rc3PropSheetPrompt(row, anchor, ctx);
}

/** Glossary entities rebuilt from the rows call 01 was sent (consecutive rows of one name and type). */
function entitiesFromRows(rows: Array<Record<string, any>>): IdConverterEntity[] {
  const out: IdConverterEntity[] = [];
  for (const row of rows) {
    const variant: Record<string, any> = { id: row.id, description: row.description ?? '', tags: [] };
    if ('gender' in row) variant.gender = row.gender;
    const last = out[out.length - 1];
    if (last && last.name === row.name && last.type === row.type) last.variants.push(variant as any);
    else out.push({ name: row.name, type: row.type, variants: [variant as any] });
  }
  return out;
}

function cardRow(card: Record<string, string>): Rc3SheetRow {
  return {
    kind: card.kind as Rc3SheetRow['kind'], id: card.id, label: card.label, description: card.description,
    glossaryDescription: null, prompt: null, promptSourceKo: null, promptBasis: null, referenceImageRefs: [],
    sheetDrawnAt: null, docId: null, imageRef: null, inGlossary: true, currentDraw: null, history: [],
  };
}

const sha = (text: string) => ({
  sha256: crypto.createHash('sha256').update(text, 'utf8').digest('hex'),
  bytes: Buffer.byteLength(text, 'utf8'),
});

/** Everything the goldens cover, rebuilt with this code and the Step 3 switches as given. */
function built(leaveOutNonLook: boolean): Record<string, string> {
  const out: Record<string, string> = {};
  const contexts = [
    { name: 'style', style: recorded.style, genre: recorded.genre },
    { name: 'noStyle', style: '', genre: recorded.genre },
  ];
  const variants = [false, true].flatMap((identityAssets) => [false, true].map((anchor) => ({ identityAssets, anchor })));
  type Source = { rows: Rc3SheetRow[]; glossary: IdConverterEntity[] | null; storyPack: any };
  const runs: Record<string, Source> = {
    'live.cards': { rows: recorded.cards.map(cardRow), glossary: entitiesFromRows(recorded.run2.glossaryRowsAsSent), storyPack: recorded.run2.storyPack },
  };
  for (const name of ['run1', 'run2']) {
    const run = recorded[name];
    for (const all of [false, true]) {
      const rows = buildRc3SheetRows({
        script: run.scriptAsStored ?? run.scriptReply, storyPack: run.storyPack,
        glossary: entitiesFromRows(run.glossaryRowsAsSent), props: [], backgrounds: [], allStoryCharacters: all,
      });
      out[`rows.live.${name}.allStoryCharacters=${all}`] = JSON.stringify(rows);
      if (all) runs[`live.${name}`] = { rows, glossary: entitiesFromRows(run.glossaryRowsAsSent), storyPack: run.storyPack };
    }
  }
  for (const [name, s] of Object.entries(stored)) {
    for (const all of [false, true]) {
      const rows = buildRc3SheetRows({
        script: s.script, storyPack: s.storyPack, glossary: s.glossary, props: [], backgrounds: [], allStoryCharacters: all,
      });
      out[`rows.${name}.allStoryCharacters=${all}`] = JSON.stringify(rows);
      if (all) runs[name] = { rows, glossary: s.glossary, storyPack: s.storyPack };
    }
  }
  for (const [runName, { rows, glossary, storyPack }] of Object.entries(runs)) {
    for (const row of rows) {
      const sourceDescription = leaveOutNonLook ? rc3CharacterSourceText(row.id, glossary, storyPack) : null;
      for (const ctx of contexts) {
        for (const v of variants) {
          if (row.kind !== 'character' && (v.identityAssets || v.anchor)) continue;
          out[`sheetPrompt.${runName}.${row.kind}.${row.id}.${ctx.name}.identityAssets=${v.identityAssets}.anchor=${v.anchor}`] =
            stepPrompt(row, v.anchor, {
              style: ctx.style, genre: ctx.genre, identityAssets: v.identityAssets, leaveOutNonLook, sourceDescription,
            });
        }
      }
      // The older Prop Designer screen calls the shared templates directly (M0 does not touch them).
      const prop = { name: row.label, description: row.description };
      if (row.kind === 'character') {
        out[`propDesigner.${runName}.${row.id}.character`] = getCharacterDesignSheetPrompt(prop, recorded.genre, recorded.style);
        out[`propDesigner.${runName}.${row.id}.character.csvGender`] = getCharacterDesignSheetPrompt(
          { ...prop, csvDescription: 'csv line', gender: 'Female', genderSource: 'source' }, recorded.genre, recorded.style);
        out[`propDesigner.${runName}.${row.id}.easy`] = getEasyModeCharacterPrompt({ ...prop, hairColor: 'Black', eyeColor: 'Brown' }, recorded.genre);
        out[`propDesigner.${runName}.${row.id}.identity`] = buildCharacterIdentitySheetPrompt({ name: row.label, description: row.description, genre: recorded.genre });
        out[`propDesigner.${runName}.${row.id}.isIdentity`] = String(isIdentitySheetPrompt(out[`propDesigner.${runName}.${row.id}.character`]));
      } else {
        out[`propDesigner.${runName}.${row.id}.object`] = getObjectDesignSheetPrompt(prop, recorded.genre, recorded.style);
      }
    }
  }
  const list: Rc3IdentityList = {
    rows: [
      { entityId: 'C_NARIN_PRESENT', name: '나린', sheetImageRef: 'https://example.invalid/narin.png', crops: { key: 'k', status: 'auto', crops: { face: 'https://example.invalid/narin-face.png' } }, usable: true, record: null },
      { entityId: 'C_EUNHO_PRESENT', name: '백은호', sheetImageRef: 'https://example.invalid/eunho.png', crops: null, usable: false, record: null },
    ],
    records: {
      C_NARIN_CHILD: { inheritsFrom: 'C_NARIN_PRESENT', ageNote: '8살', constraints: [] },
      C_EUNHO_CHILD: { inheritsFrom: 'C_EUNHO_PRESENT', ageNote: '', constraints: [] },
    },
    findings: [],
  };
  out['variantAnchor.narinChild'] = JSON.stringify(variantAnchor('C_NARIN_CHILD', list, { C_NARIN_PRESENT: '나린' }));
  out['variantAnchor.eunhoChild'] = JSON.stringify(variantAnchor('C_EUNHO_CHILD', list, {}));
  return out;
}

describe('S3-008: Step 3 requests with the Step 3 switch off', () => {
  const now = built(false);

  it('builds exactly the requests the goldens list', () => {
    expect(Object.keys(now).sort()).toEqual(Object.keys(golden).sort());
    expect(Object.keys(golden).length).toBe(334);
  });

  it('builds every request byte-identical to before M0', () => {
    const changed = Object.keys(golden).filter((name) => {
      const current = sha(now[name]);
      return current.sha256 !== golden[name].sha256 || current.bytes !== golden[name].bytes;
    });
    expect(changed).toEqual([]);
  });

  it('rebuilds the sheet prompts production sent on 2026-11-20, character for character', () => {
    for (const card of recorded.cards) {
      const row = cardRow(card);
      expect(stepPrompt(row, false, { style: recorded.style, genre: recorded.genre, identityAssets: false })).toBe(
        recorded.promptsAsSent[card.id]
      );
    }
  });
});

describe('S3-004 b: the sheet prompt guard, switched on locally only (never sent)', () => {
  const on = built(true);
  const base = { style: recorded.style, genre: recorded.genre, identityAssets: false, leaveOutNonLook: true };
  const card = (id: string) => cardRow(recorded.cards.find((c: { id: string }) => c.id === id));
  // The cards of 2026-11-20 carry the glossary's own text, so the guard reads them.
  const prompt = (row: Rc3SheetRow) => stepPrompt(row, false, { ...base, sourceDescription: row.description });

  it('leaves the personality out of the recorded adult Narin prompt', () => {
    const narin = prompt(card('C_NARIN_PRESENT'));
    expect(narin).not.toContain('성실하고 무사안일주의 성격');
    expect(narin).not.toContain('성격');
    expect(narin).toContain('20대 초반, 평범한 대학생. Modern. Style: 2D 한국 웹툰풍');
  });

  it('leaves whole scene clauses out of the recorded child prompts, and never rewrites inside a clause', () => {
    const boy = prompt(card('C_EUNHO_CHILD'));
    expect(boy).not.toContain('꿈속의 모습');
    expect(boy).not.toContain('얼굴이 보이지 않음');
    expect(boy).toContain('어린 남자아이. Modern.');
    // "꿈속의 어린 나린" names her: the clause stays whole (fix pass 2: no clause is shortened).
    const girl = prompt(card('C_NARIN_CHILD'));
    expect(girl).toContain('8살, 꿈속의 어린 나린, 엉망진창 원피스. Modern.');
  });

  // Fix pass 2: the whole prompt, not only the guard's output. Each case of the guard's expected answers
  // (rc3_step3_guard_expected.json, written from its rules) goes into a real character sheet prompt, guard on and off.
  const guardCases = (
    JSON.parse(fs.readFileSync(path.join(FIX, 'rc3_step3_guard_expected.json'), 'utf8')) as {
      cases: Array<{ input: string; output: string; why: string }>;
    }
    // A card's description is always trimmed (sheets.ts `text`), so only trimmed inputs can reach a prompt.
  ).cases.filter((c) => c.input.trim() !== '' && c.input === c.input.trim());
  const withDescription = (description: string) => ({ ...card('C_NARIN_PRESENT'), description });

  it.each(guardCases.map((c) => [c.input, c] as const))('whole prompt for %j', (_input, c) => {
    const row = withDescription(c.input);
    for (const identityAssets of [false, true]) {
      const off = stepPrompt(row, false, { ...base, identityAssets, leaveOutNonLook: false, sourceDescription: c.input });
      const onPrompt = stepPrompt(row, false, { ...base, identityAssets, sourceDescription: c.input });
      // The guard changes the description and nothing else in the prompt.
      expect(off.split(c.input).length - 1, c.why).toBe(1);
      expect(onPrompt, c.why).toBe(off.replace(c.input, c.output));
      // It introduces no doubled full stop or empty sentence.
      for (const mark of ['. .', '..', ', .', ',,', ',.', ';.', ',\n', ' .', ', ,']) {
        expect(onPrompt.split(mark).length, `${c.why} (${mark})`).toBeLessThanOrEqual(off.split(mark).length);
      }
    }
  });

  it('changes nothing for a description that is all look, nor for items, places and Prop Designer', () => {
    const changed = Object.keys(golden).filter((name) => sha(on[name]).sha256 !== golden[name].sha256);
    // Only character sheet prompts may change, and only for descriptions with a non-look part.
    expect(changed.every((name) => name.startsWith('sheetPrompt.') && name.includes('.character.'))).toBe(true);
    expect(changed.some((name) => name.includes('C_EUNHO_PRESENT') || name.includes('C_BAEK_EUNHO_PRESENT'))).toBe(false);
    expect(changed.length).toBeGreaterThan(0);
  });

  it('never filters a description the PD typed or edited: it is sent as written', () => {
    const typed = { ...card('C_NARIN_PRESENT'), description: '20대 초반, 성실하고 무사안일주의 성격' };
    const edited = stepPrompt(typed, false, { ...base, sourceDescription: card('C_NARIN_PRESENT').description });
    expect(edited).toContain('20대 초반, 성실하고 무사안일주의 성격');
    // A name the glossary does not have: no story text at all, so nothing is filtered.
    expect(stepPrompt(typed, false, { ...base, sourceDescription: '' })).toContain('성실하고 무사안일주의 성격');
    expect(stepPrompt(typed, false, { ...base, sourceDescription: null })).toContain('성실하고 무사안일주의 성격');
  });

  it('finds the story text exactly where the sheet cards found their description', () => {
    for (const name of ['run1', 'run2']) {
      const run = recorded[name];
      const glossary = entitiesFromRows(run.glossaryRowsAsSent);
      const rows = buildRc3SheetRows({
        script: run.scriptAsStored ?? run.scriptReply, storyPack: run.storyPack, glossary, props: [], backgrounds: [],
        allStoryCharacters: true,
      });
      for (const row of rows.filter((r) => r.kind === 'character')) {
        expect(rc3CharacterSourceText(row.id, glossary, run.storyPack)).toBe(row.description);
      }
    }
    for (const s of Object.values(stored)) {
      const rows = buildRc3SheetRows({
        script: s.script, storyPack: s.storyPack, glossary: s.glossary, props: [], backgrounds: [], allStoryCharacters: true,
      });
      for (const row of rows.filter((r) => r.kind === 'character')) {
        expect(rc3CharacterSourceText(row.id, s.glossary, s.storyPack)).toBe(row.description);
      }
    }
  });
});
