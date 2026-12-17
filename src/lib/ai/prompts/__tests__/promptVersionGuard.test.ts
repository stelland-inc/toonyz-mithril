/**
 * #712 / #719 — frontend mirror of the backend guard in
 * `mithril-backend/tests/test_prompt_version_guard.py`.
 *
 * Two properties, both enforced statically (TS AST) rather than by mocking a
 * runtime call, so an API route that no existing test exercises is still
 * covered:
 *
 *  1. Every `callGeminiText` / `callGeminiImage` call in `src/app/api/` (and, since the 12-17 OpenAI migration,
 *     every `callText` / `callImage` call through the provider routers) passes
 *     `meta.promptVersion`, and its value derives from a `PromptTemplate`
 *     (`<template>.version`) rather than a hardcoded string. A literal
 *     satisfies "key present" but not "version names the prompt text it was
 *     rendered from" — the exact defect #720 closed on the backend.
 *  2. No route under `src/app/api/` (excluding `tools/*`) newly bypasses the
 *     `@/lib/ai/gemini` wrapper by constructing `new GoogleGenAI` itself. A
 *     bypassing route is invisible to check 1 *and* unlogged.
 *
 * `tools/*` is out of scope by the decision recorded in #719: it backs the
 * standalone Tools components, not the Mithril pipeline, so its prompts don't
 * feed pipeline artifacts.
 *
 * If this fails on a call site you just added, render from a template in
 * `src/lib/ai/prompts/` and pass
 * `meta: { stage: ..., routeKind: 'direct', promptVersion: xV1.version }`.
 * Do not widen the AST matching to make the check quieter, and do not add an
 * allowlist entry without a tracking issue.
 */
import fs from 'fs';
import path from 'path';
import { describe, expect, it } from 'vitest';
import ts from 'typescript';

const API_DIR = path.join(__dirname, '..', '..', '..', '..', 'app', 'api');

/**
 * Wrapper functions that accept a `meta` option, with the position of their options argument: the Gemini wrappers in
 * `src/lib/ai/gemini.ts` take it first, the provider routers (`textRouter.ts`, `imageRouter.ts`) after the task id.
 */
const GUARDED_CALLEES = new Map<string, number>([
  ['callGeminiText', 0],
  ['callGeminiImage', 0],
  ['callText', 1],
  ['callImage', 1],
]);

/**
 * Routes that take `prompt` straight from the request body and pass it
 * through — there is no authored prompt text to version, so there is nothing
 * for a `PromptTemplate` to name. This is the "correctly excluded" set
 * enumerated in #719, not a backlog.
 *
 * Held honest by `passthrough routes still have no authored prompt` below: if
 * one of these starts rendering from the registry, the exemption is stale and
 * the test fails.
 */
const PASSTHROUGH_ROUTES: ReadonlySet<string> = new Set([
  'generate_bg_sheet/generate-from-reference/route.ts',
  'generate_character_sheet/generate-image/route.ts',
  'generate_character_sheet/generate-profile/route.ts',
  'image/remix/route.ts',
  'nano_banana/route.ts',
]);

/**
 * Routes whose prompt is still inline, deliberately deferred.
 *
 * Empty: the #719 step-2 scan resolved every entry by deletion rather than
 * migration. Each was a duplicate of a backend prompt with no reachable
 * frontend caller (#718).
 *
 * Keep it empty. A new inline-prompt route should render from
 * `src/lib/ai/prompts/` instead of being parked here.
 */
const PENDING_MIGRATION: ReadonlySet<string> = new Set([]);

/**
 * Routes that construct `new GoogleGenAI` instead of calling the wrapper.
 * Unversioned *and* unlogged. Closing criterion of #719 is that this set
 * reaches empty; the guard exists so it cannot grow in the meantime.
 */
const BYPASSING_ROUTES: ReadonlySet<string> = new Set([
  'generate_prop_sheet/generate-image/route.ts',
]);

