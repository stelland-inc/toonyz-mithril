"use client";

import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, FileUp, Loader2, Play, X } from 'lucide-react';
import { useMithril } from '../MithrilContext';
import { useProject } from '@/contexts/ProjectContext';
import { useLanguage } from '@/contexts/LanguageContext';
import { ProjectSeriesNote } from '../shared/ProjectSeriesNote';
import { CharacterLabelingReviewPanel } from './CharacterLabelingReviewPanel';
import { MasterPromotionReviewPanel } from './MasterPromotionReviewPanel';
import {
  CharacterLabelingExtractedCharacter,
  CharacterLabelingJobUpdate,
  CharacterLabelingProposal,
} from '../services/firestore/jobQueue';
import { useCharacterLabelingOrchestrator } from './useCharacterLabelingOrchestrator';

interface CharacterLabelingReviewImport {
  seriesId?: string;
  episodeLabel?: string;
  extractedCharacters?: CharacterLabelingExtractedCharacter[];
  proposedUpserts?: CharacterLabelingProposal[];
}

function isReviewImport(value: unknown): value is CharacterLabelingReviewImport {
  return (
    Boolean(value) &&
    typeof value === 'object' &&
    Array.isArray((value as CharacterLabelingReviewImport).proposedUpserts)
  );
}

