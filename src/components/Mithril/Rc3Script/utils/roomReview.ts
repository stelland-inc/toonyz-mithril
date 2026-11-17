/**
 * RC4 E2-3: the Room Review Panel's view model. Pure: no React, no fetch. Everything the server already decided
 * (`allowedActions`, `canDecide`, `frozen`, the checks) is shown as given, never recomputed; the checklist is checked
 * here only to guide the owner, and the server checks it again (E2-1 Q2).
 */

import type { TranslationKey } from '@/lib/i18n';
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
};

/** The translation key of a refusal code, or the generic one; the server's message is shown beside it. */
export const errorKey = (code: string | null | undefined): TranslationKey =>
  (code && ERROR_KEYS[code]) || 'rc3_bible_err_generic';
