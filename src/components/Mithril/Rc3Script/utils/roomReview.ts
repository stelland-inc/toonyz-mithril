/**
 * RC4 E2-3: the Room Review Panel's view model. Pure: no React, no fetch. Everything the server already decided
 * (`allowedActions`, `canDecide`, `frozen`, the checks) is shown as given, never recomputed; the checklist is checked
 * here only to guide the owner, and the server checks it again (E2-1 Q2).
 */

import type { Language } from '@/components/Types';
import { interpolate, TRANSLATIONS, type TranslationKey } from '@/lib/i18n';
import {
  RC3_BIBLE_CHECKLIST_ITEMS,
  RC3_BIBLE_FROZEN_ACTIONS,
  RC3_BIBLE_UI_ACTIONS,
  type Rc3BibleCheck,
  type Rc3BibleChecklistItem,
  type Rc3BibleDecisionBody,
  type Rc3BibleProjectRoom,
  type Rc3BibleRoomReview,
  type Rc3BibleUiAction,
} from '@/lib/rc3/rc3Bible';

/** The room a background row reviews: its live (not deprecated) binding, the first by root and room. */
export function roomForBackground(rooms: Rc3BibleProjectRoom[], backgroundId: string): Rc3BibleProjectRoom | null {
  const live = rooms.filter((r) => r.backgroundId === backgroundId && r.state !== 'deprecated');
  return live.sort((a, b) => `${a.root}/${a.roomId}`.localeCompare(`${b.root}/${b.roomId}`))[0] ?? null;
}

/** A Bible name is `{ko, en}` or a string. */
export function roomName(name: unknown, language: string): string {
  if (typeof name === 'string') return name;
  if (name && typeof name === 'object') {
    const map = name as Record<string, string>;
    return map[language] || map.en || map.ko || Object.values(map)[0] || '';
  }
  return '';
}

export interface RoomSummary {
  approved: boolean;
  activeVersion: number | null;
  pendingVersion: number | null;
  masterGroup: string | null;
  recommendation: { group: string; status: string } | null;
  frozen: boolean;
  approvedBeforeChecklist: boolean;
}

export function summarize(review: Rc3BibleRoomReview): RoomSummary {
  const room = review.room ?? ({} as Rc3BibleRoomReview['room']);
  const selection = room.masterSelection ?? {};
  const rec = selection.recommendation;
  return {
    approved: room.approval?.state === 'approved',
    activeVersion: review.currentVersion?.version ?? room.currentVersion ?? null,
    pendingVersion: review.pendingVersion?.version ?? room.pendingVersion ?? null,
    masterGroup: selection.state === 'selected' ? selection.group ?? null : null,
    recommendation: rec?.group ? { group: rec.group, status: rec.status ?? '' } : null,
    frozen: Boolean(review.frozen),
    approvedBeforeChecklist: Boolean(review.approvedBeforeChecklist),
  };
}

/** What the panel offers: the server's `allowedActions`, only to the owner, never a frozen action, never an action
 * the E2-3 UI does not have (`propose_change`, `recommend`). */
export function visibleActions(review: Rc3BibleRoomReview): Rc3BibleUiAction[] {
  if (!review.canDecide) return [];
  const allowed = new Set(review.allowedActions ?? []);
  return RC3_BIBLE_UI_ACTIONS.filter(
    (a) => allowed.has(a) && !(review.frozen && RC3_BIBLE_FROZEN_ACTIONS.includes(a))
  );
}

export const openChecks = (checks: Rc3BibleCheck[] | null | undefined) =>
  (checks ?? []).filter((c) => c.status === 'open');

export const checkStatusKey = (status: Rc3BibleCheck['status']): TranslationKey =>
  status === 'clear' ? 'rc3_bible_check_clear' : status === 'open' ? 'rc3_bible_check_open' : 'rc3_bible_check_not_computable';

// RC4 E2-4.2 (F4): the approval-check reasons by the backend's stable id (`rc3_bible_review.CHECK_REASON_KEYS`). An
// explicit map: the translation check sees every key used, and no key is ever built from what the server sent.
export const CHECK_REASON_KEYS: Readonly<Record<string, TranslationKey>> = {
  conn_none: 'rc3_bible_check_reason_conn_none',
  conn_unchecked: 'rc3_bible_check_reason_conn_unchecked',
  overlap_unknown: 'rc3_bible_check_reason_overlap_unknown',
  overlap_shape: 'rc3_bible_check_reason_overlap_shape',
  view_unchecked: 'rc3_bible_check_reason_view_unchecked',
  object_unseen: 'rc3_bible_check_reason_object_unseen',
  // RC4 E2-6 (V-5, V-6): computed once a view is approved.
  view_conflict_open: 'rc3_bible_check_reason_view_conflict_open',
  view_conflict_clear: 'rc3_bible_check_reason_view_conflict_clear',
  view_approved_unchecked: 'rc3_bible_check_reason_view_approved_unchecked',
  object_unseen_open: 'rc3_bible_check_reason_object_unseen_open',
  object_unseen_clear: 'rc3_bible_check_reason_object_unseen_clear',
  object_unseen_no_wall: 'rc3_bible_check_reason_object_unseen_no_wall',
};