/**
 * 12-17 (OpenAI migration): routes that sat on BYPASSING_ROUTES because they built `new GoogleGenAI` themselves. They
 * now call through `callText`, so check 1 sees them, but their prompts are still inline strings with no
 * `PromptTemplate` to version. Not the deferred-migration list (which stays empty): these were already exempt, only
 * under another name. Moving the prompt into `src/lib/ai/prompts/` takes a route off this list.
 */
const UNVERSIONED_FORMER_BYPASS: ReadonlySet<string> = new Set([
  'datasets/evaluate/route.ts',
  'datasets/repair/route.ts',
]);

function listRouteFiles(dir: string): string[] {
  const out: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      out.push(...listRouteFiles(full));
    } else if (entry.name.endsWith('.ts')) {
      out.push(full);
    }
  }
  return out;
}

function relativeRoute(filePath: string): string {
  return path.relative(API_DIR, filePath).split(path.sep).join('/');
}

/**
 * `tools/*` is descoped — see the module docstring.
 *
 * `video/providers/*` is a different kind of thing entirely: `veo3.ts` calls
 * `ai.models.generateVideos` with a `prompt` taken from the request body. It
 * is a video-provider adapter, not a route with authored prompt text, and the
 * `@/lib/ai/gemini` wrapper only covers `generateContent`.
 */
function isInScope(route: string): boolean {
  return !route.startsWith('tools/') && !route.startsWith('video/providers/');
}

function isVersionAccess(node: ts.Expression): boolean {
  return ts.isPropertyAccessExpression(node) && node.name.text === 'version';
}

/**
 * Collects locals assigned a `<template>.version` anywhere in the file, so the
 * conditional-prompt shape used by `generate-from-sketch` still passes:
 *
 *   let promptVersion: string | undefined;
 *   if (styleReference) { promptVersion = xV1.version; }
 *   ... meta: { ..., promptVersion }
 *
 * One hop only, and file-scoped rather than flow-sensitive — enough to
 * distinguish "derived from a template" from "hardcoded string", which is what
 * this guard is for.
 */
function localsAssignedTemplateVersion(sourceFile: ts.SourceFile): Set<string> {
  const names = new Set<string>();
  const visit = (node: ts.Node): void => {
    if (
      ts.isVariableDeclaration(node) &&
      ts.isIdentifier(node.name) &&
      node.initializer &&
      isVersionAccess(node.initializer)
    ) {
      names.add(node.name.text);
    }
    if (
      ts.isBinaryExpression(node) &&
      node.operatorToken.kind === ts.SyntaxKind.EqualsToken &&
      ts.isIdentifier(node.left) &&
      isVersionAccess(node.right)
    ) {
      names.add(node.left.text);
    }
    ts.forEachChild(node, visit);
  };
  visit(sourceFile);
  return names;
}

