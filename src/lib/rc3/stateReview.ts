/**
 * RC4 E4a (owner decisions U-E4-1 to U-E4-9, 2026-11-18): the owner's continuity review of a v4 direction, as the
 * StagingPanel shows it. Pure helpers plus the one call to the answer route. Every sentence is plain language (no rule
 * codes): the codes and the engine's own message stay under "Details".
 */
import type { TranslationKey } from "@/lib/i18n";
import type {
  Rc3StateAnswerKind,
  Rc3StateReviewItem,
  Rc3StateValidation,
} from "@/components/Mithril/services/firestore/types";
import type { Rc3ServerConfig } from "./useRc3Config";

type Review = Rc3ServerConfig["stateReview"];

/** The order the answers are offered in. */
const ANSWER_ORDER: Rc3StateAnswerKind[] = ["keep_inherited", "accept_staged", "restage"];

export const ANSWER_KEYS: Record<Rc3StateAnswerKind, TranslationKey> = {
  keep_inherited: "rc3_state_review_answer_keep",
  accept_staged: "rc3_state_review_answer_accept",
  restage: "rc3_state_review_answer_restage",
};

/**
 * One line under each choice saying what it does (E4a polish). "Keep" reads differently for an action (it is left out)
 * and for the scene's starting state (the scene starts where the last one ended).
 */
export function helpKey(answer: Rc3StateAnswerKind, item: Rc3StateReviewItem): TranslationKey {
  if (answer === "accept_staged") return "rc3_state_review_help_accept";
  if (answer === "restage") return "rc3_state_review_help_restage";
  return item.kind === "event" ? "rc3_state_review_help_keep_event" : "rc3_state_review_help_keep_start";
}

/** A shot as people say it: `S02_SH005` or `SH005` becomes `5`; anything else stays as it is. */
export function shotLabel(shot: string): string {
  const match = /(?:^|_)SH0*(\d+)$/i.exec(shot);
  return match ? match[1] : shot;
}

/** Rules whose item means the scene could not be checked: shown without answers (C-3). */
export const UNCHECKED_RULES = new Set(["ENGINE_ERROR", "ROOM_UNAVAILABLE"]);
const REPAIR_REFUSED = "REPAIR_UNSUPPORTED_CHANGE";

/**
 * The answers to show for an item (U-E4-3): the engine's own offers stored on the item (`answers`, from
 * `answerable`), with accepting dropped when this server cannot take it (`accept` off) and, as a second guard, when a
 * rule is one the server says is never accepted (`notAcceptable`). None while review answers are off here, and none
 * for an item that only says the scene could not be checked.
 */
export function offeredAnswers(item: Rc3StateReviewItem, review: Review | null | undefined): Rc3StateAnswerKind[] {
  if (!review?.enabled || isUnchecked(item)) return [];
  const blocked = new Set(review.notAcceptable ?? []);
  const offered = new Set(item.answers ?? []);
  if (!review.accept || item.rules.some((rule) => blocked.has(rule))) offered.delete("accept_staged");
  return ANSWER_ORDER.filter((answer) => offered.has(answer));
}

export function isUnchecked(item: Rc3StateReviewItem): boolean {
  return item.kind === "engine" || item.rules.some((rule) => UNCHECKED_RULES.has(rule));
}

/**
 * What a new answer supersedes (D-4): the item's latest answer as loaded when it is the owner's own, stale or not;
 * nothing for a first answer or for a note whose only answer is the engine's demotion (P4-E), which no owner made.
 */
export function supersedesFor(item: Rc3StateReviewItem): string | null {
  if (item.demoted || !item.answer) return null;
  return item.answer.answerId;
}

export interface SceneReview {
  open: Rc3StateReviewItem[];
  /** Answered "re-stage": still open on the server until the direction runs again, so not asking again. */
  restaging: Rc3StateReviewItem[];
  answered: Rc3StateReviewItem[];
  notes: Rc3StateReviewItem[];
  /** Items that only say the scene could not be checked (C-3): listed under the status, never answered. */
  uncheckedItems: Rc3StateReviewItem[];
  unchecked: boolean;
  repairRefused: boolean;
}

/** The owner answered "re-stage" and the answer still applies: the item waits for the next direction run. */
export function isRestaging(item: Rc3StateReviewItem): boolean {
  return !item.demoted && item.answer?.answer === "restage" && !item.answer.stale;
}

/**
 * A scene's items as the panel lists them: open (needs an answer), waiting for a re-stage, answered, and notes that
 * do not block (S1).
 */
