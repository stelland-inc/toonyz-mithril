"use client";

import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  Check,
  GitCompare,
  Loader2,
  X,
} from 'lucide-react';
import { useLanguage } from '@/contexts/LanguageContext';
import type { TranslationKey, Translate } from '@/lib/i18n';
import {
  approveCharacterLabelingProposals,
  CharacterLabelingApprovalDecision,
  CharacterLabelingConflictPolicy,
} from '../services/firestore/characterMasters';
import type {
  CharacterLabelingCandidate,
  CharacterLabelingMatchStatus,
  CharacterLabelingProposal,
  CharacterLabelingSimilarityBreakdown,
} from '../services/firestore/jobQueue';

type ConfidenceBand = 'high' | 'ambiguous' | 'low';

const HIGH_CONFIDENCE_THRESHOLD = 0.9;
const AMBIGUOUS_CONFIDENCE_THRESHOLD = 0.7;

function getConfidenceBand(confidence: number, status: CharacterLabelingMatchStatus, needsConfirmation: boolean): ConfidenceBand {
  if (status === 'ambiguous' || needsConfirmation) return 'ambiguous';
  if (confidence >= HIGH_CONFIDENCE_THRESHOLD) return 'high';
  if (confidence >= AMBIGUOUS_CONFIDENCE_THRESHOLD) return 'ambiguous';
  return 'low';
}

/** Explicit maps — a template-literal key would defeat the `TranslationKey` type check. */
const BAND_LABEL_KEYS: Record<ConfidenceBand, TranslationKey> = {
  high: 'charlabel_band_high',
  ambiguous: 'charlabel_band_review',
  low: 'charlabel_band_low',
};

const STATUS_LABEL_KEYS: Record<CharacterLabelingMatchStatus, TranslationKey> = {
  new: 'charlabel_stat_new',
  changed: 'charlabel_stat_changed',
  unchanged: 'charlabel_stat_unchanged',
  ambiguous: 'charlabel_stat_ambiguous',
};

function bandClassName(band: ConfidenceBand): string {
  const base = 'rounded px-2 py-0.5 text-xs font-medium';
  if (band === 'high') return `${base} bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200`;
  if (band === 'ambiguous') return `${base} bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200`;
  return `${base} bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-200`;
}

interface CharacterLabelingReviewPanelProps {
  seriesId: string;
  projectId: string;
  proposals: CharacterLabelingProposal[];
  disabled?: boolean;
  onApproved?: (result: { approved: number; rejected: number; skippedAmbiguous: number }) => void;
  onError?: (error: string) => void;
}

type DecisionAction = 'approve' | 'reject';

interface DraftDecision {
  action: DecisionAction;
  resolvedCharacterId: string;
  conflictPolicy: CharacterLabelingConflictPolicy;
}

