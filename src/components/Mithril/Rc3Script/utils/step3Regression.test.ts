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
import { rc3CharacterSourceText, rc3LookSuggestion, rc3PropSheetPrompt } from './sheetPrompt';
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

describe('S3-004b CP4.2 (owner decision O-11): the prompt guard on only suggests; the request changes only on Accept', () => {
  const on = built(true);
  const base = { style: recorded.style, genre: recorded.genre, identityAssets: false };
  const card = (id: string) => cardRow(recorded.cards.find((c: { id: string }) => c.id === id));
  // The cards of 2026-11-20 carry the glossary's own text, so the guard reads them. A suggestion needs a sheet entry.
  const suggestionOf = (row: Rc3SheetRow, faceHidden = false) =>
    rc3LookSuggestion({ ...row, docId: 'doc' }, { guardOn: true, sourceDescription: row.description, faceHidden });

  it('builds every one of the 334 golden requests byte-identical with the guard on', () => {
    const changed = Object.keys(golden).filter((name) => sha(on[name]).sha256 !== golden[name].sha256);
    expect(changed).toEqual([]);
  });

  it('suggests the personality of the recorded adult Narin, and her prompt keeps it until the PD accepts', () => {
    const narin = card('C_NARIN_PRESENT');
    expect(suggestionOf(narin)).toEqual({
      parts: [{ part: '성실하고 무사안일주의 성격', reason: 'personality', kept: null }],
      text: '20대 초반, 평범한 대학생',
      from: narin.description,
    });
    expect(stepPrompt(narin, false, base)).toContain('성실하고 무사안일주의 성격');
    // Accepted: the description is the PD's own edit now, and only it changes in the prompt.
    const accepted = { ...narin, description: suggestionOf(narin)!.text };
    expect(stepPrompt(accepted, false, base)).toContain('20대 초반, 평범한 대학생. Modern. Style: 2D 한국 웹툰풍');
    expect(rc3LookSuggestion({ ...accepted, docId: 'doc' }, { guardOn: true, sourceDescription: narin.description })).toBeNull();
  });

  it('suggests nothing for the recorded child Eunho, his hidden face confirmed or not, and never shortens a clause', () => {
    const boy = card('C_EUNHO_CHILD');
    expect(boy.description).toBe('어린 남자아이, 꿈속의 모습, 얼굴이 보이지 않음');
    expect(suggestionOf(boy)).toBeNull();
    // OD-1 (owner, 2026-11-24): the dream setting after "어린 남자아이" may govern it, so it stays, and H1 keeps the
    // rule after the kept setting. Before OD-1 the confirmed case suggested both (leaving "어린 남자아이").
    expect(suggestionOf(boy, true)).toBeNull();
    // "꿈속의 어린 나린" names her: the clause stays whole, and the setting in it keeps what follows (H1).
    expect(suggestionOf(card('C_NARIN_CHILD'), true)).toBeNull();
  });

  // Fix pass 2, kept for CP4.2: the whole prompt, not only the guard's output. Each case of the guard's expected
  // answers (rc3_step3_guard_expected.json) goes into a real character sheet prompt, guard on, before and after Accept.
  const guardCases = (
    JSON.parse(fs.readFileSync(path.join(FIX, 'rc3_step3_guard_expected.json'), 'utf8')) as {
      cases: Array<{ input: string; output: string; why: string; faceHidden?: boolean }>;
    }
    // A card's description is always trimmed (sheets.ts `text`), so only trimmed inputs can reach a prompt.
  ).cases.filter((c) => c.input.trim() !== '' && c.input === c.input.trim());
  const withDescription = (description: string) => ({ ...card('C_NARIN_PRESENT'), description });

  it.each(guardCases.map((c) => [c.input, c] as const))('whole prompt for %j', (_input, c) => {
    const row = withDescription(c.input);
    const suggestion = suggestionOf(row, Boolean(c.faceHidden));
    expect(suggestion?.text ?? c.input, c.why).toBe(c.output);
    for (const identityAssets of [false, true]) {
      const off = stepPrompt(row, false, { ...base, identityAssets });
      // Before Accept the request is byte-identical, whatever the guard suggests.
      expect(stepPrompt(row, false, { ...base, identityAssets, leaveOutNonLook: true, sourceDescription: c.input }), c.why).toBe(off);
      expect(off.split(c.input).length - 1, c.why).toBe(1);
      // After Accept, the saved description changes and nothing else in the prompt (the template's own full stop
      // after a description that does not end in one aside: "검은 머리." is not followed by a second one).
      const after = stepPrompt({ ...row, description: c.output }, false, { ...base, identityAssets });
      const around = (prompt: string, description: string) => prompt.replace(description, '\u0000').replace('\u0000.', '\u0000');
      expect(after.split(c.output).length - 1, c.why).toBeGreaterThanOrEqual(1);
      expect(around(after, c.output), c.why).toBe(around(off, c.input));
      // It introduces no doubled full stop or empty sentence.
      for (const mark of ['. .', '..', ', .', ',,', ',.', ';.', ',\n', ' .', ', ,']) {
        expect(after.split(mark).length, `${c.why} (${mark})`).toBeLessThanOrEqual(off.split(mark).length);
      }
    }
  });

  it('never suggests for a description the PD typed or edited, an edited prompt, items or places', () => {
    // A text the guard would suggest on were it the story's own (20대 남자 leans on nothing): the check is the source.
    const typed = { ...card('C_NARIN_PRESENT'), description: '20대 남자, 성실하고 무사안일주의 성격' };
    expect(rc3LookSuggestion({ ...typed, docId: 'doc' }, { guardOn: true, sourceDescription: typed.description })).not.toBeNull();
    expect(rc3LookSuggestion({ ...typed, docId: 'doc' }, { guardOn: true, sourceDescription: card('C_NARIN_PRESENT').description })).toBeNull();
    // A name the glossary does not have: no story text at all, so nothing is suggested.
    expect(rc3LookSuggestion({ ...typed, docId: 'doc' }, { guardOn: true, sourceDescription: '' })).toBeNull();
    expect(rc3LookSuggestion({ ...typed, docId: 'doc' }, { guardOn: true, sourceDescription: null })).toBeNull();
    const narin = card('C_NARIN_PRESENT');
    expect(suggestionOf({ ...narin, promptBasis: narin.description, prompt: 'typed prompt' })).toBeNull();
    expect(rc3LookSuggestion({ ...narin, docId: 'doc' }, { guardOn: false, sourceDescription: narin.description })).toBeNull();
    for (const kind of ['item', 'background'] as const) {
      expect(suggestionOf({ ...narin, kind }), kind).toBeNull();
    }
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
