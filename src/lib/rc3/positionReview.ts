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
  /** What the page calls it, where its description is long or the story has a name for it. */
  shown?: string;
  /** `shown` is the story's own name, not the first words of the description. */
  named?: boolean;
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
  /** The direction has them out of the picture at the end of the shot, not out of the scene, and tells no place. */
  outOfSight?: boolean;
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
  why: "near" | "name" | "passing" | "outside" | "when_seen" | "no_field" | "moving" | "own_words" | "told_twice" | "which_door" | "half_told" | "out_of_sight" | "set_aside";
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
  /** Stage 4B, only while it is on: how many decisions of each scene wait for its blocking, and the latest scene made again. */
  restage?: {
    waiting: Record<string, number>;
    /** Stage 4C, only while it is on: the decisions that wait for the direction's own words. */
    waitingWords?: Record<string, number>;
    /** Stage 4D: scenes whose decision no shot could tell, so that the scene is to be divided into shots again. */
    splitScenes?: string[];
    /** Of those, what else was answered about the scene: it ends with the shots it is about. */
    leftBehind?: Record<string, LeftBehind[]>;
    latest: SceneRestaging | null;
  };
}

/** What is made again: the blocking of a scene, or the words of the direction (stage 4C). Stage 4D, two steps: a scene divided into shots
 *  again, and the blocking of those shots. */
export type RestagePart = "staging" | "direction" | "split" | "split_staging";
/** One shot of a scene that was divided again; `sameAs`: the earlier (or new) shot with the very same words. */
export interface SplitShot {
  shotId: string;
  sameAs: string | null;
  /** The script lines the shot tells. */
  lines: string[];
  purpose: string;
  entry_state: string;
  exit_state: string;
  composition: string;
  focus: string;
  camera_movement: string;
  audio_intent: string;
  acting: Array<{ who: string; instruction: string }>;
}
/** An answer about a shot that is gone once its scene is divided again. */
export interface LeftBehind {
  questionId: string;
  shotId: string;
  when: "start" | "end";
  what: PositionKind;
  who: string;
  label: string;
  value: PositionValue | null;
  words: string;
}
/** One text of a shot, written again. */
export interface RewrittenText {
  shotId: string;
  field: "entry_state" | "exit_state" | "composition" | "focus" | "camera_movement" | "audio_intent" | "acting";
  who: string | null;
  before: string;
  after: string;
}

export type RestagingStatus = "running" | "ready" | "unmet" | "failed" | "outdated" | "approved" | "rejected" | "undone";
export interface RestagedCorrection {
  questionId: string;
  /** `read`: recorded as chosen beside new words, which the person is to read (`sentences`); code does not vouch for them. */
  result: "met" | "unmet" | "unsure" | "own_words" | "read";
  /** Done, as the end of an action that goes on in the first picture: what is there at that moment is still the earlier value. */
  underWay?: boolean;
  /** Stage 4C: the blocking still has another value and follows as its own step. */
  stagingNext?: boolean;
  /** Stage 4D: the new shots that tell it. */
  toldIn?: Array<{ shotId: string; when: "start" | "end" }>;
  sentences?: Array<{ shotId: string; field: RewrittenText["field"]; who: string | null; text: string }>;
  shotId: string;
  when: "start" | "end";
  what: PositionKind;
  who: string;
  label: string;
  words: string;
  value: PositionValue | null;
  before: PositionValue | null;
  now: PositionValue | null;
}
export interface SceneRestaging {
  id: string;
  sceneId: string;
  part?: RestagePart;
  status: RestagingStatus;
  why: string | null;
  startedAt: string;
  costUsd: number | null;
  /** It cost nothing for certain; otherwise, without `costUsd`, nobody knows. */
  free: boolean;
  /** Approved, and nothing changed since: the scene can be put back as it was. */
  undo: boolean;
  /** Stage 4D: the new shots were looked at or their blocking came to nothing; the blocking may be asked for. */
  stage?: boolean;
  result: {
    corrections: RestagedCorrection[];
    othersIn: string[];
    alsoChanged: Array<{ shotId: string; when: "start" | "end"; what: PositionKind; who: string; label: string; before: PositionValue | null; after: PositionValue | null }>;
    /** What the people decided about carry that is otherwise afterwards; `thing` is the staging's own words for it. */
    things: Array<{ who: string; thing: string; shots: string[] }>;
    rewritten: string[];
    newQuestions: Array<{ shotId: string; when: "start" | "end"; what: PositionKind; who: string; label: string }>;
    newItems: unknown[];
    scenes: string[];
    texts?: RewrittenText[];
    shotsBefore?: SplitShot[];
    shotsNow?: SplitShot[];
    leftBehind?: LeftBehind[];
    /** Shots of other scenes that are the same, but whose pictures are planned from the shots that are gone. */
    drawnAfter?: string[];
    /** Sentences that came or went and are not surely about what was decided alone. */
    alsoSaid?: Array<{ shotId: string; field: RewrittenText["field"]; sentence: string; gone: boolean }>;
  } | null;
}
export interface RestagePreview {
  sceneId: string;
  part?: RestagePart;
  basis: Record<string, unknown>;
  shots: string[];
  decisions: number;
  scenesAfter: string[];
  estimateUsd: number;
  maxUsd: number;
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
  out_of_sight: "rc4_positions_unchecked_out_of_sight",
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
  return interpolate(t(UNCHECKED_KEYS[item.why]), { who, staging: item.staging ?? "" });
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
  if (typeof value === "object") return value.doorway ? interpolate(t("rc4_positions_in_doorway"), { door: value.label }) : (value.shown ?? value.label);
  const key = what === "place" ? undefined : VALUE_KEYS[what]?.[value];
  return key ? t(key) : value;
}

