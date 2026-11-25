/**
 * S3-004 a × S3-005 integration (2026-11-24): the boundary between look detection and the identity anchor.
 *
 * CP2.4's scan pins that rc3Identity.ts never reads the look lists. Since CP1.2 the identity anchor (which base picture
 * a linked draw receives) is chosen through nextDrawing.ts and useRc3Identity.ts, which that scan does not read. This
 * file pins the boundary on the merged code:
 * - nothing the identity-anchor files import, directly or through any chain of imports (type imports included), is the
 *   look classifier, its word list or the prompt guard's helpers;
 * - those files name no classifier function;
 * - the page reads the look module in exactly three non-test files, in any import form.
 * - the anchor a linked draw sends never depends on the row's description (behaviour, `rc3NextDrawing`): a look check
 *   written by hand (a regex on 얼굴, slender …) imports nothing, so only this case can catch it.
 * The import walk is strict on purpose: an anchor file may not import the sheets hook either, even for a type, since
 * the hook reaches the look module and the guard; move a shared type to a module of its own instead.
 * The sheets hook itself legitimately imports a look type and the guard helpers; that the guard never decides the
 * identity reference is pinned by useRc3Sheets.test.ts ("with the prompt guard on, the card and the draw leave out the
 * same parts": the anchor is still sent).
 */
import fs from 'fs';
import path from 'path';
import { describe, expect, it } from 'vitest';

import { variantAnchor, type Rc3IdentityList } from '@/lib/rc3/rc3Identity';
import { lookOf, type LookCategory } from '@/lib/rc3/sheetLook';
import { rc3NextDrawing, type Rc3NextDrawingContext } from '../utils/nextDrawing';
import type { Rc3SheetRow } from '../utils/sheets';

const ROOT = process.cwd();
const read = (file: string) => fs.readFileSync(path.join(ROOT, file), 'utf8');

