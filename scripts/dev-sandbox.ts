/**
 * `npm run dev:sandbox` — Next dev server pointed at the character-consistency sandbox
 * (Firebase `toonyz-mithril-sandbox`, sandbox S3 bucket, sandbox backend over the SSH
 * tunnel on localhost:8000).
 *
 * Reads `.env.sandbox`, then the optional, uncommitted `.env.sandbox.local` on top of it
 * (for one machine's overrides, e.g. `MITHRIL_BACKEND_URL=http://localhost:8000` to use
 * the backend from `mithril-backend/sandbox` in Docker instead of the sandbox VM). Blanks
 * every key the normal env files define that neither file does (see
 * scripts/lib/sandboxEnv.ts), refuses to start if anything still points at prod, then
 * runs `next dev`. No Firestore emulator.
 */

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import dotenv from 'dotenv';
import {
  NEXT_DEV_ENV_FILES,
  buildSandboxEnv,
  sandboxEnvProblems,
  type EnvMap,
} from './lib/sandboxEnv';

const root = process.cwd();

function readEnvFile(name: string): EnvMap {
  const file = path.join(root, name);
  return fs.existsSync(file) ? dotenv.parse(fs.readFileSync(file)) : {};
}

function main() {
  if (!fs.existsSync(path.join(root, '.env.sandbox'))) {
    console.error('.env.sandbox not found. Copy .env.sandbox.example and fill it in.');
    process.exit(1);
  }
  const overrides = readEnvFile('.env.sandbox.local');
  const sandbox = { ...readEnvFile('.env.sandbox'), ...overrides };
  const others = NEXT_DEV_ENV_FILES.map(readEnvFile);
  const { env, blanked } = buildSandboxEnv(process.env as EnvMap, sandbox, others);

  const problems = sandboxEnvProblems(env, readEnvFile('.env'));
  if (problems.length > 0) {
    console.error('dev:sandbox refusing to start:\n  - ' + problems.join('\n  - '));
    process.exit(1);
  }

  if (Object.keys(overrides).length > 0) {
    console.log(`[dev:sandbox] .env.sandbox.local overrides: ${Object.keys(overrides).sort().join(', ')}`);
  }
  console.log(`[dev:sandbox] Firebase project: ${env.NEXT_PUBLIC_FIREBASE_PROJECT_ID}`);
  console.log(`[dev:sandbox] backend: ${env.MITHRIL_BACKEND_URL}`);
  console.log(`[dev:sandbox] blanked ${blanked.length} key(s) not set in .env.sandbox`);

  const child = spawn('npx', ['next', 'dev'], {
    env: env as NodeJS.ProcessEnv,
    stdio: 'inherit',
    shell: true,
  });
  child.on('exit', (code: number | null) => process.exit(code ?? 0));
}

main();
