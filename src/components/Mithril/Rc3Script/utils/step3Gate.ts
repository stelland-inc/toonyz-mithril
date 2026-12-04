import type { Translate, TranslationKey } from '@/lib/i18n';

/**
 * E-04b (S3-110): the character approval check before Direction. Pure helpers, no React, no fetch.
 *
 * The backend runs the check only while its switch (`rc3_step3_planning_enabled`) is on. When it stops a start it
 * answers 409 `step3_not_ready` with `step3`: the characters that are not approved yet, by script ID (the page words
 * them in the story's own names). When a start goes ahead with only extras or groups not approved, the answer carries
 * `step3Gate` with those. With the switch off neither ever arrives, so nothing here is ever shown.
 */

export const STEP3_NOT_READY = 'step3_not_ready';
export const STEP3_OVERRIDE_FORBIDDEN = 'step3_override_forbidden';
export const STEP3_OVERRIDE_REASON = 'step3_override_reason';
export const STEP3_OVERRIDE_MANUAL_ONLY = 'step3_override_manual_only';
/** The script changed between the check and the start (the direction made was never started). */
export const STEP3_SCRIPT_CHANGED = 'step3_script_changed';

/** As the backend's `rc3_step3_gate`: at least 10 characters, at most 1,000, after trimming. */
export const STEP3_LEAST_REASON = 10;
export const STEP3_MOST_REASON = 1000;

export interface Rc3Step3Person {
  /** The script IDs the person is named by. */
  ids: string[];
  role: string | null;
}

export interface Rc3Step3Gate {
  status: 'READY' | 'WARN' | 'STOP';
  required: Rc3Step3Person[];
  optional: Rc3Step3Person[];
  /** The character records could not be checked at all. */
  failed: boolean;
}

const STATUSES = ['READY', 'WARN', 'STOP'];
const SCRIPT_ID = /^[A-Za-z][A-Za-z0-9_]{0,79}$/;

function people(value: unknown): Rc3Step3Person[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    if (!item || typeof item !== 'object') return [];
    const { ids, role } = item as { ids?: unknown; role?: unknown };
    const kept = Array.isArray(ids) ? ids.filter((id): id is string => typeof id === 'string' && SCRIPT_ID.test(id)) : [];
    return kept.length > 0 ? [{ ids: kept, role: typeof role === 'string' ? role : null }] : [];
  });
}

/** The check's answer as the page uses it, or null for anything that is not one. */
export function parseStep3Gate(value: unknown): Rc3Step3Gate | null {
  if (!value || typeof value !== 'object') return null;
  const { status, required, optional, failed } = value as Record<string, unknown>;
  if (typeof status !== 'string' || !STATUSES.includes(status)) return null;
  return {
    status: status as Rc3Step3Gate['status'],
    required: people(required),
    optional: people(optional),
    failed: failed === true,
  };
}

/** Each person's name in the story's words (the first of their IDs the story names), once each, in order. */
export function step3Names(items: Rc3Step3Person[], nameOf: (id: string) => string): string[] {
  const names: string[] = [];
  for (const item of items) {
    const name = nameOf(item.ids[0]);
    if (!names.includes(name)) names.push(name);
  }
  return names;
}

/** Every script ID of the people the check stopped on: what a start with a reason names. */
export function step3OverrideIds(gate: Rc3Step3Gate): string[] {
  return [...new Set(gate.required.flatMap((item) => item.ids))].sort();
}

/** Whether a typed reason may be sent. */
export function step3ReasonOk(reason: string): boolean {
  const length = reason.trim().length;
  return length >= STEP3_LEAST_REASON && length <= STEP3_MOST_REASON;
}

const REFUSAL_KEYS: Record<string, TranslationKey> = {
  [STEP3_OVERRIDE_FORBIDDEN]: 'rc3_step3_gate_override_forbidden',
  [STEP3_OVERRIDE_REASON]: 'rc3_step3_gate_reason_invalid',
  [STEP3_NOT_READY]: 'rc3_step3_gate_title',
  [STEP3_SCRIPT_CHANGED]: 'rc3_step3_gate_script_changed',
};

/** The page's own words for a refusal of the check, or null for any other code. */
export function step3RefusalText(code: string | null | undefined, t: Translate): string | null {
  return code && REFUSAL_KEYS[code] ? t(REFUSAL_KEYS[code]) : null;
}

/**
 * E-04c (E04B-D3): what the server copied onto a direction of what the character check said when it started
 * (`step3Gate`), written only while the check's switch is on. The page marks the direction only when a stop was
 * overridden with a reason; the reason is the person's own text, shown as plain text.
 */
export interface Rc3Step3DirectionMark {
  /** The script IDs the stop listed. */
  ids: string[];
  reason: string;
}

/** The override a direction was started with, or null when there was none (or the copy is not one). */
export function parseStep3DirectionMark(value: unknown): Rc3Step3DirectionMark | null {
  if (!value || typeof value !== 'object') return null;
  const { status, override } = value as { status?: unknown; override?: unknown };
  if (status !== 'STOP' || !override || typeof override !== 'object') return null;
  const { ids, reason } = override as { ids?: unknown; reason?: unknown };
  if (typeof reason !== 'string' || reason.trim().length === 0) return null;
  const kept = Array.isArray(ids) ? ids.filter((id): id is string => typeof id === 'string' && SCRIPT_ID.test(id)) : [];
  return { ids: [...new Set(kept)], reason: reason.trim() };
}

/**
 * E-04c (E04B-D1 b, AC-R4): whether a storyboard was made from the same approved characters as its direction
 * (`step3Planning.directionPackage`, written by the storyboard job while the switch is on). The page marks only
 * `changed`; `current` and `unknown` show nothing.
 */
export interface Rc3Step3PackageMark {
  /** The script IDs of the characters that changed, when known. */
  ids: string[];
}

/** The change a storyboard records against its direction, or null when it records none (or it is not one). */
export function parseStep3PackageMark(storyboardPlanning: unknown): Rc3Step3PackageMark | null {
  if (!storyboardPlanning || typeof storyboardPlanning !== 'object') return null;
  const found = (storyboardPlanning as { directionPackage?: unknown }).directionPackage;
  if (!found || typeof found !== 'object') return null;
  const { status, ids } = found as { status?: unknown; ids?: unknown };
  if (status !== 'changed') return null;
  const kept = Array.isArray(ids) ? ids.filter((id): id is string => typeof id === 'string' && SCRIPT_ID.test(id)) : [];
  return { ids: [...new Set(kept)] };
}

/** Each name once, in the story's words, for a list of script IDs (two IDs of one person read as one name). */
export function step3NamesOfIds(ids: string[], nameOf: (id: string) => string): string[] {
  return step3Names(
    ids.map((id) => ({ ids: [id], role: null })),
    nameOf
  );
}
