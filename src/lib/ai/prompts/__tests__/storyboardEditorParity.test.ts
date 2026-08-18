/**
 * #718 — the storyboard-editor remix prompt exists on both sides of the
 * language boundary, and this fails when they drift.
 *
 * The duplication is a decision, not an oversight. The storyboard editor stage
 * uses the backend path (`useStoryboardEditorOrchestrator`), but `PanelEditor`
 * and `ModelsLabStyleConverter` call the frontend route as a generic
 * image-remix utility and have no backend job type to move to. So both bodies
 * stay, and this test is what keeps them honest.
 *
 * It reads the Python source directly rather than comparing a checked-in
 * snapshot of it. A snapshot would only prove the TS side hasn't changed —
 * the failure mode here is someone editing the *Python* prompt and never
 * learning a TS copy exists.
 */
import fs from 'fs';
import path from 'path';
import { describe, expect, it } from 'vitest';

import { storyboardEditorRemixV1 } from '../storyboard-editor';

const PY_PROMPTS = path.join(
  __dirname,
  '..', '..', '..', '..', '..',
  'mithril-backend', 'app', 'prompts', 'storyboard_editor.py',
);

/**
 * Pulls the f-string body out of a `def <name>(...) -> str: return f"""..."""`
 * builder. Deliberately crude — a real Python parse would be more machinery
 * than this earns, and a malformed match fails the test rather than passing it
 * silently.
 */
function extractPythonFString(source: string, fnName: string): string {
  const fn = source.split(`def ${fnName}(`)[1];
  expect(fn, `${fnName} not found in storyboard_editor.py`).toBeDefined();

  const match = fn.match(/return f"""([\s\S]*?)"""/);
  expect(match, `no f-string body found in ${fnName}`).not.toBeNull();

  return match![1];
}

/**
 * Interpolation syntax differs between the languages (`${x}` vs `{x}`) and the
 * variable names need not match. Normalize both to a single placeholder so the
 * comparison is about prompt text, which is the thing that must agree.
 */
const normalize = (s: string) =>
  s
    .replace(/\$\{[^}]*\}/g, '{}')
    .replace(/\{[^}]*\}/g, '{}')
    // Trailing whitespace differs between the two sources and is invisible to
    // the model, so it must not be what this test reports on.
    .split('\n')
    .map((line) => line.trimEnd())
    .join('\n')
    .trim();

describe('storyboard-editor remix prompt parity (TS ↔ Python)', () => {
  it('the Python source is where this test expects it', () => {
    expect(fs.existsSync(PY_PROMPTS), `missing: ${PY_PROMPTS}`).toBe(true);
  });

  it('renders the same text as ACTIVE_STORYBOARD_EDITOR_REMIX_PROMPT', () => {
    const python = extractPythonFString(
      fs.readFileSync(PY_PROMPTS, 'utf8'),
      '_render_remix_prompt',
    );

    // Render with the placeholder token itself, so both sides reduce to the
    // same `{}` after normalization rather than comparing a substituted value
    // against an unsubstituted Python field.
    const ts = storyboardEditorRemixV1.render({
      remixPrompt: '{}',
      originalContext: '{}',
    });

    expect(
      normalize(ts),
      'The frontend and backend storyboard-editor remix prompts have diverged. ' +
        'Both are live (see this file\'s header). Update whichever side is stale, ' +
        'or resolve the duplication and delete this test.',
    ).toBe(normalize(python));
  });

  it('declares the same model as the Python side', () => {
    const source = fs.readFileSync(PY_PROMPTS, 'utf8');
    const model = source.match(/^MODEL_NAME = "([^"]+)"/m);

    expect(model, 'MODEL_NAME not found in storyboard_editor.py').not.toBeNull();
    expect(storyboardEditorRemixV1.model).toBe(model![1]);
  });
});
