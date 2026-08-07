"use client";

import { useEffect, useState } from 'react';
import { Check, Loader2, TrendingUp, X } from 'lucide-react';
import { useLanguage } from '@/contexts/LanguageContext';
import {
  commitMasterPromotion,
  detectMasterPromotionProposals,
  MasterPromotionProposal,
} from '../services/firestore/characterMasters';

interface MasterPromotionReviewPanelProps {
  seriesId: string;
  minEpisodes?: number;
  disabled?: boolean;
  onCommitted?: (proposal: MasterPromotionProposal) => void;
  onError?: (error: string) => void;
}

/**
 * CR-4: surfaces episode-override attributes that have repeated across
 * enough episodes to look canonical. Purely a proposal list — every commit
 * is an explicit reviewer click; declining just drops it from this list and
 * never touches the master record.
 */
export function MasterPromotionReviewPanel({
  seriesId,
  minEpisodes = 3,
  disabled = false,
  onCommitted,
  onError,
}: MasterPromotionReviewPanelProps) {
  const { t } = useLanguage();
  const [proposals, setProposals] = useState<MasterPromotionProposal[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [committingKey, setCommittingKey] = useState<string | null>(null);

  useEffect(() => {
    if (!seriesId) {
      setProposals([]);
      return;
    }
    let cancelled = false;
    setIsLoading(true);
    detectMasterPromotionProposals(seriesId, minEpisodes)
      .then((result) => {
        if (!cancelled) setProposals(result);
      })
      .catch((error) => {
        if (!cancelled) onError?.(error instanceof Error ? error.message : t('charlabel_promotion_scan_failed'));
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seriesId, minEpisodes]);

  const proposalKey = (proposal: MasterPromotionProposal) =>
    `${proposal.characterId}:${proposal.category}:${proposal.attributeName}:${proposal.value}`;

  const dismiss = (proposal: MasterPromotionProposal) => {
    setProposals((current) => current.filter((item) => proposalKey(item) !== proposalKey(proposal)));
  };

  const commit = async (proposal: MasterPromotionProposal) => {
    const key = proposalKey(proposal);
    setCommittingKey(key);
    try {
      await commitMasterPromotion(seriesId, proposal);
      setProposals((current) => current.filter((item) => proposalKey(item) !== key));
      onCommitted?.(proposal);
    } catch (error) {
      onError?.(error instanceof Error ? error.message : t('charlabel_promotion_commit_failed'));
    } finally {
      setCommittingKey(null);
    }
  };

  if (!seriesId || (!isLoading && proposals.length === 0)) {
    return null;
  }

  return (
    <section className="w-full border border-gray-200 bg-white p-4 dark:border-gray-700 dark:bg-gray-900">
      <div className="flex items-center gap-2">
        <TrendingUp size={16} className="text-indigo-500" />
        <h3 className="text-base font-semibold text-gray-900 dark:text-gray-100">{t('charlabel_promotion_title')}</h3>
        {isLoading && <Loader2 size={14} className="animate-spin text-gray-400" />}
      </div>
      <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
        {t('charlabel_promotion_desc_prefix')}
        {minEpisodes}
        {t('charlabel_promotion_desc_suffix')}
      </p>

      <div className="mt-3 space-y-2">
        {proposals.map((proposal) => {
          const key = proposalKey(proposal);
          return (
            <article
              key={key}
              className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-gray-200 p-3 dark:border-gray-700"
            >
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h4 className="text-sm font-semibold text-gray-900 dark:text-gray-100">{proposal.characterName}</h4>
                  <span className="rounded bg-indigo-100 px-2 py-0.5 text-xs font-medium text-indigo-800 dark:bg-indigo-900/40 dark:text-indigo-200">
                    {proposal.category}: {proposal.attributeName}
                  </span>
                  <span className="text-xs text-gray-500 dark:text-gray-400">
                    {proposal.occurrenceCount}
                    {t('charlabel_episodes_count_suffix')}
                  </span>
                </div>
                <p className="mt-1 text-xs text-gray-700 dark:text-gray-200">{proposal.value}</p>
                <p className="mt-1 text-xs text-gray-400 dark:text-gray-500">
                  {proposal.supportingEpisodes
                    .map((episode) => episode.episodeLabel || episode.projectId)
                    .filter(Boolean)
                    .join(', ')}
                </p>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => commit(proposal)}
                  disabled={disabled || committingKey === key}
                  className="inline-flex h-8 items-center gap-1 rounded-md border border-indigo-500 bg-indigo-50 px-2 text-xs font-medium text-indigo-700 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-indigo-950 dark:text-indigo-200"
                >
                  {committingKey === key ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
                  {t('charlabel_commit_to_master')}
                </button>
                <button
                  type="button"
                  onClick={() => dismiss(proposal)}
                  disabled={disabled || committingKey === key}
                  className="inline-flex h-8 items-center gap-1 rounded-md border border-gray-300 px-2 text-xs font-medium text-gray-600 disabled:cursor-not-allowed disabled:opacity-50 dark:border-gray-600 dark:text-gray-300"
                >
                  <X size={14} />
                  {t('charlabel_decline')}
                </button>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}
