/**
 * Step 3 M0, CP2.4 (S3-004 a → S3-005): the source side of "nothing orders the versions of one person".
 *
 * Rc3Steps.test.tsx already scans the page's `sameEntityOf` block, IdentityPanel.tsx and sameEntity.ts. It did not
 * scan the sheets hook, whose `sameEntity` memo is where the CP0 sort simulation placed the three sorts that every
 * test passed. This file closes that gap: the memo may only pass the glossary grouping through, the hook returns it
 * as is, nothing else in the hook touches it, and the hook never runs the look classifier. The behaviour side is in
 * useRc3Sheets.sameEntityOrder.test.ts.
 */
import fs from 'fs';
import path from 'path';
import { describe, expect, it } from 'vitest';

const read = (file: string) => fs.readFileSync(path.join(process.cwd(), file), 'utf8');
const HOOK = 'src/components/Mithril/Rc3Script/hooks/useRc3Sheets.ts';

/** The text of the call that starts at `start` (an opening parenthesis), up to its matching closing one. */
function balancedCall(source: string, start: number): string {
  let depth = 0;
  for (let i = start; i < source.length; i += 1) {
    if (source[i] === '(') depth += 1;
    else if (source[i] === ')') {
      depth -= 1;
      if (depth === 0) return source.slice(start, i + 1);
    }
  }
  throw new Error('unbalanced call');
}

/** The `sameEntity` memo: `useMemo(...)` as written in the hook. */
function sameEntityMemo(source: string): string {
  const head = 'const sameEntity = useMemo';
  const at = source.indexOf(head);
  expect(at, 'the hook declares `const sameEntity = useMemo(...)`').toBeGreaterThanOrEqual(0);
  expect(source.indexOf(head, at + 1), 'declared once').toBe(-1);
  return `useMemo${balancedCall(source, at + head.length)}`;
}

/** Every name written directly before a "(" (a call), in order. */
const calls = (text: string): string[] => [...text.matchAll(/([A-Za-z_$][\w$]*)\s*\(/g)].map((match) => match[1]);

describe('CP2.4: the hook’s sameEntity memo only passes the glossary grouping through', () => {
  const source = read(HOOK);
  const memo = sameEntityMemo(source);

  it('finds the memo (the scan reads real code, not an empty slice)', () => {
    expect(memo).toMatch(/^useMemo\(/);
    expect(memo).toContain('sameEntitySuggestions(');
    expect(memo.length).toBeGreaterThan(40);
  });

  it('calls nothing but sameEntitySuggestions (no sort, map, filter, helper or classifier)', () => {
    expect(calls(memo)).toEqual(['useMemo', 'sameEntitySuggestions']);
  });

  it('names nothing a ranking would key on', () => {
    const forbidden = [
      'sort', 'toSorted', 'reverse', 'localeCompare', 'lookOf', 'sheetLook', 'sceneStateTerms', 'categories', 'stated',
      'imageRef', 'description', 'face', 'build', 'identity', 'outfit', 'drawn', 'score', 'rank',
    ];
    for (const word of forbidden) expect(memo, word).not.toMatch(new RegExp(`\\b${word}\\b`));
  });

  it('is returned as is, and nothing else in the hook reads or rewrites it', () => {
    expect(source.split('...(step3 ? { sameEntity } : {})')).toHaveLength(2);
    // Outside the imports, exactly three mentions: the field on UseRc3Sheets, the memo, the return. A fourth (a
    // helper that reorders it, or a second return form) fails here; change this count only for a reason that is not a
    // ranking.
    const code = source.replace(/^import[^;]*;$/gm, '');
    expect(code.match(/\bsameEntity\b/g)).toHaveLength(3);
  });
});

describe('CP2.4: the hook and the identity anchor never run the look classifier', () => {
  it('the sheets hook imports only types from sheetLook and calls none of its classifiers', () => {
    const source = read(HOOK);
    // S3-004b CP4.2: the hook no longer imports sheetLook at all (the guard's suggestions reach it through
    // sheetPrompt.ts); any import from it it gains again must be a type only. The import pattern is checked on a known
    // line, so an empty result means "none", not "the pattern broke".
    const pattern = /^import[^;]*from '@\/lib\/rc3\/sheetLook';$/gm;
    expect("import type { LeftOutPart } from '@/lib/rc3/sheetLook';".match(pattern)).toHaveLength(1);
    const imports = source.match(pattern) ?? [];
    for (const line of imports) expect(line, line).toMatch(/^import type /);
    for (const name of ['lookOf', 'sceneStateTerms', 'LOOK_CATEGORIES']) {
      expect(source, name).not.toMatch(new RegExp(`\\b${name}\\b`));
    }
  });

  it('the variant anchor (which base image a linked draw receives) does not read the look lists', () => {
    // rc3Identity.ts picks the base's face crop or whole sheet for a linked draw; a look-based choice there would pick
    // the identity reference by classifier.
    const source = read('src/lib/rc3/rc3Identity.ts');
    expect(source).not.toMatch(/sheetLook|\blookOf\b|rc3_step3_look/);
  });

  it('the page is the only place outside tests that reads the hook’s sameEntity (Rc3Steps.test.tsx scans it)', () => {
    const files: string[] = [];
    const walk = (dir: string) => {
      for (const entry of fs.readdirSync(path.join(process.cwd(), dir), { withFileTypes: true })) {
        const rel = path.join(dir, entry.name);
        if (entry.isDirectory()) walk(rel);
        else if (/\.tsx?$/.test(entry.name) && !/\.test\.tsx?$/.test(entry.name)) files.push(rel);
      }
    };
    walk('src');
    const readers = files.filter((file) => /\.sameEntity\b/.test(read(file))).sort();
    expect(readers).toEqual(['src/components/Mithril/Rc3Script/steps/Rc3SheetsStep.tsx']);
  });
});
