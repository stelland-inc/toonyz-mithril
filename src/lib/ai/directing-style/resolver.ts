import { assemble, translateForGemini, resolveAspect } from "./translate";
import { validate } from "./validate";
import { getStyleEntry } from "./registry";

export interface ResolveStyleInput {
  projectFormat: "landscape" | "portrait" | "square";
  scene?: {
    subject: string;
    location: string;
    action: string;
  };
}

export interface ResolvedStyle {
  stylePrompt: string;
  movementTokens: string[];
  storyboardHint: string;
  warnings: string[];
}

export function resolveStyle(styleId: string, input: ResolveStyleInput): ResolvedStyle {
  const entry = getStyleEntry(styleId);

  if (!entry) {
    // Graceful fallback for unknown styleId
    return {
      stylePrompt: "",
      movementTokens: [],
      storyboardHint: "",
      warnings: [`Unknown styleId: "${styleId}"`],
    };
  }

  const { preset, card } = entry;

  const sceneBlock = input.scene
    ? `Subject: ${input.scene.subject}. Location: ${input.scene.location}. Action: ${input.scene.action}.`
    : undefined;

  const raw = assemble(preset, card, sceneBlock);
  const stylePrompt = translateForGemini(raw);

  // M1–M6 descriptors from movementPrinciples
  const movementTokens = preset.core.movementPrinciples.map((m) => m.descriptor);

  // Short style cue: film title + aspect
  const storyboardHint = `${card.filmTitle} (${resolveAspect(card.aspect, input.projectFormat)})`;

  const { warnings } = validate(stylePrompt, preset.validationChecks);

  return { stylePrompt, movementTokens, storyboardHint, warnings };
}
