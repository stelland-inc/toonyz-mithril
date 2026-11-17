/**
 * RC4 E2-6: the room views section's view model. Pure: no React, no fetch. Coverage, proposals, estimates, `frozen`
 * and `canDecide` are shown as the server sent them, never recomputed; the helpers here only arrange them by wall and
 * guide the owner (the server checks every action again).
 */

import type { TranslationKey } from '@/lib/i18n';
import type {
  Rc3BibleCoverageState,
  Rc3BibleRoomViews,
  Rc3BibleView,
  Rc3BibleViewFinding,
  Rc3BibleViewProposal,
  Rc3BibleWall,
} from '@/lib/rc3/rc3Bible';

export const WALL_KEYS: Record<Rc3BibleWall, TranslationKey> = {
  N: 'rc3_bible_views_wall_N',
  E: 'rc3_bible_views_wall_E',
  S: 'rc3_bible_views_wall_S',
  W: 'rc3_bible_views_wall_W',
};

export const COVERAGE_KEYS: Record<Rc3BibleCoverageState, TranslationKey> = {
  approved: 'rc3_bible_views_coverage_approved',
  drafted: 'rc3_bible_views_coverage_drafted',
  uncovered: 'rc3_bible_views_coverage_uncovered',
};

const STATE_KEYS: Record<string, TranslationKey> = {
  draft: 'rc3_bible_views_state_draft',
  approved: 'rc3_bible_views_state_approved',
  rejected: 'rc3_bible_views_state_rejected',
};

export const viewStateKey = (view: Rc3BibleView): TranslationKey =>
  STATE_KEYS[view.approval?.state ?? 'draft'] ?? 'rc3_bible_views_state_draft';

const KIND_KEYS: Record<string, TranslationKey> = {
  coverage: 'rc3_bible_views_kind_coverage',
  sheet_master: 'rc3_bible_views_kind_master',
  plate: 'rc3_bible_views_kind_plate',
};

/** The translation key of a view's kind, or null for a kind the UI does not name (then none is shown). */
export const viewKindKey = (view: Rc3BibleView): TranslationKey | null => (view.kind && KIND_KEYS[view.kind]) || null;

/** The views facing `wall`, live ones first (approved, then drafts), rejected ones last, each in id order. */
export function viewsForWall(data: Rc3BibleRoomViews, wall: Rc3BibleWall): Rc3BibleView[] {
  const rank = (v: Rc3BibleView) => ({ approved: 0, draft: 1, rejected: 2 })[v.approval?.state ?? 'draft'] ?? 1;
  return (data.views ?? [])
    .filter((v) => v.faces === wall)
    .sort((a, b) => rank(a) - rank(b) || a.viewId.localeCompare(b.viewId));
}

export const proposalFor = (data: Rc3BibleRoomViews, wall: Rc3BibleWall): Rc3BibleViewProposal | null =>
  (data.proposals ?? []).find((p) => p.wall === wall) ?? null;

/** The view's newest check describes the room's current layout version (an approval needs one). */
export const checkIsCurrent = (view: Rc3BibleView, layoutVersion: number): boolean =>
  Boolean(view.latestCheck) && view.latestCheck?.layoutVersion === layoutVersion;

export const findingsOf = (view: Rc3BibleView): Rc3BibleViewFinding[] => view.latestCheck?.findings ?? [];

const FINDING_KEYS: Record<string, TranslationKey> = {
  ENV_VIEW_CONFLICT: 'rc3_bible_views_finding_conflict',
  ENV_OBJECT_DUPLICATED: 'rc3_bible_views_finding_duplicated',
  ENV_VIEW_EXTRA: 'rc3_bible_views_finding_extra',
};

export const findingKey = (finding: Rc3BibleViewFinding): TranslationKey =>
  FINDING_KEYS[finding.code] ?? 'rc3_bible_views_finding_other';

/** The values a finding's sentence names (all strings or numbers, so nothing is left unfilled). */
export const findingParams = (finding: Rc3BibleViewFinding): Record<string, string | number> => ({
  element: finding.element ?? '',
  expected: finding.expected ?? 0,
  shown: finding.shown ?? 0,
  kind: finding.kind ?? '',
  code: finding.code,
});

/** A price as the panel shows it: dollars to the tenth of a cent. */
export const formatUsd = (value: number | null | undefined): string =>
  typeof value === 'number' && Number.isFinite(value) ? `$${value.toFixed(3)}` : '-';

/** Why the owner cannot draw this wall now, or null when the Draw button may be offered. */
export function drawBlocker(
  data: Rc3BibleRoomViews,
  proposal: Rc3BibleViewProposal,
  note: string
): TranslationKey | null {
  if (!data.models?.image || data.models.drawUsd == null) return 'rc3_bible_views_no_model';
  if (!data.masterViewId) return 'rc3_bible_views_no_master';
  if (proposal.needsNote && !note.trim()) return 'rc3_bible_views_note_required';
  return null;
}
