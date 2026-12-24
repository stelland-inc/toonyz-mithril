/**
 * Stage 4A: the questions of Step 4 about where people and doors are, where the direction and the scene blocking tell it
 * differently (backend `rc4_position_review`). Types, the words for each value, and the two calls.
 */
import { interpolate, type TranslationKey } from "@/lib/i18n";

type Translate = (key: TranslationKey) => string;

export type PositionKind = "in_picture" | "screen_side" | "depth" | "present" | "place" | "posture" | "door";
export interface PositionPlace {
  zone: string | null;
  doorway: string | null;
  label: string;
}
export type PositionValue = string | PositionPlace;
export type PositionTarget = "staging" | "direction";
export type PositionChoice = "value" | "words" | "both_fit" | "later";
export type PositionSource = "direction" | "staging" | "before" | "after";
export type PositionState = "open" | "postponed" | "outdated" | "waiting" | "settled";

export interface PositionOption {
  id: string;
  value: PositionValue;
  from: PositionSource[];
  targets: PositionTarget[];
}
export interface PositionDecision {
  decisionId: string;
  choice: PositionChoice;
  value: PositionValue | null;
  words: string;
  target: PositionTarget | null;
}
export interface PositionQuestion {
  id: string;
  basis: string;
  sceneId: string;
  shotId: string;
  when: "start" | "end";
  what: PositionKind;
  who: string;
  /** A door's own name; empty for a person, whom the page names. */
  label: string;
  moments: Array<{ shotId: string; when: "start" | "end" }>;
  direction: { value: PositionValue | null; words: string[] };
  staging: { value: PositionValue | null };
  nearby: Array<{ at: "before" | "after"; shotId: string; when: "start" | "end"; value: PositionValue | null; said?: PositionValue | null }>;
  /** The side that stands alone against what both have just before and after: a sign where to look, never who is right. */
  outOfLine?: PositionTarget | null;
  /** The first question of those that may have the same cause; its own ID when it is asked alone. */
  group?: string;
  script: Array<{ beatId: string; text: string; names: boolean }>;
  options: PositionOption[];
  choices: PositionValue[];
  state: PositionState;
  holds: boolean;
  decision: PositionDecision | null;
}
/** What both sides speak of and nobody could decide. It holds nothing. */
export interface PositionUnchecked {
  what: PositionKind;
  why: "near" | "name" | "passing" | "outside" | "when_seen" | "no_field" | "moving" | "own_words" | "told_twice" | "which_door" | "half_told" | "set_aside";
  name: string;
  who: string[];
  label: string;
  said: string | null;
  staging: string | null;
  shots: string[];
}
export interface PositionReview {
  directionDigest: string | null;
  questions: PositionQuestion[];
  unchecked?: PositionUnchecked[];
  notes: Array<{ shotId: string; who: string | null; text: string }>;
  compared: string[];
  notCompared: string[];
  /** Those of them where a difference may be hidden: told and staged, but no longer comparable. They hold the approval too. */
  unsure: string[];
  /** How many causes: questions that go together count once. */
  holding: number;
}

/** The questions in their order, those of one group together. */
export function questionGroups(questions: PositionQuestion[]): PositionQuestion[][] {
  const groups = new Map<string, PositionQuestion[]>();
  for (const q of questions) groups.set(q.group ?? q.id, [...(groups.get(q.group ?? q.id) ?? []), q]);
  return [...groups.values()];
}

/** The answer that one side is right, for one question; null where that side has no value of its own. */
export function sideAnswer(question: PositionQuestion, side: PositionTarget): PositionAnswer | null {
  const option = question.options.find((o) => o.from.includes(side));
  const target = side === "direction" ? "staging" : "direction";
  return option && option.targets.includes(target) ? { choice: "value", value: option.value, target } : null;
}

const UNCHECKED_KEYS: Record<Exclude<PositionUnchecked["why"], "near" | "name" | "own_words" | "told_twice">, TranslationKey> = {
  passing: "rc4_positions_unchecked_passing",
  outside: "rc4_positions_unchecked_outside",
  when_seen: "rc4_positions_unchecked_when_seen",
  no_field: "rc4_positions_unchecked_threshold",
  moving: "rc4_positions_unchecked_doorway_moving",
  which_door: "rc4_positions_unchecked_which_door",
  half_told: "rc4_positions_unchecked_half_told",
  set_aside: "rc4_positions_unchecked_set_aside",
};

