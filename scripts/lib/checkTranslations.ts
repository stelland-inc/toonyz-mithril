/**
 * Validator for `public/translations.csv` (issue #747).
 *
 * The CSV is RFC 4180 and is parsed at runtime by `parseCsv` in `src/utils/phrases.tsx`.
 * This module is the single source of truth for what "valid" means; it is run both by
 * `npm run i18n:check` and by `scripts/__tests__/checkTranslations.test.ts` so CI fails
 * on a regression.
 */
import fs from 'fs';
import path from 'path';
import { parseCsv } from '@/utils/phrases';
import { PROJECT_TYPE_CONFIGS } from '@/components/Mithril/config/projectTypes';

export const TRANSLATIONS_CSV = path.join(process.cwd(), 'public', 'translations.csv');
export const SRC_DIR = path.join(process.cwd(), 'src');

/** The generated module lists every key by definition, so scanning it would find them all "used". */
const GENERATED_MODULE = path.join(SRC_DIR, 'lib', 'i18n', 'translations.generated.ts');

const SOURCE_FILE = /\.(?:ts|tsx|js|jsx)$/;
const IDENTIFIER = /[A-Za-z0-9_]+/g;

/**
 * Keys the source scan can never see, because the key is computed at runtime rather than
 * written as a literal. `phrase(dictionary, webnovel.genre.toLowerCase(), language)` in
 * `AuthorWorkListComponent.tsx:53` resolves a genre code straight out of Firestore, so these
 * rows are live even though nothing in `src/` mentions them.
 */
const DYNAMICALLY_REFERENCED_KEYS = new Set(['gl', 'manhwa']);

/** Keys that must resolve to a real string for the pipeline UI to render. */
export function requiredMithrilKeys(): string[] {
  const keys = new Set<string>();
  for (const config of Object.values(PROJECT_TYPE_CONFIGS)) {
    keys.add(config.labelKey);
    keys.add(config.descriptionKey);
    for (const stage of config.stages) keys.add(stage.labelKey);
  }
  return [...keys].sort();
}

export interface CheckOptions {
  /**
   * Also assert that every labelKey/descriptionKey in projectTypes.ts has a row.
   * Off for the codegen, which only needs the file to be structurally sound.
   */
  requireMithrilKeys?: boolean;
}

export function checkTranslations(csvText: string, options: CheckOptions = {}): string[] {
  const { requireMithrilKeys = true } = options;
  const errors: string[] = [];
  const rows = parseCsv(csvText);

  if (rows.length === 0) return ['translations.csv is empty'];

  const header = rows[0];
  if (header[0] !== 'tsx') errors.push(`header must start with "tsx", got "${header[0]}"`);

  const ko = header.indexOf('ko');
  const en = header.indexOf('en');
  if (ko === -1) errors.push('header is missing a "ko" column');
  if (en === -1) errors.push('header is missing an "en" column');
  if (ko === -1 || en === -1) return errors;

  const seen = new Map<string, number>();

  rows.slice(1).forEach((row, i) => {
    const line = i + 2;
    const key = row[0];

    if (!key) {
      errors.push(`line ${line}: empty key`);
      return;
    }
    if (row.length > header.length) {
      errors.push(`line ${line}: "${key}" has ${row.length} fields, header declares ${header.length} — an unquoted comma is shifting columns`);
    }
    const first = seen.get(key);
    if (first !== undefined) {
      errors.push(`line ${line}: duplicate key "${key}" (first defined on line ${first}) — the earlier row is silently dead`);
    } else {
      seen.set(key, line);
    }
    if (!(row[ko] ?? '').trim()) errors.push(`line ${line}: "${key}" has an empty "ko" value`);
    if (!(row[en] ?? '').trim()) errors.push(`line ${line}: "${key}" has an empty "en" value`);
  });

  if (requireMithrilKeys) {
    for (const key of requiredMithrilKeys()) {
      if (!seen.has(key)) errors.push(`missing key "${key}" — referenced by src/components/Mithril/config/projectTypes.ts`);
    }
  }

  return errors;
}

/**
 * Every identifier-shaped token in `src/`. Deliberately coarser than "arguments to `t()` and
 * `phrase()`": keys also arrive as `labelKey` fields on config objects and as values of
 * `Record<string, TranslationKey>` maps, and a scan narrow enough to miss those would report
 * live rows as dead. Over-reporting a key as used is a warning that does not fire; under-
 * reporting one invites a delete that breaks the UI.
 */
export function collectSourceTokens(dir: string = SRC_DIR): Set<string> {
  const tokens = new Set<string>();

  const visit = (current: string) => {
    for (const entry of fs.readdirSync(current, { withFileTypes: true })) {
      const full = path.join(current, entry.name);
      if (entry.isDirectory()) {
        if (entry.name !== 'node_modules') visit(full);
        continue;
      }
      if (!SOURCE_FILE.test(entry.name) || full === GENERATED_MODULE) continue;
      for (const token of fs.readFileSync(full, 'utf8').match(IDENTIFIER) ?? []) tokens.add(token);
    }
  };

  visit(dir);
  return tokens;
}

/**
 * Rows defined in the CSV that nothing in `src/` refers to — candidates for the #756 prune,
 * reported as warnings because the scan cannot prove a row is dead.
 *
 * Matching is case-insensitive. The consumer site looks genres up as
 * `webnovel.genre.toLowerCase()`, so `romancefantasy` is reachable wherever `romanceFantasy`
 * appears. That does mean an unrelated identifier can mask a genuinely dead row, which is the
 * direction to err in: a missed warning costs nothing, a wrong one invites a bad delete.
 */
export function findUnreferencedKeys(csvText: string, tokens: Set<string>): string[] {
  const keys = parseCsv(csvText)
    .slice(1)
    .map((row) => row[0])
    .filter(Boolean);

  const lowercasedTokens = new Set([...tokens].map((token) => token.toLowerCase()));

  return keys.filter(
    (key) => !DYNAMICALLY_REFERENCED_KEYS.has(key) && !lowercasedTokens.has(key.toLowerCase()),
  );
}

export interface TranslationsReport {
  /** Defects that fail the build: duplicate key, missing `ko`/`en`, shifted columns. */
  errors: string[];
  /** Non-blocking: rows that look dead. Deleting one is a judgement call, not a lint fix. */
  warnings: string[];
}

export function checkTranslationsFile(
  file: string = TRANSLATIONS_CSV,
  options?: CheckOptions,
): TranslationsReport {
  const csvText = fs.readFileSync(file, 'utf8');
  const errors = checkTranslations(csvText, options);

  // A structurally broken CSV parses into nonsense rows; scanning it would report noise.
  if (errors.length > 0) return { errors, warnings: [] };

  const warnings = findUnreferencedKeys(csvText, collectSourceTokens()).map(
    (key) => `"${key}" is defined but never referenced in src/ — dead row? (#756)`,
  );
  return { errors, warnings };
}