export default function CharacterLabeling() {
  const { currentProjectId, customApiKey, previousStage, setCurrentStage } = useMithril();
  const { currentProject } = useProject();
  const { t } = useLanguage();
  // The series belongs to the project (#986); this stage only reads it.
  const seriesId = currentProject?.seriesId ?? '';
  const [episodeLabel, setEpisodeLabel] = useState('');
  const [episodeText, setEpisodeText] = useState('');
  const [activeJob, setActiveJob] = useState<CharacterLabelingJobUpdate | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [approvalMessage, setApprovalMessage] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const {
    submitJob,
    cancelJob,
    pendingUpdates,
    clearPendingUpdates,
  } = useCharacterLabelingOrchestrator({
    projectId: currentProjectId,
    customApiKey,
    onJobUpdate: (update) => {
      setActiveJob(update);
      if (update.error) setError(update.error);
    },
  });

  useEffect(() => {
    if (pendingUpdates.length === 0) return;
    setActiveJob(pendingUpdates[0]);
    clearPendingUpdates();
  }, [pendingUpdates, clearPendingUpdates]);

  const submit = async () => {
    setError(null);
    setApprovalMessage(null);

    const response = await submitJob({
      seriesId,
      episodeLabel: episodeLabel.trim(),
      episodeText,
    });

    if (!response.success) {
      setError(response.error || t('charlabel_submit_failed'));
      return;
    }

    setActiveJob({
      jobId: response.jobId || '',
      status: response.status as CharacterLabelingJobUpdate['status'],
      progress: 0,
      seriesId,
      episodeLabel: episodeLabel.trim(),
      extractedCharacters: [],
      proposals: [],
    });
  };

  const cancel = async () => {
    if (!activeJob?.jobId) return;
    await cancelJob(activeJob.jobId);
  };

  const handleLoadReviewFile = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;

    setError(null);
    setApprovalMessage(null);

    try {
      const parsed: unknown = JSON.parse(await file.text());
      if (!isReviewImport(parsed)) {
        throw new Error(t('charlabel_invalid_review_json'));
      }

      if (parsed.seriesId && parsed.seriesId !== seriesId) {
        throw new Error(t('charlabel_series_mismatch'));
      }
      if (parsed.episodeLabel) setEpisodeLabel(parsed.episodeLabel);

      setActiveJob({
        jobId: `local-import-${Date.now()}`,
        status: 'completed',
        progress: 1,
        seriesId,
        episodeLabel: parsed.episodeLabel ?? episodeLabel.trim(),
        extractedCharacters: parsed.extractedCharacters ?? [],
        proposals: parsed.proposedUpserts ?? [],
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : t('charlabel_load_review_failed'));
    }
  };

  const isRunning = Boolean(activeJob && !['completed', 'failed', 'cancelled'].includes(activeJob.status));
  const canSubmit = Boolean(currentProjectId && seriesId && episodeText.trim() && !isRunning);

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-4 p-4">
      {previousStage !== null && (
        <button
          type="button"
          onClick={() => setCurrentStage(previousStage)}
          className="inline-flex w-fit items-center gap-1.5 rounded-md border border-gray-300 px-2.5 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-100 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-800"
        >
          <ArrowLeft size={16} />
          {t('charlabel_back')}
        </button>
      )}
      <section className="w-full border border-gray-200 bg-white p-4 dark:border-gray-700 dark:bg-gray-900">
        <div className="grid gap-3 md:grid-cols-[1fr_1fr_auto]">
          <div className="block">
            <ProjectSeriesNote className="text-xs text-gray-700 dark:text-gray-200" />
            {!seriesId && (
              <span className="mt-1 block text-xs text-amber-600 dark:text-amber-300">
                {t('charlabel_series_required')}
              </span>
            )}
          </div>
          <label className="block">
            <span className="text-xs font-medium text-gray-700 dark:text-gray-200">{t('charlabel_episode')}</span>
            <input
              value={episodeLabel}
              onChange={(event) => setEpisodeLabel(event.target.value)}
              className="mt-1 h-9 w-full rounded-md border border-gray-300 bg-white px-2 text-sm text-gray-900 dark:border-gray-600 dark:bg-gray-950 dark:text-gray-100"
              placeholder={t('charlabel_episode_placeholder')}
            />
          </label>
          <div className="flex items-end gap-2">
            <button
              type="button"
              onClick={submit}
              disabled={!canSubmit}
              className="inline-flex h-9 items-center gap-2 rounded-md bg-indigo-600 px-3 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-50"
            >
              {isRunning ? <Loader2 size={16} className="animate-spin" /> : <Play size={16} />}
              {t('charlabel_run')}
            </button>
            {isRunning && (
              <button
                type="button"
                onClick={cancel}
                className="inline-flex h-9 items-center gap-2 rounded-md border border-gray-300 px-3 text-sm font-medium text-gray-700 dark:border-gray-600 dark:text-gray-200"
              >
                <X size={16} />
                {t('charlabel_cancel')}
              </button>
            )}
            <input
              ref={fileInputRef}
              type="file"
              accept="application/json"
              onChange={handleLoadReviewFile}
              className="hidden"
            />
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={isRunning}
              title={t('charlabel_load_review_json_tooltip')}
              className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-md border border-gray-300 px-2.5 text-sm font-medium text-gray-700 disabled:cursor-not-allowed disabled:opacity-50 dark:border-gray-600 dark:text-gray-200"
            >
              <FileUp size={14} />
              {t('charlabel_load_review_json')}
            </button>
          </div>
        </div>

        <label className="mt-3 block">
          <span className="text-xs font-medium text-gray-700 dark:text-gray-200">{t('charlabel_episode_text')}</span>
          <textarea
            value={episodeText}
            onChange={(event) => setEpisodeText(event.target.value)}
            className="mt-1 min-h-52 w-full rounded-md border border-gray-300 bg-white p-3 text-sm text-gray-900 dark:border-gray-600 dark:bg-gray-950 dark:text-gray-100"
          />
        </label>

        {activeJob && (
          <div className="mt-3 text-sm text-gray-700 dark:text-gray-200">
            {activeJob.status} · {Math.round((activeJob.progress || 0) * 100)}%
          </div>
        )}
        {error && <div className="mt-3 text-sm text-red-600 dark:text-red-300">{error}</div>}
        {approvalMessage && <div className="mt-3 text-sm text-emerald-600 dark:text-emerald-300">{approvalMessage}</div>}
      </section>

      {activeJob?.proposals?.length ? (
        <CharacterLabelingReviewPanel
          seriesId={seriesId || activeJob.seriesId || ''}
          projectId={currentProjectId || ''}
          proposals={activeJob.proposals}
          disabled={!currentProjectId || !seriesId}
          onApproved={(result) => {
            setApprovalMessage(
              `${t('charlabel_result_approved')} ${result.approved}; ${t('charlabel_result_rejected')} ${result.rejected}; ${t('charlabel_result_unresolved')} ${result.skippedAmbiguous}.`
            );
            setActiveJob((prev) => (prev ? { ...prev, proposals: [] } : prev));
          }}
          onError={setError}
        />
      ) : null}

      {seriesId && (
        <MasterPromotionReviewPanel
          seriesId={seriesId}
          disabled={!currentProjectId}
          onCommitted={(proposal) =>
            setApprovalMessage(
              `${t('charlabel_promoted_prefix')}${proposal.characterName}${t('charlabel_promoted_middle')}"${proposal.attributeName}"${t('charlabel_promoted_suffix')}`
            )
          }
          onError={setError}
        />
      )}
    </div>
  );
}
