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

export function checkTranslationsFile(file: string = TRANSLATIONS_CSV, options?: CheckOptions): string[] {
  return checkTranslations(fs.readFileSync(file, 'utf8'), options);
}
