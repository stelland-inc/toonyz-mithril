/**
 * Production overhaul 12-18: the optional video-length suggestion (backend `app/core/rc3_duration_advice.py`, routes
 * `/rc3-duration-advice`). Advice only: it never blocks a step and never changes the length unless the producer presses
 * "Use …". The server decides whether to show it (`show`), so a dismissed suggestion stays hidden on every page.
 */
import { interpolate, type TranslationKey } from "@/lib/i18n";

export interface DurationAdviceReason {
  key: string;
  /** The server's own English sentence; shown only for a reason this page has no words for. */
  text: string;
  values: Record<string, string | number>;
}

export interface DurationAdvice {
  suggestedLowSec: number;
  suggestedHighSec: number;
  recommendedSec: number;
  targetSec: number;
  needSec: number;
  reasons: DurationAdviceReason[];
  basis: "estimate" | "direction";
  confidence: "high" | "medium" | "low";
}

export interface DurationAdviceDecision {
  suggested: Pick<DurationAdvice, "suggestedLowSec" | "suggestedHighSec" | "recommendedSec" | "basis" | "confidence"> | null;
  dismissedAt?: string;
  acceptedAt?: string;
  fromSec: number | null;
  toSec: number | null;
}

export interface DurationAdviceView {
  targetSec: number | null;
  advice: DurationAdvice | null;
  show: boolean;
  decision: DurationAdviceDecision | null;
}

export type RedoStep = "direction" | "storyboard" | "video";

/** What the note shows: nothing, the suggestion, or the outcome of the producer's choice on this page. */
export type DurationNoteState =
  | { phase: "hidden" }
  | { phase: "shown"; advice: DurationAdvice }
  | { phase: "accepted"; sec: number; redo: RedoStep[] }
  | { phase: "kept"; sec: number };

/** The choice made on this page wins over the read it was made from. */
export type DurationNoteChoice = { kind: "accepted"; sec: number; redo: RedoStep[] } | { kind: "kept"; sec: number } | null;

export function noteState(view: DurationAdviceView | null, choice: DurationNoteChoice): DurationNoteState {
  if (choice?.kind === "accepted") return { phase: "accepted", sec: choice.sec, redo: choice.redo };
  if (choice?.kind === "kept") return { phase: "kept", sec: choice.sec };
  if (!view || !view.show || !view.advice) return { phase: "hidden" };
  return { phase: "shown", advice: view.advice };
}

const REASON_KEYS: Record<string, TranslationKey> = {
  lines: "rc3_duration_advice_reason_lines",
  moments: "rc3_duration_advice_reason_moments",
  scenes: "rc3_duration_advice_reason_scenes",
  shots: "rc3_duration_advice_reason_shots",
  direction_agrees: "rc3_duration_advice_reason_direction_agrees",
  direction_differs: "rc3_duration_advice_reason_direction_differs",
  over_max: "rc3_duration_advice_reason_over_max",
};

const REDO_KEYS: Record<RedoStep, TranslationKey> = {
  direction: "rc3_duration_advice_redo_direction",
  storyboard: "rc3_duration_advice_redo_storyboard",
  video: "rc3_duration_advice_redo_video",
};

export function reasonText(t: (key: TranslationKey) => string, reason: DurationAdviceReason): string {
  const key = REASON_KEYS[reason.key];
  return key ? interpolate(t(key), reason.values) : reason.text;
}

export function redoText(t: (key: TranslationKey) => string, redo: RedoStep[]): string {
  return redo.map((step) => t(REDO_KEYS[step])).join(", ");
}

async function call<T>(url: string, body?: unknown): Promise<T> {
  const response = await fetch(url, body === undefined ? undefined : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error((data as { error?: string }).error || `Request failed (${response.status})`);
  return data as T;
}

export interface DurationAdviceIds {
  projectId: string;
  runId: string;
  directionId?: string | null;
}

export function fetchDurationAdvice({ projectId, runId, directionId }: DurationAdviceIds): Promise<DurationAdviceView> {
  const query = new URLSearchParams({ projectId, runId });
  if (directionId) query.set("directionId", directionId);
  return call<DurationAdviceView>(`/api/rc3-duration-advice?${query}`);
}

export function acceptDurationAdvice(ids: DurationAdviceIds, toSec: number): Promise<{ targetSec: number; redo: RedoStep[] }> {
  return call("/api/rc3-duration-advice/accept", { ...ids, directionId: ids.directionId ?? null, toSec });
}

export function dismissDurationAdvice(ids: DurationAdviceIds): Promise<{ targetSec: number }> {
  return call("/api/rc3-duration-advice/dismiss", { ...ids, directionId: ids.directionId ?? null });
}
