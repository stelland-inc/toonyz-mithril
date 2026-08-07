#!/usr/bin/env tsx
/** CLI wrapper: `npm run i18n:check`. Exits non-zero on any defect. */
import { checkTranslationsFile, TRANSLATIONS_CSV } from './lib/checkTranslations';

const errors = checkTranslationsFile();

if (errors.length === 0) {
  console.log(`✓ ${TRANSLATIONS_CSV} is valid`);
  process.exit(0);
}

console.error(`✗ ${errors.length} problem(s) in ${TRANSLATIONS_CSV}:`);
for (const error of errors) console.error(`  - ${error}`);
process.exit(1);
