/**
 * Source-based content hashing for frontend PromptTemplates (#715).
 *
 * Node-only (fs/typescript/crypto) — must never be imported from app/component
 * code. It backs the `prompts:lock` CLI and the lockfile vitest guard, both of
 * which read prompt module *source files* directly rather than a runtime
 * `.render.toString()` — the latter is sensitive to minification/transpiler
 * output and would silently pass a production build with a different hash.
 */
import crypto from 'crypto';
import fs from 'fs';
import ts from 'typescript';

export interface PromptHashEntry {
  id: string;
  version: string;
  hash: string;
}

function isExported(node: ts.VariableStatement): boolean {
  return !!node.modifiers?.some((m) => m.kind === ts.SyntaxKind.ExportKeyword);
}

/**
 * Parses one prompt module and returns a hash entry per exported
 * `PromptTemplate` object literal. Folds in the source of any module-level
 * `const` the template's `render` body references by name, so a template
 * whose render is just `() => SOME_CONSTANT` isn't hash-blind to edits of
 * SOME_CONSTANT (this is the case for trailer.ts's cinematic/anime prompts).
 */
export function hashPromptModule(filePath: string): PromptHashEntry[] {
  // Normalize line endings before hashing. `node.getText()` returns raw source,
  // so a CRLF checkout hashes differently from an LF one — every template, not
  // just edited ones. With `core.autocrlf=true` and no `.gitattributes`, that
  // means a lockfile written on Windows fails on Linux CI and vice versa, with
  // the guard reporting it as "source changed but version is still ...".
  // Hashes are LF-canonical on every platform. (The Python side gets this for
  // free: `inspect.getsource` reads with universal newlines.)
  const source = fs.readFileSync(filePath, 'utf8').replace(/\r\n/g, '\n');
  const sourceFile = ts.createSourceFile(filePath, source, ts.ScriptTarget.Latest, true);

  const topLevelConsts = new Map<string, string>();
  sourceFile.forEachChild((node) => {
    if (ts.isVariableStatement(node)) {
      for (const decl of node.declarationList.declarations) {
        if (ts.isIdentifier(decl.name) && decl.initializer) {
          topLevelConsts.set(decl.name.text, node.getText(sourceFile));
        }
      }
    }
  });

  const entries: PromptHashEntry[] = [];

  sourceFile.forEachChild((node) => {
    if (!ts.isVariableStatement(node) || !isExported(node)) return;

    for (const decl of node.declarationList.declarations) {
      if (!decl.initializer || !ts.isObjectLiteralExpression(decl.initializer)) continue;
      const typeText = decl.type?.getText(sourceFile) ?? '';
      if (!typeText.startsWith('PromptTemplate')) continue;

      let id: string | undefined;
      let version: string | undefined;
      let renderText: string | undefined;

      for (const prop of decl.initializer.properties) {
        if (!ts.isPropertyAssignment(prop)) continue;
        const name = ts.isIdentifier(prop.name) ? prop.name.text : undefined;
        if (name === 'id' && ts.isStringLiteral(prop.initializer)) {
          id = prop.initializer.text;
        } else if (name === 'version' && ts.isStringLiteral(prop.initializer)) {
          version = prop.initializer.text;
        } else if (name === 'render') {
          renderText = prop.getText(sourceFile);
        }
      }

      if (!id || !version || !renderText) continue;

      let payload = renderText;
      for (const [constName, constText] of topLevelConsts) {
        if (new RegExp(`\\b${constName}\\b`).test(renderText)) {
          payload += constText;
        }
      }

      const hash = crypto.createHash('sha256').update(payload).digest('hex').slice(0, 12);
      entries.push({ id, version, hash });
    }
  });

  return entries;
}