const PLACEHOLDER = /\{[A-Za-z0-9_]+\}/;

/** A reason template with the check's values filled in; '' when it is missing, a value is absent or not a string or
 * finite number, or anything is left unfilled. */
function fillReason(template: string | undefined, params: unknown): string {
  if (!template) return '';
  const values: Record<string, string | number> = {};
  if (params && typeof params === 'object' && !Array.isArray(params)) {
    for (const [name, value] of Object.entries(params as Record<string, unknown>)) {
      if (typeof value === 'string' || (typeof value === 'number' && Number.isFinite(value))) values[name] = value;
    }
  }
  const text = interpolate(template, values);
  return PLACEHOLDER.test(text) || !text.trim() ? '' : text;
}

/**
 * RC4 E2-4.2: why a check could not run, in the reader's language. A language with its own row (Korean) gets the
 * translation when the backend sent a known `reasonKey` and every value its sentence needs. English, and any language
 * without its own row, gets the backend's sentence exactly as sent (D2, D8). Anything missing, unknown or left
 * unfilled falls back to the backend's sentence; only when that is empty, to the English row. Never a raw key.
 */
export function checkReason(language: Language, check: Pick<Rc3BibleCheck, 'reason' | 'reasonKey' | 'params'>): string {
  const backend = typeof check.reason === 'string' ? check.reason : '';
  const key =
    typeof check.reasonKey === 'string' && Object.prototype.hasOwnProperty.call(CHECK_REASON_KEYS, check.reasonKey)
      ? CHECK_REASON_KEYS[check.reasonKey]
      : undefined;
  if (!key) return backend;
  const row = TRANSLATIONS[key] as unknown as Partial<Record<string, string>>;
  if (language !== 'en') {
    const own = fillReason(row[language], check.params);
    if (own) return own;
  }
  return backend.trim() ? backend : fillReason(row.en, check.params);
}

const ITEM_KEYS: Record<Rc3BibleChecklistItem, TranslationKey> = {
  structure: 'rc3_bible_item_structure',
  connectivity: 'rc3_bible_item_connectivity',
  objects: 'rc3_bible_item_objects',
  spatialConsistency: 'rc3_bible_item_spatialConsistency',
  views: 'rc3_bible_item_views',
};

export const checklistItemKey = (item: Rc3BibleChecklistItem): TranslationKey => ITEM_KEYS[item];

// --- the checklist form --------------------------------------------------------------------------------------------

export type ChecklistDraft = Partial<Record<Rc3BibleChecklistItem, { status: 'ok' | 'issue' | null; note: string }>>;
export type ChecklistProblem = 'missing' | 'note_required';

export function checklistProblems(draft: ChecklistDraft): Partial<Record<Rc3BibleChecklistItem, ChecklistProblem>> {
  const problems: Partial<Record<Rc3BibleChecklistItem, ChecklistProblem>> = {};
  for (const item of RC3_BIBLE_CHECKLIST_ITEMS) {
    const entry = draft[item];
    if (!entry || !entry.status) problems[item] = 'missing';
    else if (entry.status === 'issue' && !entry.note.trim()) problems[item] = 'note_required';
  }
  return problems;
}

export const checklistComplete = (draft: ChecklistDraft) => Object.keys(checklistProblems(draft)).length === 0;

/** The checklist as the server takes it: `"ok"` or `{status: "issue", note}` for each of the five items. */
export function checklistPayload(draft: ChecklistDraft): NonNullable<Rc3BibleDecisionBody['checklist']> {
  const out = {} as NonNullable<Rc3BibleDecisionBody['checklist']>;
  for (const item of RC3_BIBLE_CHECKLIST_ITEMS) {
    const entry = draft[item];
    out[item] = entry?.status === 'issue' ? { status: 'issue', note: entry.note.trim() } : 'ok';
  }
  return out;
}

// --- server answers ------------------------------------------------------------------------------------------------