/** One line of the "not checked" list, in the page's words. */
export function uncheckedText(t: Translate, item: PositionUnchecked, nameOf: (id: string) => string): string {
  if (item.why === "name") return interpolate(t(item.what === "door" ? "rc4_positions_unchecked_door" : "rc4_positions_unchecked_place"), { name: item.name });
  const who = item.what === "door" ? item.label : item.who.map(nameOf).join(", ");
  if (item.why === "near") return interpolate(t("rc4_positions_unchecked_near"), { who, said: positionText(t, item.what, item.said), staging: positionText(t, item.what, item.staging) });
  if (item.why === "moving" && item.what === "door") return interpolate(t("rc4_positions_unchecked_moving"), { who, staging: positionText(t, "door", item.staging) });
  if (item.why === "own_words") return interpolate(t("rc4_positions_unchecked_words"), { who, said: item.said ?? "", staging: positionText(t, item.what, item.staging) });
  if (item.why === "told_twice") return interpolate(t("rc4_positions_unchecked_twice"), { who });
  return interpolate(t(UNCHECKED_KEYS[item.why]), { who });
}

export const QUESTION_KEYS: Record<PositionKind, TranslationKey> = {
  in_picture: "rc4_positions_ask_in_picture",
  screen_side: "rc4_positions_ask_side",
  depth: "rc4_positions_ask_depth",
  present: "rc4_positions_ask_present",
  place: "rc4_positions_ask_place",
  posture: "rc4_positions_ask_posture",
  door: "rc4_positions_ask_door",
};

const VALUE_KEYS: Record<Exclude<PositionKind, "place">, Record<string, TranslationKey>> = {
  in_picture: { yes: "rc4_positions_seen_yes", later: "rc4_positions_seen_later", no: "rc4_positions_seen_no" },
  screen_side: { left: "rc4_positions_side_left", center: "rc4_positions_side_center", right: "rc4_positions_side_right" },
  depth: { fore: "rc4_positions_depth_fore", mid: "rc4_positions_depth_mid", back: "rc4_positions_depth_back" },
  present: { yes: "rc4_positions_present_yes", no: "rc4_positions_present_no" },
  posture: {
    standing: "rc4_positions_posture_standing",
    sitting: "rc4_positions_posture_sitting",
    kneeling: "rc4_positions_posture_kneeling",
    lying: "rc4_positions_posture_lying",
    fallen: "rc4_positions_posture_fallen",
  },
  door: { open: "rc4_positions_door_open", ajar: "rc4_positions_door_ajar", closed: "rc4_positions_door_closed", moving: "rc4_positions_door_moving" },
};

/** A value in the page's words; a word the page does not know is shown as it was written. */
export function positionText(t: Translate, what: PositionKind, value: PositionValue | null): string {
  if (value === null || value === "") return t("rc4_positions_not_said");
  if (typeof value === "object") return value.doorway ? interpolate(t("rc4_positions_in_doorway"), { door: value.label }) : value.label;
  const key = what === "place" ? undefined : VALUE_KEYS[what]?.[value];
  return key ? t(key) : value;
}

export const sameValue = (a: PositionValue | null, b: PositionValue | null): boolean =>
  a !== null && b !== null && typeof a === "object" && typeof b === "object"
    ? a.zone === b.zone && a.doorway === b.doorway && a.label === b.label
    : a === b;

/** What can be recorded there and nobody told yet: the list behind "something else". */
export function otherChoices(question: PositionQuestion): PositionValue[] {
  return question.choices.filter((value) => !question.options.some((option) => sameValue(option.value, value)));
}

export interface PositionIds {
  projectId: string;
  runId: string;
  directionId: string;
}
export interface PositionAnswer {
  choice: PositionChoice;
  value?: PositionValue | null;
  words?: string;
  target?: PositionTarget | null;
}

export class PositionReviewRefused extends Error {
  constructor(
    readonly status: number,
    readonly code: string | undefined
  ) {
    super(code ?? String(status));
  }
}

const CHANGED = new Set(["direction_changed", "question_changed", "decision_changed"]);

/** Whether the answer was refused because the page was showing something older. */
export const isPositionChanged = (error: unknown): boolean =>
  error instanceof PositionReviewRefused && error.code !== undefined && CHANGED.has(error.code);

export function positionRefusalKey(error: unknown): TranslationKey {
  if (error instanceof PositionReviewRefused) {
    if (error.status === 403) return "rc3_state_review_refused_owner";
    if (isPositionChanged(error)) return "rc4_positions_refused_changed";
  }
  return "rc3_state_review_refused_other";
}

async function post(path: string, body: object): Promise<PositionReview> {
  const response = await fetch(`/api/rc3-approvals/direction/position-review${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = (await response.json().catch(() => ({}))) as Record<string, unknown>;
  if (!response.ok) throw new PositionReviewRefused(response.status, data.code as string | undefined);
  return data as unknown as PositionReview;
}

export const readPositionReview = (ids: PositionIds) => post("", ids);

export const answerPosition = (ids: PositionIds, digest: string, question: PositionQuestion, answer: PositionAnswer) =>
  post("/decision", {
    ...ids,
    directionDigest: digest,
    questionId: question.id,
    basis: question.basis,
    supersedes: question.decision?.decisionId ?? null,
    ...answer,
  });
