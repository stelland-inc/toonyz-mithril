import type { ProjectType } from "../config/projectTypes";
import type { GuidedSettings } from "../services/firestore/types";

/**
 * Single source of truth for the guided flow's "Type & Genre" step (PR4, §4.2).
 *
 * Maps each user-facing output type to:
 *   - the `ProjectType` that drives the whole pipeline (and, downstream, the
 *     derived adaptation mode — `webnovel-trailer` → "trailer", else "animation").
 *   - the allowed duration options (in seconds) for that type.
 *
 * NSFW variants are intentionally out of scope for the guided default.
 *
 * Later guided steps (PR5/PR6) consume `formatDurationSeconds` to map the chosen
 * duration onto the params those stages already accept — `targetDuration`
 * (free-form, e.g. "30 sec" / "3 min") for story adaptation and `targetTime`
 * ("MM:SS") for storyboard — without re-deriving the numbers here.
 */

export type GuidedOutputType = GuidedSettings["outputType"];

export interface GuidedOutputTypeConfig {
  /** User-facing label. */
  label: string;
  /** Short helper line shown under the card. */
  description: string;
  /** Pipeline project type this output maps to. */
  projectType: ProjectType;
  /** Allowed duration options for this type, in seconds. */
  durations: number[];
}

export const GUIDED_OUTPUT_TYPES: Record<GuidedOutputType, GuidedOutputTypeConfig> = {
  trailer: {
    label: "Trailer",
    description: "A short, punchy teaser of your story.",
    projectType: "webnovel-trailer",
    durations: [15, 30],
  },
  "short-animation": {
    label: "Short animation",
    description: "A longer animated adaptation of your story.",
    projectType: "text-to-video",
    durations: [90, 180],
  },
};

/** Ordered list of output types for rendering the selector. */
export const GUIDED_OUTPUT_TYPE_ORDER: GuidedOutputType[] = [
  "trailer",
  "short-animation",
];

/**
 * Aspect-ratio selection for the guided flow (#257).
 *
 * Single source of truth replacing the former hardcoded `GUIDED_ASPECT_RATIO` /
 * `ASPECT_LABEL` constants scattered across the guided hooks/steps. v1 scope is
 * provider-native aspect only (16:9 / 9:16 — no 1:1, no outpaint). Absence of a
 * stored value is treated as `DEFAULT_GUIDED_ASPECT` for backward compatibility.
 */
export type GuidedAspectRatio = NonNullable<GuidedSettings["aspectRatio"]>;

/** Fallback aspect when a project has no stored `guidedSettings.aspectRatio`. */
export const DEFAULT_GUIDED_ASPECT: GuidedAspectRatio = "16:9";

export interface GuidedAspectOption {
  value: GuidedAspectRatio;
  label: string;
}

/** Ordered aspect options for the Type & Genre selector. */
export const GUIDED_ASPECT_OPTIONS: GuidedAspectOption[] = [
  { value: "16:9", label: "Landscape (16:9)" },
  { value: "9:16", label: "Portrait (9:16)" },
];

/**
 * Format a duration in seconds into the forms downstream steps need.
 *  - `human`: friendly label (e.g. "30 sec", "3 min") — maps to `targetDuration`.
 *  - `clock`: "MM:SS" (e.g. "00:30", "03:00") — maps to storyboard `targetTime`.
 *  - `label`: what the duration selector shows in the UI.
 */
/**
 * Part index of the FIRST episode. The guided hooks (adaptation, storyboard,
 * ContinueAutomationBanner) default to this part; additional episodes are driven
 * explicitly via `run(partIndex)` (see hooks/useGuidedEpisodes.ts).
 */
export const GUIDED_PART_INDEX = 0;

export function formatDurationSeconds(seconds: number): {
  human: string;
  clock: string;
  label: string;
} {
  const mm = Math.floor(seconds / 60);
  const ss = seconds % 60;
  const clock = `${String(mm).padStart(2, "0")}:${String(ss).padStart(2, "0")}`;

  let human: string;
  if (seconds < 60) {
    human = `${seconds} sec`;
  } else if (ss === 0) {
    human = `${mm} min`;
  } else {
    human = `${mm} min ${ss} sec`;
  }

  return { human, clock, label: human };
}
