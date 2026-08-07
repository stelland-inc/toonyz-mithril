/**
 * Storyboard editor prompts (#719 — moved verbatim from
 * src/app/api/storyboard-editor/*, no wording changes).
 *
 * This body is duplicated on the backend as
 * `mithril-backend/app/prompts/storyboard_editor.py`
 * (`ACTIVE_STORYBOARD_EDITOR_REMIX_PROMPT`). The duplication is deliberate,
 * not an oversight: the storyboard editor stage itself uses the backend path
 * via `useStoryboardEditorOrchestrator`, but `PanelEditor` and
 * `ModelsLabStyleConverter` call this route as a generic image-remix utility
 * and have no backend job type to move to (#718).
 *
 * `__tests__/storyboardEditorParity.test.ts` fails if the two bodies drift.
 */
import type { PromptTemplate } from './types';

export interface StoryboardEditorRemixVars {
  remixPrompt: string;
  originalContext: string;
}

export const storyboardEditorRemixV1: PromptTemplate<StoryboardEditorRemixVars> = {
  id: 'storyboard-editor-remix-v1',
  version: '1.0.0',
  model: 'gemini-2.5-flash-image',
  render: ({ remixPrompt, originalContext }) => `
Modify the provided anime screenshot.
Instruction: ${remixPrompt}
Context: ${originalContext}
STRICTLY maintain character colors from Asset References and overall style.
REMOVE all text, bubbles, and borders.
`,
};
