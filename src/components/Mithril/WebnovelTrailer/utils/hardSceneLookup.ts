/**
 * Hard-scene lookup (#971). An assessment is keyed by the SHA-256 of the exact text the video
 * model receives, so the UI finds it by hashing the clip's current effective prompt. Staleness
 * is then a plain miss, not a write. `normalize` / `textHash` mirror `app/core/hard_scene.py`;
 * `mithril-backend/tests/fixtures/hard_scene_effective_prompt.json` holds the two together.
 */

import type { HardSceneCode, HardSceneEntry, HardSceneWithheldReason } from "../../services/firestore/types";
import type { WebnovelTrailerFrame } from "../types";
import { getEffectivePromptValue, type VariantKey } from "./effectivePrompt";

/** NFC, CRLF/CR to LF, trimmed. */
export function normalize(text: string): string {
  return text.normalize("NFC").replace(/\r\n?/g, "\n").trim();
}

/** SHA-256 hex of the normalized text. Detects change; not a security control. */
export async function textHash(text: string): Promise<string> {
  const bytes = new TextEncoder().encode(normalize(text));
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

export type HardSceneState =
  | { state: "assessed"; level: 0 | 1 | 2; codes: HardSceneCode[]; evidence: HardSceneEntry["evidence"] }
  | { state: "withheld"; reason: HardSceneWithheldReason; reviewReasons: string[] }
  | { state: "stale" }
  | { state: "none" };

/**
 * What to show for one clip: hash the text the video model would receive for the selected
 * variant and look it up. An assessment that holds no key for that text is `stale` (the prompt
 * changed since the check); no assessment at all is `none`.
 */
export async function resolveHardScene(
  frame: WebnovelTrailerFrame,
  provider: string,
  variant: VariantKey,
): Promise<HardSceneState> {
  const hardScene = frame.directionAnalysis?.hardScene;
  if (!hardScene?.byText) return { state: "none" };
  const entry = hardScene.byText[await textHash(getEffectivePromptValue(frame, provider, variant))];
  if (!entry) return { state: "stale" };
  if (entry.status === "assessed" && entry.level !== null) {
    return { state: "assessed", level: entry.level, codes: entry.codes, evidence: entry.evidence };
  }
  return { state: "withheld", reason: entry.withheldReason ?? "invalid_response", reviewReasons: entry.reviewReasons ?? [] };
}
