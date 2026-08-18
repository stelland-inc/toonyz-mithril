#!/usr/bin/env tsx
/**
 * `npm run i18n:generate`         regenerate src/lib/i18n/translations.generated.ts
 * `npm run i18n:generate -- --check`  fail if the committed file is stale (CI guard)
 */
import path from 'path';
import { GENERATED_FILE, generatedFileIsCurrent, writeGeneratedFile } from './lib/generateTranslations';

const relative = path.relative(process.cwd(), GENERATED_FILE);
const check = process.argv.includes('--check');

try {
  if (check) {
    if (generatedFileIsCurrent()) {
      console.log(`✓ ${relative} is up to date`);
      process.exit(0);
    }
    console.error(`✗ ${relative} is stale — run \`npm run i18n:generate\` and commit the result`);
    process.exit(1);
  }

  const { changed, keys } = writeGeneratedFile();
  console.log(`${changed ? 'wrote' : 'unchanged'} ${relative} (${keys} keys)`);
} catch (error) {
  console.error(error instanceof Error ? error.message : error);
  process.exit(1);
}
