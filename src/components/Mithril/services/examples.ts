import type { D1Record, D1Shot, D1AdaptationEntry } from "./datasets/types";

export interface ExamplePayload {
  genre: string;
  structure_slot: string;
  adaptation_action: string;
  scene_summary: string;
  key_line: string;
  transition_note: string;
  hook_strength: number; // 1–5
  custom_api_key?: string;
  // D1Shot camera/visual fields
  shot_type?: string;
  angle?: string;
  movement?: string;
  technique?: string; // comma-separated
  key_pose?: string;
  sound?: string;
  color_hex?: string;
}

/**
 * Maps render_complexity to a 1–5 hook strength score.
 * Falls back to 3 (medium) when the value is absent or unrecognised.
 */
function deriveHookStrength(shot: D1Shot): number {
  const map: Record<string, number> = {
    low: 2,
    medium: 3,
    high: 4,
    very_high: 5,
  };
  return map[shot.render_complexity ?? ""] ?? 3;
}

/**
 * Extracts RAG example payloads from a D1Record.
 *
 * Adaptation notes vs. the spec:
 * - `D1AdaptationEntry` uses `id` (not `cut_id`) and `output_cuts: string[]`.
 *   We look up the adaptation entry whose `output_cuts` array contains the
 *   shot's `cut_id`, rather than matching on `cut_id` directly.
 * - Falls back to `"visualize"` when no matching entry is found.
 */
export function extractExamplesFromD1(
  d1: D1Record,
  apiKey?: string
): ExamplePayload[] {
  return d1.shots
    .filter((shot) => !!shot.hook_type && shot.dialogue.trim() !== "")
    .map((shot) => {
      const adaptationEntry: D1AdaptationEntry | undefined =
        d1.adaptation_log?.find((e: D1AdaptationEntry) =>
          e.output_cuts.includes(shot.cut_id)
        );

      return {
        genre: d1.meta.genre,
        structure_slot: shot.hook_type as string,
        adaptation_action: adaptationEntry?.action ?? "visualize",
        scene_summary: shot.emotion ?? "",
        key_line: shot.dialogue ?? "",
        transition_note: shot.transition ?? "",
        hook_strength: deriveHookStrength(shot),
        shot_type: shot.shot_type ?? "",
        angle: shot.angle ?? "",
        movement: shot.movement ?? "",
        technique: (shot.technique ?? []).join(", "),
        key_pose: shot.key_pose ?? "",
        sound: shot.sound ?? "",
        color_hex: shot.color_hex ?? "",
        ...(apiKey ? { custom_api_key: apiKey } : {}),
      };
    });
}

/**
 * Sends a single example payload to the Next.js proxy route which forwards
 * it to the backend RAG store.
 */
export async function approveExample(payload: ExamplePayload): Promise<void> {
  const res = await fetch("/api/examples", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`Failed to store example: ${res.status}`);
}
