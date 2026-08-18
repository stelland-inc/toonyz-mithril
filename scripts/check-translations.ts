#!/usr/bin/env tsx
/**
 * CLI wrapper: `npm run i18n:check`. Exits non-zero on any defect.
 *
 * Unreferenced rows are warnings, not errors (#756): the scan cannot prove a key is dead —
 * the consumer webnovel site shares this file and reaches some rows through runtime values.
 */
import { checkTranslationsFile, TRANSLATIONS_CSV } from './lib/checkTranslations';

const { errors, warnings } = checkTranslationsFile();

if (warnings.length > 0) {
  console.warn(`! ${warnings.length} row(s) in ${TRANSLATIONS_CSV} look unreferenced:`);
  for (const warning of warnings) console.warn(`  - ${warning}`);
  console.warn('  Verify against the consumer-site call sites before deleting any of them.');
}

if (errors.length === 0) {
  console.log(`✓ ${TRANSLATIONS_CSV} is valid`);
  process.exit(0);
}

console.error(`✗ ${errors.length} problem(s) in ${TRANSLATIONS_CSV}:`);
for (const error of errors) console.error(`  - ${error}`);
process.exit(1);