export function sceneReview(validation: Rc3StateValidation): SceneReview {
  const items = validation.reviewItems ?? [];
  return {
    open: items.filter((i) => i.open && !i.demoted && !isRestaging(i) && !isUnchecked(i)),
    uncheckedItems: items.filter(isUnchecked),
    restaging: items.filter((i) => i.open && isRestaging(i)),
    answered: items.filter((i) => !i.open && !i.demoted),
    notes: items.filter((i) => Boolean(i.demoted)),
    unchecked: items.some(isUnchecked),
    repairRefused: (validation.findings ?? []).some((f) => f.rule === REPAIR_REFUSED),
  };
}

// --- wording ------------------------------------------------------------------------------------------------------

/** Rule groups (U-E4-5): one plain sentence per group; first match wins, anything else is the generic line. */
const GROUPS: [TranslationKey, string[]][] = [
  ["rc3_state_review_reach", ["NOT_REACHABLE", "CONTACT_NOT_ADJACENT", "OPENING_NOT_ADJACENT"]],
  ["rc3_state_review_holding", ["NOT_HOLDING", "HELD_BY_OTHER", "HOLDER_CONFLICT", "CARRY_INVALID", "CONTAINER_CYCLE"]],
  ["rc3_state_review_door", ["ALREADY_OPEN", "ALREADY_CLOSED", "DOOR_BLOCKED", "BLOCK_CLOSED_DOOR", "NOT_BLOCKING",
    "DOOR_PASSAGE_CLOSED"]],
  ["rc3_state_review_presence", ["ACTOR_ABSENT", "ENTER_WHILE_PRESENT"]],
  ["rc3_state_review_side", ["SIDE_CHANGE", "SIDE_CHANGE_WITHOUT_CROSSING", "REBLOCK_CROSSES_SIDE"]],
  ["rc3_state_review_source", ["CHANGE_WITHOUT_SOURCE", "OUTFIT_WITHOUT_SOURCE", "WORLD_CHANGE_WITHOUT_SOURCE",
    "REBLOCK_UNSOURCED"]],
  ["rc3_state_review_reblock", ["REBLOCK_WITHOUT_REASON", "REBLOCK_NOT_AT_CUT", "REBLOCK_NO_SETUP_CHANGE",
    "REBLOCK_REASON_NOT_ALLOWED", "REBLOCK_OUT_OF_SCOPE"]],
  ["rc3_state_review_unknown", ["UNKNOWN_ZONE", "UNKNOWN_OPENING", "UNKNOWN_ENTITY", "UNKNOWN_VERB", "ZONE_UNMAPPED",
    "OPENING_UNMAPPED"]],
  ["rc3_state_review_condition", ["PERMANENT_WITHOUT_EVIDENCE", "PHYSICAL_WITHOUT_EVIDENCE", "CONDITION_KIND_MISSING",
    "HEAL_WITHOUT_INJURY", "HEAL_TARGET_AMBIGUOUS"]],
  ["rc3_state_review_ability", ["ABILITY_WITHOUT_ID", "IDENTITY_WITHOUT_ID"]],
];
/** Starting-state changes, worded by attribute. */
const DEPARTURE_RULES = new Set(["ENTRY_DEPARTURE", "CT07", "CT23", "CT25"]);
const NEW_PROP_RULES = new Set(["NEW_PROP_IN_CONTINUOUS_ENTRY", "PROP_ID_REPLACED"]);

const ATTRIBUTE_KEYS: Record<string, TranslationKey> = {
  zone: "rc3_state_review_attr_place",
  posture: "rc3_state_review_attr_posture",
  movement: "rc3_state_review_attr_movement",
  facing: "rc3_state_review_attr_facing",
  presence: "rc3_state_review_attr_presence",
  present: "rc3_state_review_attr_presence",
  interaction: "rc3_state_review_attr_interaction",
  condition: "rc3_state_review_attr_condition",
  outfit: "rc3_state_review_attr_outfit",
  holder: "rc3_state_review_attr_holding",
  holding: "rc3_state_review_attr_holding",
  contained_in: "rc3_state_review_attr_container",
  opening: "rc3_state_review_attr_door",
};

/** Value words staging uses (C-6): postures, door positions, movement. */
export const WORD_KEYS: Record<string, TranslationKey> = {
  standing: "rc3_state_review_word_standing",
  sitting: "rc3_state_review_word_sitting",
  lying: "rc3_state_review_word_lying",
  kneeling: "rc3_state_review_word_kneeling",
  fallen: "rc3_state_review_word_fallen",
  open: "rc3_state_review_word_open",
  ajar: "rc3_state_review_word_ajar",
  closed: "rc3_state_review_word_closed",
  stationary: "rc3_state_review_word_stationary",
  walking: "rc3_state_review_word_walking",
  running: "rc3_state_review_word_running",
};

