import { execSync } from 'child_process';
import fs from 'fs';
import path from 'path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { isRc3Step3GlossaryFieldsEnabled } from './step3GlossaryFields';

const NAME = 'NEXT_PUBLIC_RC3_STEP3_GLOSSARY_FIELDS_ENABLED';
const ROOT = process.cwd();
const READER = 'src/lib/rc3/step3GlossaryFields.ts';
const PAGE = 'src/components/Mithril/Rc3Script/steps/Rc3SheetsStep.tsx';

afterEach(() => {
  vi.unstubAllEnvs();
  delete process.env[NAME];
});

describe('M1-8 switch (OQ-1): a build-time setting, off unless exactly "true"', () => {
  it('is off when unset', () => {
    delete process.env[NAME];
    expect(isRc3Step3GlossaryFieldsEnabled()).toBe(false);
  });

  for (const value of ['', 'false', '1', 'TRUE', 'True', ' true', 'true ', 'yes', 'on']) {
    it(`is off for ${JSON.stringify(value)}`, () => {
      vi.stubEnv(NAME, value);
      expect(isRc3Step3GlossaryFieldsEnabled()).toBe(false);
    });
  }

  it('is on only for "true"', () => {
    vi.stubEnv(NAME, 'true');
    expect(isRc3Step3GlossaryFieldsEnabled()).toBe(true);
  });

  it('no tracked env file sets it to true', () => {
    let tracked: string[];
    try {
      tracked = execSync('git ls-files ".env*"', { cwd: ROOT, encoding: 'utf8' }).split('\n').filter(Boolean);
    } catch {
      tracked = ['.env.development.example', '.env.production', '.env.sandbox.example'];
    }
    expect(tracked.length).toBeGreaterThan(0);
    for (const file of tracked) {
      const text = fs.readFileSync(path.join(ROOT, file), 'utf8');
      expect(text, file).not.toMatch(new RegExp(`^\\s*${NAME}\\s*=\\s*["']?true`, 'm'));
    }
  });
});

/** Every non-test source file under src/. */
function sourceFiles(dir = path.join(ROOT, 'src')): string[] {
  const out: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...sourceFiles(full));
    else if (/\.(ts|tsx)$/.test(entry.name) && !/\.test\.(ts|tsx)$/.test(entry.name)) out.push(full);
  }
  return out;
}

describe('M1-8 switch (K-6): read only by the Step 3 page', () => {
  const files = sourceFiles().map((file) => [path.relative(ROOT, file), fs.readFileSync(file, 'utf8')] as const);

  it('only Rc3SheetsStep imports the reader', () => {
    const importers = files
      .filter(([, text]) => /(?:from\s+|import\(\s*)['"][^'"]*\/step3GlossaryFields['"]/.test(text))
      .map(([file]) => file);
    expect(importers).toEqual([PAGE]);
  });

  it('no source file but the reader names the setting', () => {
    expect(files.filter(([, text]) => text.includes(NAME)).map(([file]) => file)).toEqual([READER]);
  });
});