/** Every module specifier a file names: static and type imports, re-exports, side-effect imports, import() and require(). */
function specifiers(source: string): string[] {
  const out: string[] = [];
  const patterns = [
    /(?:import|export)\s+(?:type\s+)?[^'";]*?\bfrom\s*['"]([^'"]+)['"]/g,
    /^\s*import\s+['"]([^'"]+)['"]/gm,
    /\bimport\(\s*['"]([^'"]+)['"]\s*\)/g,
    /\bimport\(\s*`([^`$]+)`\s*\)/g,
    /\brequire\(\s*['"]([^'"]+)['"]\s*\)/g,
  ];
  for (const pattern of patterns) for (const match of source.matchAll(pattern)) out.push(match[1]);
  return out;
}

/** The repo file a specifier points to ('@/x' is src/x), or the specifier itself for a package. */
function resolve(spec: string, from: string): string {
  let base: string;
  if (spec.startsWith('@/')) base = path.join('src', spec.slice(2));
  else if (spec.startsWith('.')) base = path.normalize(path.join(path.dirname(from), spec));
  else return spec;
  for (const candidate of [`${base}.ts`, `${base}.tsx`, path.join(base, 'index.ts'), path.join(base, 'index.tsx'), base]) {
    if (fs.existsSync(path.join(ROOT, candidate)) && fs.statSync(path.join(ROOT, candidate)).isFile()) return candidate;
  }
  return base;
}

/** Every repo file reachable from `start` through imports of any kind. */
function closure(start: string): string[] {
  const seen = new Set<string>();
  const stack = [start];
  while (stack.length > 0) {
    const file = stack.pop()!;
    if (seen.has(file)) continue;
    seen.add(file);
    if (!/\.tsx?$/.test(file) || !fs.existsSync(path.join(ROOT, file))) continue;
    for (const spec of specifiers(read(file))) stack.push(resolve(spec, file));
  }
  return [...seen].sort();
}

const IDENTITY_FILES = [
  'src/lib/rc3/rc3Identity.ts',
  'src/components/Mithril/Rc3Script/utils/nextDrawing.ts',
  'src/components/Mithril/Rc3Script/hooks/useRc3Identity.ts',
];
const LOOK_MODULE = 'src/lib/rc3/sheetLook.ts';
const GUARD_HELPERS = 'src/components/Mithril/Rc3Script/utils/sheetPrompt.ts';
const forbiddenFile = (file: string) =>
  file === LOOK_MODULE || file === GUARD_HELPERS || /rc3_step3_look|sheetLook(\.ts)?$|sheetPrompt(\.ts)?$/.test(file);

describe('integration audit: look detection never reaches the identity anchor', () => {
  it.each(IDENTITY_FILES)('nothing %s imports, at any depth, is the look classifier, its list or the guard helpers', (file) => {
    expect(fs.existsSync(path.join(ROOT, file)), `${file} exists`).toBe(true);
    const reached = closure(file);
    expect(reached, 'the walk starts from the file itself').toContain(file);
    expect(reached.filter(forbiddenFile), file).toEqual([]);
  });

  it.each(IDENTITY_FILES)('%s names no classifier or guard function', (file) => {
    expect(read(file)).not.toMatch(
      /\b(?:lookOf|sheetLookText|sceneStateTerms|withoutExclusions|withoutNotLook|LOOK_CATEGORIES|rc3PropSheetLeftOut|rc3PropSheetPrompt|rc3CharacterSourceText)\b|rc3_step3_look/
    );
  });

  it('the walk follows every import form (a self-check of the scan)', () => {
    const forms = [
      "import { a } from './x';",
      "import type { B } from '@/lib/y';",
      "export { c } from '../z';",
      "import './side';",
      "const m = await import('./lazy');",
      "const r = require('./old');",
      'const t = await import(`./tmpl`);',
    ].join('\n');
    expect(specifiers(forms).sort()).toEqual(['../z', './lazy', './old', './side', './tmpl', './x', '@/lib/y'].sort());
  });

  it('the page reads the look module in exactly three non-test files, and the sheets hook only for a type', () => {
    const files: string[] = [];
    const walk = (dir: string) => {
      for (const entry of fs.readdirSync(path.join(ROOT, dir), { withFileTypes: true })) {
        const rel = path.join(dir, entry.name);
        if (entry.isDirectory()) walk(rel);
        else if (/\.tsx?$/.test(entry.name) && !/\.test\.tsx?$/.test(entry.name)) files.push(rel);
      }
    };
    walk('src');
    const readers = files.filter((file) => specifiers(read(file)).some((spec) => resolve(spec, file) === LOOK_MODULE)).sort();
    expect(readers).toEqual([
      'src/components/Mithril/Rc3Script/hooks/useRc3Sheets.ts',
      'src/components/Mithril/Rc3Script/steps/Rc3SheetsStep.tsx',
      'src/components/Mithril/Rc3Script/utils/sheetPrompt.ts',
    ]);
    const hookImports = read('src/components/Mithril/Rc3Script/hooks/useRc3Sheets.ts')
      .split('\n')
      .filter((line) => /sheetLook/.test(line) && /^\s*import\b/.test(line));
    expect(hookImports).toEqual(["import type { LeftOutPart } from '@/lib/rc3/sheetLook';"]);
  });
});

describe('integration: the anchor a linked draw sends never depends on the description', () => {
  const FACE = 'https://cdn/crops/mina-face.webp';
  const SHEET = 'https://cdn/mina-sheet.webp';
  const UPLOAD = 'https://cdn/uploads/child-pose.webp';
  const list = {
    rows: [
      {
        entityId: 'C_MINA', name: 'Mina', sheetImageRef: SHEET, usable: true, record: null,
        crops: { key: 'k1', status: 'auto', crops: { face: FACE, body: 'https://cdn/crops/mina-body.webp' } },
      },
    ],
    records: { C_MINA_CHILD: { inheritsFrom: 'C_MINA', ageNote: '', constraints: [], version: 1 } },
    findings: [],
  } as unknown as Rc3IdentityList;
  const ctx: Rc3NextDrawingContext = {
    defaultPrompt: (anchor) => (anchor ? 'PROMPT WITH THE IDENTITY CLAUSE.' : 'PLAIN PROMPT.'),
    identityAssets: true,
    identityList: list,
    baseNames: { C_MINA: 'Mina' },
    maxReferences: 4,
  };
  const row = (description: string) =>
    ({
      kind: 'character', id: 'C_MINA_CHILD', label: 'Mina (child)', description,
      prompt: null, promptBasis: null, promptSourceKo: null, referenceImageRefs: [UPLOAD],
    }) as unknown as Rc3SheetRow;
  // Descriptions that state each kind of look, in Korean and English, and two that state none.
  const DESCRIPTIONS: Array<[string, LookCategory | null]> = [
    ['갸름한 얼굴에 큰 눈', 'face'], ['a handsome man with dimples', 'face'],
    ['검은 단발머리', 'identity'], ['long black hair and a scar', 'identity'],
    ['마른 체형의 키 큰 소녀', 'build'], ['a slender, tall girl', 'build'],
    ['교복 차림에 안경', 'outfit'], ['a school uniform and a red coat', 'outfit'],
    ['창백한 피부', 'skin'], ['pale skin', 'skin'],
    ['소심한 성격', null], ['', null],
  ];
  const sentence = variantAnchor('C_MINA_CHILD', list, { C_MINA: 'Mina' })!.sentence;

  it('the descriptions cover every look kind (a self-check)', () => {
    for (const [text, kind] of DESCRIPTIONS) {
      if (kind) expect(lookOf(text).categories, text).toContain(kind);
      else expect(lookOf(text).stated, text).toBe(false);
    }
    const kinds = new Set(DESCRIPTIONS.map(([, kind]) => kind).filter(Boolean));
    expect([...kinds].sort()).toEqual(['build', 'face', 'identity', 'outfit', 'skin']);
  });

  it.each(DESCRIPTIONS)('%j: the same anchor, references and same-person sentence', (description) => {
    const next = rc3NextDrawing(row(description), ctx);
    expect(next.anchor).toMatchObject({ baseId: 'C_MINA', source: 'face', imageUrl: FACE });
    expect(next.references).toEqual([FACE, UPLOAD]);
    expect(next.prompt).toBe(`PROMPT WITH THE IDENTITY CLAUSE. ${sentence}`);
    expect(next.identity).toEqual(rc3NextDrawing(row(''), ctx).identity);
  });
});