export type Translate = (key: TranslationKey) => string;
export type NameOf = (id: string | null | undefined) => string;

/** The sentence key for an item: a group, a starting-state change, a new object, or the generic line. */
export function sentenceKey(item: Rc3StateReviewItem): TranslationKey {
  if (isUnchecked(item)) return "rc3_state_review_unchecked_item";
  if (item.kind !== "event" && item.rules.some((r) => NEW_PROP_RULES.has(r))) return "rc3_state_review_new_object";
  if (item.kind === "departure" || (item.kind !== "event" && item.rules.some((r) => DEPARTURE_RULES.has(r)))) {
    return "rc3_state_review_departure";
  }
  for (const [key, rules] of GROUPS) if (item.rules.some((rule) => rules.includes(rule))) return key;
  return "rc3_state_review_generic";
}

/** The attribute's plain name, or the generic "state" word. */
export function attributeKey(attribute: string | null | undefined): TranslationKey {
  const base = String(attribute ?? "").split(":")[0];
  return ATTRIBUTE_KEYS[base] ?? "rc3_state_review_attr_state";
}

/** A stored value in plain words: names for IDs, translated words for postures and doors, never raw JSON. */
export function valueText(value: unknown, name: NameOf, t: Translate): string {
  if (value === null || value === undefined || value === "") return t("rc3_state_review_value_none");
  if (typeof value === "string") return WORD_KEYS[value] ? t(WORD_KEYS[value]) : name(value);
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) {
    const parts = value.map((v) => valueText(v, name, t)).filter((v) => v !== t("rc3_state_review_value_none"));
    return parts.length > 0 ? parts.join(", ") : t("rc3_state_review_value_none");
  }
  if (typeof value === "object") {
    const v = value as Record<string, unknown>;
    if (typeof v.text === "string") return v.text;
    if (typeof v.position === "string") return valueText(v.position, name, t);
    if (typeof v.state === "string") return valueText(v.state, name, t);
    if (typeof v.zone === "string") return name(v.zone);
    if (typeof v.prop_id === "string") return name(v.prop_id);
  }
  return t("rc3_state_review_value_other");
}

/** The values a sentence fills in: who, what, the shot, the attribute and the two values. */
export function sentenceValues(item: Rc3StateReviewItem, name: NameOf, t: Translate): Record<string, string> {
  const staged = (item.staged && typeof item.staged === "object" ? item.staged : {}) as Record<string, unknown>;
  const target = typeof staged.target === "string" ? staged.target : null;
  return {
    who: item.entity ? name(item.entity) : t("rc3_state_review_someone"),
    what: target ? name(target) : item.kind === "prop" && item.entity ? name(item.entity) : t("rc3_state_review_something"),
    shot: item.shot ?? "",
    attr: t(attributeKey(item.attribute)),
    before: valueText(item.inherited, name, t),
    now: valueText(item.kind === "event" ? null : item.staged, name, t),
  };
}

// --- the answer route -------------------------------------------------------------------------------------------

export interface StateReviewAnswer {
  projectId: string;
  runId: string;
  directionId: string;
  directionDigest: string;
  sceneId: string;
  itemId: string;
  answer: Rc3StateAnswerKind;
  reason: string;
  supersedes: string | null;
}

export interface StateReviewResult {
  sceneStatus?: string;
  changedScenes?: string[];
  newItems?: unknown[];
  staleAnswers?: unknown[];
}

export class StateReviewRefused extends Error {
  constructor(
    readonly status: number,
    readonly code: string | undefined,
    message: string
  ) {
    super(message);
  }
}

/** The refusal's plain message key (U-E4-4: the server's owner check answers a non-owner). */
export function refusalKey(error: unknown): TranslationKey {
  if (!(error instanceof StateReviewRefused)) return "rc3_state_review_refused_other";
  if (error.status === 403) return "rc3_state_review_refused_owner";
  if (error.status === 404 && error.code === "not_found") return "rc3_state_review_refused_off";
  if (error.code === "answer_not_supported") return "rc3_state_review_refused_accept";
  if (error.status === 409 || error.code === "stale" || error.code === "state_mismatch") return "rc3_state_review_refused_stale";
  return "rc3_state_review_refused_other";
}

export async function answerStateReview(body: StateReviewAnswer): Promise<StateReviewResult> {
  const response = await fetch("/api/rc3-approvals/direction/state-review", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = (await response.json().catch(() => ({}))) as Record<string, unknown>;
  if (!response.ok) {
    throw new StateReviewRefused(response.status, data.code as string | undefined, String(data.error ?? ""));
  }
  return data as StateReviewResult;
}