export function CharacterLabelingReviewPanel({
  seriesId,
  projectId,
  proposals,
  disabled = false,
  onApproved,
  onError,
}: CharacterLabelingReviewPanelProps) {
  const { t } = useLanguage();
  const [drafts, setDrafts] = useState<Record<string, DraftDecision>>({});
  const [isApproving, setIsApproving] = useState(false);

  const normalized = useMemo(
    () => proposals.map((proposal, index) => normalizeProposal(proposal, index, t)),
    [proposals, t]
  );

  const stats = useMemo(() => {
    return normalized.reduce<Record<CharacterLabelingMatchStatus, number>>(
      (acc, proposal) => {
        acc[proposal.status] += 1;
        return acc;
      },
      { new: 0, changed: 0, unchanged: 0, ambiguous: 0 }
    );
  }, [normalized]);

  const updateDraft = (key: string, patch: Partial<DraftDecision>) => {
    setDrafts((current) => {
      const item = normalized.find((entry) => entry.key === key);
      const base: DraftDecision = current[key] ?? (item ? getDefaultDraft(item) : {
        action: 'approve',
        resolvedCharacterId: '',
        conflictPolicy: 'episode_override',
      });
      return {
        ...current,
        [key]: { ...base, ...patch },
      };
    });
  };

  const approveAll = async () => {
    setIsApproving(true);
    try {
      const decisions: CharacterLabelingApprovalDecision[] = normalized.map((item) => {
        const draft = drafts[item.key] ?? getDefaultDraft(item);
        return {
          proposal: item.raw,
          action: draft.action,
          resolvedCharacterId: draft.resolvedCharacterId || undefined,
          conflictPolicy: draft.conflictPolicy,
        };
      });

      const result = await approveCharacterLabelingProposals(seriesId, projectId, decisions);
      onApproved?.(result);
    } catch (error) {
      onError?.(error instanceof Error ? error.message : t('charlabel_approve_failed'));
    } finally {
      setIsApproving(false);
    }
  };

  if (normalized.length === 0) {
    return null;
  }

  return (
    <section className="w-full border border-gray-200 bg-white p-4 dark:border-gray-700 dark:bg-gray-900">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold text-gray-900 dark:text-gray-100">{t('charlabel_review_title')}</h3>
          <div className="mt-1 flex flex-wrap gap-2 text-xs text-gray-600 dark:text-gray-300">
            <span>{t('charlabel_stat_new')} {stats.new}</span>
            <span>{t('charlabel_stat_changed')} {stats.changed}</span>
            <span>{t('charlabel_stat_unchanged')} {stats.unchanged}</span>
            <span>{t('charlabel_stat_ambiguous')} {stats.ambiguous}</span>
          </div>
        </div>
        <button
          type="button"
          onClick={approveAll}
          disabled={disabled || isApproving}
          className="inline-flex h-9 items-center gap-2 rounded-md bg-indigo-600 px-3 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-50"
        >
          {isApproving ? <Loader2 size={16} className="animate-spin" /> : <Check size={16} />}
          {t('charlabel_approve')}
        </button>
      </div>

      <div className="mt-4 space-y-3">
        {normalized.map((item) => {
          const band = getConfidenceBand(item.confidence, item.status, item.needsConfirmation);
          const draft = drafts[item.key] ?? getDefaultDraft(item);
          const ambiguous = band === 'ambiguous';
          const topCandidate = item.candidates[0];
          const decisionPending = ambiguous && draft.action === 'approve' && !draft.resolvedCharacterId;

          return (
            <article
              key={item.key}
              className="rounded-md border border-gray-200 p-3 dark:border-gray-700"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    {statusIcon(item.status)}
                    <h4 className="text-sm font-semibold text-gray-900 dark:text-gray-100">{item.name}</h4>
                    <span className={statusClassName(item.status)}>{t(STATUS_LABEL_KEYS[item.status])}</span>
                    <span className={bandClassName(band)}>{t(BAND_LABEL_KEYS[band])}</span>
                    <span className="text-xs text-gray-500 dark:text-gray-400">
                      {Math.round(item.confidence * 100)}%
                    </span>
                  </div>
                  {item.reason && (
                    <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{item.reason}</p>
                  )}
                  {decisionPending && (
                    <p className="mt-1 text-xs font-medium text-amber-600 dark:text-amber-400">
                      {t('charlabel_decision_required')}
                    </p>
                  )}
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => updateDraft(item.key, { action: 'approve' })}
                    className={decisionButtonClass(draft.action === 'approve')}
                    aria-pressed={draft.action === 'approve'}
                  >
                    <Check size={14} />
                    {t('charlabel_approve')}
                  </button>
                  <button
                    type="button"
                    onClick={() => updateDraft(item.key, { action: 'reject' })}
                    className={decisionButtonClass(draft.action === 'reject')}
                    aria-pressed={draft.action === 'reject'}
                  >
                    <X size={14} />
                    {t('charlabel_reject')}
                  </button>
                </div>
              </div>

              {ambiguous && (
                <div className="mt-3">
                  <label className="block text-xs font-medium text-gray-700 dark:text-gray-200">
                    {t('charlabel_match')}
                  </label>
                  <select
                    value={draft.resolvedCharacterId}
                    onChange={(event) => updateDraft(item.key, { resolvedCharacterId: event.target.value })}
                    className="mt-1 h-9 w-full rounded-md border border-gray-300 bg-white px-2 text-sm text-gray-900 dark:border-gray-600 dark:bg-gray-950 dark:text-gray-100"
                  >
                    <option value="">{t('charlabel_choose_character')}</option>
                    {item.candidates.map((candidate) => (
                      <option key={candidate.characterId} value={candidate.characterId}>
                        {candidate.name} ({Math.round(candidate.score * 100)}%)
                      </option>
                    ))}
                  </select>
                  {topCandidate?.breakdown && (
                    <BreakdownPanel breakdown={topCandidate.breakdown} title={t('charlabel_match_breakdown')} />
                  )}
                </div>
              )}

              {item.status === 'changed' && (
                <div className="mt-3">
                  <label className="block text-xs font-medium text-gray-700 dark:text-gray-200">
                    {t('charlabel_fixed_trait_conflict')}
                  </label>
                  <select
                    value={draft.conflictPolicy}
                    onChange={(event) =>
                      updateDraft(item.key, { conflictPolicy: event.target.value as CharacterLabelingConflictPolicy })
                    }
                    className="mt-1 h-9 w-full rounded-md border border-gray-300 bg-white px-2 text-sm text-gray-900 dark:border-gray-600 dark:bg-gray-950 dark:text-gray-100"
                  >
                    <option value="episode_override">{t('charlabel_policy_episode_override')}</option>
                    <option value="propose_master_update">{t('charlabel_policy_master_update')}</option>
                    <option value="reject">{t('charlabel_policy_reject')}</option>
                  </select>
                </div>
              )}

              <div className="mt-3 grid gap-3 md:grid-cols-2">
                <DiffBlock title={t('charlabel_diff_master')} value={item.masterSummary} />
                <DiffBlock title={t('charlabel_diff_episode')} value={item.overrideSummary} />
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}

function getDefaultDraft(item: {
  status: CharacterLabelingMatchStatus;
  confidence: number;
  needsConfirmation: boolean;
  matchedCharacterId: string;
  candidates: { characterId: string }[];
}): DraftDecision {
  const band = getConfidenceBand(item.confidence, item.status, item.needsConfirmation);
  if (band === 'high') {
    return {
      action: 'approve',
      resolvedCharacterId: item.matchedCharacterId || item.candidates[0]?.characterId || '',
      conflictPolicy: 'episode_override',
    };
  }
  // ambiguous: no default match — forces a human decision.
  // low: no default match — pre-selected as "register new" (empty resolvedCharacterId).
  return {
    action: 'approve',
    resolvedCharacterId: '',
    conflictPolicy: 'episode_override',
  };
}

function BreakdownPanel({
  breakdown,
  title,
}: {
  breakdown: CharacterLabelingSimilarityBreakdown;
  title: string;
}) {
  const entries = Object.entries(breakdown);
  if (entries.length === 0) return null;

  return (
    <div className="mt-2 rounded-md bg-gray-50 p-2 dark:bg-gray-950">
      <p className="mb-1 text-xs font-medium text-gray-600 dark:text-gray-300">{title}</p>
      <div className="space-y-1">
        {entries.map(([feature, { weight, score }]) => (
          <div key={feature} className="flex items-center gap-2 text-xs text-gray-600 dark:text-gray-300">
            <span className="w-16 shrink-0 capitalize">{feature}</span>
            <div className="h-1.5 flex-1 rounded-full bg-gray-200 dark:bg-gray-800">
              <div
                className="h-1.5 rounded-full bg-indigo-500"
                style={{ width: `${Math.round(score * 100)}%` }}
              />
            </div>
            <span className="w-16 shrink-0 text-right">
              {Math.round(score * 100)}% · w{Math.round(weight)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

function DiffBlock({ title, value }: { title: string; value: string }) {
  return (
    <div className="rounded-md bg-gray-50 p-3 dark:bg-gray-950">
      <div className="mb-1 flex items-center gap-2 text-xs font-medium text-gray-600 dark:text-gray-300">
        <GitCompare size={14} />
        {title}
      </div>
      <p className="whitespace-pre-wrap text-xs leading-5 text-gray-800 dark:text-gray-100">{value || '-'}</p>
    </div>
  );
}

function normalizeProposal(proposal: CharacterLabelingProposal, index: number, t: Translate) {
  const status = (proposal.match_status || proposal.matchStatus || 'new') as CharacterLabelingMatchStatus;
  const name =
    proposal.character_name || proposal.characterName || `${t('charlabel_character_fallback')} ${index + 1}`;
  const matchedCharacterId = proposal.matched_character_id || proposal.matchedCharacterId || '';
  const proposedCharacterId = proposal.proposed_character_id || proposal.proposedCharacterId || '';
  const masterPatch = (proposal.master_patch || proposal.masterPatch || {}) as Record<string, unknown>;
  const overridePatch = (proposal.episode_override_patch || proposal.episodeOverridePatch || {}) as Record<string, unknown>;

  return {
    raw: proposal,
    key: `${proposedCharacterId || matchedCharacterId || name}-${index}`,
    name,
    status,
    confidence: proposal.confidence_score ?? proposal.confidenceScore ?? 0,
    needsConfirmation: Boolean(proposal.needs_confirmation ?? proposal.needsConfirmation),
    matchedCharacterId,
    reason: proposal.match_reason || proposal.matchReason || '',
    candidates: normalizeCandidates(proposal.candidates ?? []),
    masterSummary: summarizePatch(masterPatch),
    overrideSummary: summarizePatch(overridePatch),
  };
}

function normalizeCandidates(candidates: CharacterLabelingCandidate[]) {
  return candidates.map((candidate) => ({
    characterId: candidate.character_id || candidate.characterId || '',
    name: candidate.name,
    matchedOn: candidate.matched_on || candidate.matchedOn || '',
    score: candidate.score,
    reason: candidate.reason,
    breakdown: candidate.breakdown,
  }));
}

function summarizePatch(patch: Record<string, unknown>): string {
  const lines: string[] = [];
  for (const key of ['name', 'role', 'summary', 'episode_label', 'character_name']) {
    const value = patch[key];
    if (typeof value === 'string' && value) {
      lines.push(`${labelize(key)}: ${value}`);
    }
  }

  const attributes = patch.fixed_attributes || patch.fixedAttributes || patch.attributes;
  if (Array.isArray(attributes)) {
    attributes.forEach((attribute) => {
      if (!attribute || typeof attribute !== 'object') return;
      const record = attribute as Record<string, unknown>;
      const category = typeof record.category === 'string' ? record.category : 'attribute';
      const value = typeof record.value === 'string' ? record.value : '';
      if (value) lines.push(`${category}: ${value}`);
    });
  }

  return lines.join('\n');
}

function labelize(value: string): string {
  return value.replace(/_/g, ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function statusIcon(status: CharacterLabelingMatchStatus) {
  if (status === 'ambiguous') {
    return <AlertTriangle size={16} className="text-amber-500" />;
  }
  return <GitCompare size={16} className="text-indigo-500" />;
}

function statusClassName(status: CharacterLabelingMatchStatus): string {
  const base = 'rounded px-2 py-0.5 text-xs font-medium';
  if (status === 'new') return `${base} bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200`;
  if (status === 'changed') return `${base} bg-indigo-100 text-indigo-800 dark:bg-indigo-900/40 dark:text-indigo-200`;
  if (status === 'ambiguous') return `${base} bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200`;
  return `${base} bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-200`;
}

function decisionButtonClass(active: boolean): string {
  return [
    'inline-flex h-8 items-center gap-1 rounded-md border px-2 text-xs font-medium',
    active
      ? 'border-indigo-500 bg-indigo-50 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-200'
      : 'border-gray-300 text-gray-600 dark:border-gray-600 dark:text-gray-300',
  ].join(' ');
}