const ERROR_KEYS: Record<string, TranslationKey> = {
  CHECKLIST_INCOMPLETE: 'rc3_bible_err_checklist',
  CHECKLIST_VERSION: 'rc3_bible_err_checklist_version',
  CHECKS_OPEN: 'rc3_bible_err_checks_open',
  OVERRIDE_REASON: 'rc3_bible_err_override',
  OVERRIDE_UNUSED: 'rc3_bible_err_override',
  REASON: 'rc3_bible_err_reason',
  not_owner: 'rc3_bible_read_only',
  OWNER: 'rc3_bible_read_only',
  owner_unknown: 'rc3_bible_err_owner_unknown',
  ROOM_FROZEN: 'rc3_bible_frozen_refused',
  decision_conflict: 'rc3_bible_conflict',
  bible_busy: 'rc3_bible_retryable',
  NO_MASTER: 'rc3_bible_err_state',
  ALREADY_APPROVED: 'rc3_bible_err_state',
  APPROVED: 'rc3_bible_err_state',
  NOT_APPROVED: 'rc3_bible_err_state',
  PENDING_EXISTS: 'rc3_bible_err_state',
  NO_PENDING: 'rc3_bible_err_state',
  NOT_DRAFT: 'rc3_bible_err_state',
  MASTER_SELECTED: 'rc3_bible_err_state',
  NO_RECOMMENDATION: 'rc3_bible_err_state',
  ROOM_MULTIPLE_MASTERS: 'rc3_bible_err_state',
  // RC4 E2-4: the wall-order edit.
  OBJECT_ID: 'rc3_bible_err_object_id',
  OBJECT_FIELD: 'rc3_bible_err_object_field',
  OBJECT_ORDER: 'rc3_bible_err_object_order',
  OBJECT_ANCHORS_ZONE: 'rc3_bible_err_object_anchor',
  OBJECT_LIMIT: 'rc3_bible_layout_problem_limit',
  NO_CHANGE: 'rc3_bible_err_no_change',
  NO_COORDINATES: 'rc3_bible_err_no_coordinates',
  CHANGE_KIND: 'rc3_bible_err_change_kind',
  STORY_CHANGE_NEEDS_LEDGER: 'rc3_bible_err_change_kind',
  // RC4 E2-6: the room's views.
  WALL_COVERED: 'rc3_bible_views_err_state',
  NO_MASTER_VIEW: 'rc3_bible_views_no_master',
  NO_VIEW: 'rc3_bible_views_err_state',
  VIEW_NOT_DRAFT: 'rc3_bible_views_err_state',
  VIEW_UNCHECKED: 'rc3_bible_views_approve_needs_check',
  VIEW_CHECK_STALE: 'rc3_bible_views_approve_needs_check',
  VIEW_FINDINGS_OPEN: 'rc3_bible_views_err_findings',
  WALL_NEEDS_NOTE: 'rc3_bible_views_note_required',
  NOTE_TOO_LONG: 'rc3_bible_views_err_note',
  model_unavailable: 'rc3_bible_views_no_model',
  request_in_progress: 'rc3_bible_views_err_busy',
  wall_busy: 'rc3_bible_views_err_busy',
  request_abandoned: 'rc3_bible_views_err_abandoned',
  request_mismatch: 'rc3_bible_views_err_mismatch',
  provider_error: 'rc3_bible_views_err_provider',
  store_error: 'rc3_bible_views_err_provider',
  model_mismatch: 'rc3_bible_views_err_provider',
  invalid_request: 'rc3_bible_views_err_provider',
  no_key: 'rc3_bible_views_err_provider',
  reference_unreadable: 'rc3_bible_views_err_provider',
  view_unreadable: 'rc3_bible_views_err_provider',
  check_reply: 'rc3_bible_views_err_provider',
  // RC4 E2-4b: reading a view, and taking its suggestions into an edit.
  VIEW_NOT_APPROVED: 'rc3_bible_views_err_state',
  VIEW_NO_WALL: 'rc3_bible_views_err_state',
  VIEW_NO_IMAGE: 'rc3_bible_views_err_state',
  read_reply: 'rc3_bible_views_err_provider',
  prompt_changed: 'rc3_bible_views_err_provider',
  READ_HINT: 'rc3_bible_read_err_hint',
};

/** The translation key of a refusal code, or the generic one; the server's message is shown beside it. */
export const errorKey = (code: string | null | undefined): TranslationKey =>
  (code && ERROR_KEYS[code]) || 'rc3_bible_err_generic';
