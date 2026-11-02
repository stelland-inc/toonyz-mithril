/**
 * Every frontend prompt module the lockfile guard scans (#715).
 *
 * Adding a new `src/lib/ai/prompts/*.ts` module with `export const foo:
 * PromptTemplate<...> = {...}` requires listing it here too — otherwise its
 * templates sit outside the lockfile guard.
 */
import path from 'path';

export const PROMPT_MODULE_FILES: string[] = [
  path.join(__dirname, 'bg-sheet.ts'),
  path.join(__dirname, 'character-sheet.ts'),
  path.join(__dirname, 'manga.ts'),
  path.join(__dirname, 'misc.ts'),
  path.join(__dirname, 'prompt-translate.ts'),
  path.join(__dirname, 'prop-detect.ts'),
  path.join(__dirname, 'storyboard-editor.ts'),
  path.join(__dirname, 'storyboard.ts'),
  path.join(__dirname, 'trailer.ts'),
];
