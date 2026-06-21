import type { Scene, VoicePrompt, CharacterIdSummary } from "../StoryboardGenerator/types/index";

export type StoryboardPartData = {
  scenes: Scene[];
  voicePrompts: VoicePrompt[];
  characterIdSummary?: CharacterIdSummary[];
  genre?: string;
};