export function findViolationsInSource(source: string, fileName: string): string[] {
  const sourceFile = ts.createSourceFile(fileName, source, ts.ScriptTarget.Latest, true);
  const templateLocals = localsAssignedTemplateVersion(sourceFile);
  const violations: string[] = [];

  const visit = (node: ts.Node): void => {
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && GUARDED_CALLEES.has(node.expression.text)) {
      const label = `${node.expression.text}(...)`;
      const line = sourceFile.getLineAndCharacterOfPosition(node.getStart(sourceFile)).line + 1;
      const where = `${fileName}:${line}`;

      const arg = node.arguments[GUARDED_CALLEES.get(node.expression.text) ?? 0];
      if (!arg || !ts.isObjectLiteralExpression(arg)) {
        // options built from a variable/call rather than a literal — the keys
        // can't be checked statically. Every current call site passes a literal.
        violations.push(`${where} — ${label} options are not an object literal, cannot verify promptVersion`);
      } else {
        const metaProp = arg.properties.find(
          (p) => ts.isPropertyAssignment(p) && ts.isIdentifier(p.name) && p.name.text === 'meta',
        ) as ts.PropertyAssignment | undefined;

        if (!metaProp) {
          violations.push(`${where} — ${label} has no \`meta\` option`);
        } else if (!ts.isObjectLiteralExpression(metaProp.initializer)) {
          violations.push(`${where} — ${label} \`meta\` is not an object literal, cannot verify promptVersion`);
        } else {
          const promptVersionProp = metaProp.initializer.properties.find(
            (p) =>
              (ts.isPropertyAssignment(p) || ts.isShorthandPropertyAssignment(p)) &&
              ts.isIdentifier(p.name) &&
              p.name.text === 'promptVersion',
          );

          if (!promptVersionProp) {
            violations.push(`${where} — ${label} \`meta\` is missing a \`promptVersion\` key`);
          } else if (ts.isShorthandPropertyAssignment(promptVersionProp)) {
            if (!templateLocals.has(promptVersionProp.name.text)) {
              violations.push(
                `${where} — ${label} \`promptVersion\` shorthand \`${promptVersionProp.name.text}\` is never ` +
                  `assigned a \`<PROMPT_TEMPLATE>.version\` in this file`,
              );
            }
          } else if (ts.isPropertyAssignment(promptVersionProp)) {
            const value = promptVersionProp.initializer;
            const derived = isVersionAccess(value) || (ts.isIdentifier(value) && templateLocals.has(value.text));
            if (!derived) {
              violations.push(
                `${where} — ${label} \`promptVersion\` is not a \`<PROMPT_TEMPLATE>.version\` ` +
                  `access — got \`${value.getText(sourceFile)}\``,
              );
            }
          }
        }
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(sourceFile);
  return violations;
}

function importsGenAiDirectly(source: string, fileName: string): boolean {
  const sourceFile = ts.createSourceFile(fileName, source, ts.ScriptTarget.Latest, true);
  let found = false;
  const visit = (node: ts.Node): void => {
    if (
      ts.isNewExpression(node) &&
      ts.isIdentifier(node.expression) &&
      node.expression.text === 'GoogleGenAI'
    ) {
      found = true;
    }
    ts.forEachChild(node, visit);
  };
  visit(sourceFile);
  return found;
}

const routeFiles = listRouteFiles(API_DIR)
  .map((f) => ({ file: f, route: relativeRoute(f) }))
  .filter(({ route }) => isInScope(route));

describe('frontend prompt version guard', () => {
  it('finds API route files to check', () => {
    expect(routeFiles.length).toBeGreaterThan(0);
  });

  it('every Gemini wrapper call declares a template-derived promptVersion', () => {
    const exempt = new Set([...PASSTHROUGH_ROUTES, ...PENDING_MIGRATION, ...UNVERSIONED_FORMER_BYPASS]);
    const all: string[] = [];

    for (const { file, route } of routeFiles) {
      if (exempt.has(route)) continue;
      const violations = findViolationsInSource(fs.readFileSync(file, 'utf8'), route);
      all.push(...violations);
    }

    expect(
      all,
      'Gemini wrapper call(s) missing a template-derived promptVersion:\n  ' +
        all.join('\n  ') +
        "\n\nFix: render from a PromptTemplate in src/lib/ai/prompts/ and pass " +
        "meta: { stage: ..., routeKind: 'direct', promptVersion: <template>.version }.",
    ).toEqual([]);
  });

  it('no new route bypasses the @/lib/ai/gemini wrapper', () => {
    const unexpected = routeFiles
      .filter(({ route }) => !BYPASSING_ROUTES.has(route))
      .filter(({ file, route }) => importsGenAiDirectly(fs.readFileSync(file, 'utf8'), route))
      .map(({ route }) => route);

    expect(
      unexpected,
      'route(s) construct GoogleGenAI directly instead of calling callGeminiText/callGeminiImage — ' +
        'they are unversioned and unlogged. Route them through @/lib/ai/gemini.',
    ).toEqual([]);
  });

  it('exemption lists are not stale', () => {
    const known = [...PASSTHROUGH_ROUTES, ...PENDING_MIGRATION, ...BYPASSING_ROUTES, ...UNVERSIONED_FORMER_BYPASS];
    const missing = known.filter((route) => !fs.existsSync(path.join(API_DIR, route)));
    expect(missing, 'exempted route(s) no longer exist — drop them from the list').toEqual([]);
  });

  it('passthrough routes still have no authored prompt', () => {
    // If one of these starts rendering from the registry it has an authored
    // prompt after all, and its exemption from the promptVersion check is wrong.
    const nowAuthored = [...PASSTHROUGH_ROUTES].filter((route) =>
      fs.readFileSync(path.join(API_DIR, route), 'utf8').includes('@/lib/ai/prompts'),
    );
    expect(
      nowAuthored,
      'route renders from the prompt registry but is exempted as a passthrough — ' +
        'remove it from PASSTHROUGH_ROUTES and stamp promptVersion',
    ).toEqual([]);
  });

  it('the deferred-migration list is empty', () => {
    // #718 cleared it. Guards against the list being revived as a dumping
    // ground rather than a route rendering from the registry.
    expect([...PENDING_MIGRATION]).toEqual([]);
  });
});

describe('guard behaviour (fixtures)', () => {
  it('rejects a hardcoded literal version', () => {
    const bad = `
      const response = await callGeminiText({
        apiKey,
        params,
        meta: { stage: 'example', routeKind: 'direct', promptVersion: '1.0.0' },
      });
    `;
    const violations = findViolationsInSource(bad, 'fixture_bad.ts');
    expect(violations).toHaveLength(1);
    expect(violations[0]).toContain('not a `<PROMPT_TEMPLATE>.version` access');
  });

  it('rejects a missing promptVersion key', () => {
    const bad = `
      const response = await callGeminiImage({
        apiKey,
        params,
        meta: { stage: 'example', routeKind: 'direct' },
      });
    `;
    const violations = findViolationsInSource(bad, 'fixture_missing.ts');
    expect(violations).toHaveLength(1);
    expect(violations[0]).toContain('missing a `promptVersion` key');
  });

  it('rejects a shorthand never assigned a template version', () => {
    const bad = `
      let promptVersion: string | undefined;
      promptVersion = '1.0.0';
      const response = await callGeminiImage({
        apiKey,
        params,
        meta: { stage: 'example', promptVersion },
      });
    `;
    const violations = findViolationsInSource(bad, 'fixture_shorthand_bad.ts');
    expect(violations).toHaveLength(1);
    expect(violations[0]).toContain('is never assigned');
  });

  it('accepts a direct template version access', () => {
    const good = `
      const response = await callGeminiText({
        apiKey,
        params,
        meta: { stage: 'example', routeKind: 'direct', promptVersion: exampleV1.version },
      });
    `;
    expect(findViolationsInSource(good, 'fixture_good.ts')).toEqual([]);
  });

  it('accepts a shorthand assigned a template version conditionally', () => {
    const good = `
      let promptVersion: string | undefined;
      if (styleReference) {
        promptVersion = exampleV1.version;
      }
      const response = await callGeminiImage({
        apiKey,
        params,
        meta: { stage: 'example', promptVersion },
      });
    `;
    expect(findViolationsInSource(good, 'fixture_shorthand_good.ts')).toEqual([]);
  });

  it('checks the routers too: their options come after the task id (12-17)', () => {
    const bad = `
      const { response } = await callText('prompt_rewrite', {
        params,
        meta: { stage: 'example', routeKind: 'direct', promptVersion: '1.0.0' },
      });
      const picture = await callImage('thumbnail_image', { params, meta: { stage: 'example' } });
    `;
    const violations = findViolationsInSource(bad, 'fixture_router_bad.ts');
    expect(violations).toHaveLength(2);
    expect(violations[0]).toContain('callText(...)');
    expect(violations[1]).toContain('callImage(...) `meta` is missing a `promptVersion` key');
    const good = `
      const { response } = await callText('prompt_rewrite', {
        params,
        meta: { stage: 'example', routeKind: 'direct', promptVersion: exampleV1.version },
      });
    `;
    expect(findViolationsInSource(good, 'fixture_router_good.ts')).toEqual([]);
  });
});
