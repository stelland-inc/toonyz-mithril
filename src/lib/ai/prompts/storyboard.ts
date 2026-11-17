import type { PromptTemplate } from './types';

// #718 — storySplitterSystemV1 / ACTIVE_STORYBOARD_PROMPT lived here until the
// split_story route that rendered them was deleted as dead. The backend's
// two-stage splitter (ACTIVE_STORY_SPLITTER_CANDIDATES_PROMPT + its pass-2
// prompt) supersedes it; the two were never copies of each other.


// ---------------------------------------------------------------------------
// storyboard/revise-scene
// ---------------------------------------------------------------------------

export const storyboardReviseSceneSystemV1: PromptTemplate = {
  id: 'storyboard-revise-scene-system-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash-lite',
  render: () => `You are a storyboard revision assistant. Revise the provided scene clips according to the instruction.
Return a JSON object with a "clips" array (same length as input).
For each clip return ONLY these fields: story, imagePrompt, videoPrompt, dialogue, dialogueEn, narration, narrationEn, sfx, sfxEn, backgroundPrompt.
Preserve exact values for anything not affected by the instruction.
Apply the instruction coherently across ALL clips in the scene.
Output valid JSON only — no markdown fences.`,
};

export interface StoryboardReviseSceneClip {
  story: string;
  imagePrompt: string;
  videoPrompt: string;
  dialogue: string;
  dialogueEn: string;
  narration: string;
  narrationEn: string;
  sfx: string;
  sfxEn: string;
  backgroundPrompt: string;
}

export interface StoryboardReviseSceneUserVars {
  instruction: string;
  clips: StoryboardReviseSceneClip[];
}

export const storyboardReviseSceneUserV1: PromptTemplate<StoryboardReviseSceneUserVars> = {
  id: 'storyboard-revise-scene-user-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash-lite',
  render: ({ instruction, clips }) => `Instruction: "${instruction}"

Scene clips (${clips.length} clips):
${JSON.stringify(clips, null, 2)}`,
};
