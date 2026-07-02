"use client";

import { useEffect, useState } from 'react';
import { Loader2, Play, X } from 'lucide-react';
import { useMithril } from '../MithrilContext';
import { CharacterLabelingReviewPanel } from './CharacterLabelingReviewPanel';
import {
  CharacterLabelingJobUpdate,
  useCharacterLabelingOrchestrator,
} from './useCharacterLabelingOrchestrator';

export default function CharacterLabeling() {
  const { currentProjectId, customApiKey } = useMithril();
  const [seriesId, setSeriesId] = useState('');
  const [episodeLabel, setEpisodeLabel] = useState('');
  const [episodeText, setEpisodeText] = useState('');
  const [activeJob, setActiveJob] = useState<CharacterLabelingJobUpdate | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [approvalMessage, setApprovalMessage] = useState<string | null>(null);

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
      seriesId: seriesId.trim(),
      episodeLabel: episodeLabel.trim(),
      episodeText,
    });

    if (!response.success) {
      setError(response.error || 'Failed to submit character labeling job');
      return;
    }

    setActiveJob({
      jobId: response.jobId || '',
      status: response.status as CharacterLabelingJobUpdate['status'],
      progress: 0,
      seriesId: seriesId.trim(),
      episodeLabel: episodeLabel.trim(),
      extractedCharacters: [],
      proposals: [],
    });
  };

  const cancel = async () => {
    if (!activeJob?.jobId) return;
    await cancelJob(activeJob.jobId);
  };

  const isRunning = activeJob && !['completed', 'failed', 'cancelled'].includes(activeJob.status);
  const canSubmit = Boolean(currentProjectId && seriesId.trim() && episodeText.trim() && !isRunning);

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-4 p-4">
      <section className="w-full border border-gray-200 bg-white p-4 dark:border-gray-700 dark:bg-gray-900">
        <div className="grid gap-3 md:grid-cols-[1fr_1fr_auto]">
          <label className="block">
            <span className="text-xs font-medium text-gray-700 dark:text-gray-200">Series ID</span>
            <input
              value={seriesId}
              onChange={(event) => setSeriesId(event.target.value)}
              className="mt-1 h-9 w-full rounded-md border border-gray-300 bg-white px-2 text-sm text-gray-900 dark:border-gray-600 dark:bg-gray-950 dark:text-gray-100"
              placeholder="this-life"
            />
          </label>
          <label className="block">
            <span className="text-xs font-medium text-gray-700 dark:text-gray-200">Episode</span>
            <input
              value={episodeLabel}
              onChange={(event) => setEpisodeLabel(event.target.value)}
              className="mt-1 h-9 w-full rounded-md border border-gray-300 bg-white px-2 text-sm text-gray-900 dark:border-gray-600 dark:bg-gray-950 dark:text-gray-100"
              placeholder="1화"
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
              Run
            </button>
            {isRunning && (
              <button
                type="button"
                onClick={cancel}
                className="inline-flex h-9 items-center gap-2 rounded-md border border-gray-300 px-3 text-sm font-medium text-gray-700 dark:border-gray-600 dark:text-gray-200"
              >
                <X size={16} />
                Cancel
              </button>
            )}
          </div>
        </div>

        <label className="mt-3 block">
          <span className="text-xs font-medium text-gray-700 dark:text-gray-200">Episode Text</span>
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
          seriesId={seriesId.trim() || activeJob.seriesId || ''}
          projectId={currentProjectId || ''}
          proposals={activeJob.proposals}
          disabled={!currentProjectId || !seriesId.trim()}
          onApproved={(result) => {
            setApprovalMessage(
              `Approved ${result.approved}; rejected ${result.rejected}; unresolved ${result.skippedAmbiguous}.`
            );
          }}
          onError={setError}
        />
      ) : null}
    </div>
  );
}