/** The whole description of a place that is shown by its first words only. */
export const wholePlace = (value: PositionValue | null): string | undefined =>
  value !== null && typeof value === "object" && value.shown && !value.named ? value.label : undefined;

/** A value where nothing beside it tells the whole description: first words alone may leave open which spot it is. */
export const fullText = (t: Translate, what: PositionKind, value: PositionValue | null): string => wholePlace(value) ?? positionText(t, what, value);

/** What the direction says, in the page's words. */
export const directionText = (t: Translate, question: PositionQuestion): string =>
  question.outOfSight ? t("rc4_positions_out_of_sight") : positionText(t, question.what, question.direction.value);

/** Which part may be corrected for a place or state nobody told yet. */
export const otherTargets = (question: PositionQuestion): PositionTarget[] => (question.outOfSight ? ["staging", "direction"] : ["direction"]);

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

async function call<T>(path: string, body: object): Promise<T> {
  const response = await fetch(`/api/rc3-approvals/direction/${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = (await response.json().catch(() => ({}))) as Record<string, unknown>;
  if (!response.ok) throw new PositionReviewRefused(response.status, data.code as string | undefined);
  return data as unknown as T;
}
const post = (path: string, body: object) => call<PositionReview>(`position-review${path}`, body);

/** Stage 4B. The preview is free; the start is one paid call, which the page's own dialog asks about first (`paidActions`). */
export const previewRestage = (ids: PositionIds, sceneId: string, part: RestagePart = "staging") =>
  call<RestagePreview>("scene-restaging/preview", { ...ids, sceneId, part });
export const startRestage = (ids: PositionIds, shown: RestagePreview) =>
  call<PositionReview>("scene-restaging/start", { ...ids, sceneId: shown.sceneId, part: shown.part ?? "staging", basis: shown.basis, maxUsd: shown.maxUsd, estimateUsd: shown.estimateUsd });
export const decideRestage = (ids: PositionIds, restagingId: string, action: "approve" | "reject" | "undo") =>
  call<PositionReview>("scene-restaging/decision", { ...ids, restagingId, action });

const REFUSED: Record<string, TranslationKey> = {
  changed: "rc4_restage_refused_changed",
  price_changed: "rc4_restage_refused_changed",
  nothing_to_correct: "rc4_restage_refused_changed",
  already_running: "rc4_restage_refused_running",
  undecided: "rc4_restage_refused_undecided",
  queue_failed: "rc4_restage_why_not_started",
  direction_replaced: "rc4_restage_refused_replaced",
  no_credits: "paid_low_balance",
  balance_too_low: "paid_low_balance",
};
/** Only the whole direction made again helps. */
const WHOLE = new Set([
  "no_request", "no_price", "not_v4", "rerun_required", "state_mismatch", "inputs_changed", "derived_mismatch", "derived_unavailable",
  "inherits_other", "script_changed",
]);

export function restageRefusalKey(error: unknown): TranslationKey {
  if (error instanceof PositionReviewRefused) {
    if (error.status === 403) return "rc3_state_review_refused_owner";
    if (error.status < 500 && error.code && WHOLE.has(error.code)) return "rc4_restage_refused_whole";
    if (error.code && REFUSED[error.code]) return REFUSED[error.code];
  }
  return "rc4_restage_refused_other";
}

const WHY: Record<string, TranslationKey> = {
  not_as_chosen: "rc4_restage_why_not_as_chosen",
  others_changed: "rc4_restage_why_others",
  impossible_state: "rc4_restage_why_impossible",
  no_reply: "rc4_restage_why_unusable",
  not_usable: "rc4_restage_why_unusable",
  too_slow: "rc4_restage_why_unusable",
  changed: "rc4_restage_why_changed",
  queue_failed: "rc4_restage_why_not_started",
  direction_replaced: "rc4_restage_refused_replaced",
};
/** The same for the direction's words, where it is not the same. */
const WHY_WORDS: Record<string, TranslationKey> = {
  others_changed: "rc4_rewrite_why_others",
  needs_split: "rc4_rewrite_why_needs_split",
  check_failed: "rc4_rewrite_why_check_failed",
  fact_conflict: "rc4_rewrite_why_fact_conflict",
};
/** The same for a scene that was divided again. */
const WHY_SPLIT: Record<string, TranslationKey> = {
  not_as_chosen: "rc4_split_why_not_as_chosen",
  needs_script: "rc4_split_why_needs_script",
  check_failed: "rc4_split_why_check_failed",
  fact_conflict: "rc4_split_why_fact_conflict",
};
/** Why what was made again is not used, in the page's words. */
export const restageWhyKey = (why: string | null, part: RestagePart = "staging"): TranslationKey =>
  (part === "direction" && why && WHY_WORDS[why]) ||
  ((part === "split" || part === "split_staging") && why && WHY_SPLIT[why]) ||
  (why && (WHY[why] ?? (WHOLE.has(why) ? "rc4_restage_refused_whole" : undefined))) || "rc4_restage_why_other";

export const readPositionReview = (ids: PositionIds) => post("", ids);

/** A place as the server keeps it, without what only this page shows. */
const asKept = ({ zone, doorway, label }: PositionPlace): PositionPlace => ({ zone, doorway, label });

export const answerPosition = (ids: PositionIds, digest: string, question: PositionQuestion, answer: PositionAnswer) =>
  post("/decision", {
    ...ids,
    directionDigest: digest,
    questionId: question.id,
    basis: question.basis,
    supersedes: question.decision?.decisionId ?? null,
    ...answer,
    ...(answer.value && typeof answer.value === "object" ? { value: asKept(answer.value) } : {}),
  });
