"use client";

import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, FileUp, Link2, Loader2, Play, X } from 'lucide-react';
import { useMithril } from '../MithrilContext';
import { useProject } from '@/contexts/ProjectContext';
import { getSeries, updateProject } from '../services/firestore';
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
  const { currentProject, setCurrentProject } = useProject();
  const [seriesId, setSeriesId] = useState('');
  const [episodeLabel, setEpisodeLabel] = useState('');
  const [episodeText, setEpisodeText] = useState('');
  const [activeJob, setActiveJob] = useState<CharacterLabelingJobUpdate | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [approvalMessage, setApprovalMessage] = useState<string | null>(null);
  const [linkedSeriesName, setLinkedSeriesName] = useState<string | null>(null);
  const [isLinking, setIsLinking] = useState(false);
  const [linkMessage, setLinkMessage] = useState<string | null>(null);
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

  // Seed the Series ID input from the project's persisted link when the project changes.
  useEffect(() => {
    setSeriesId(currentProject?.seriesId ?? '');
    setLinkMessage(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

  // Lazily resolve the linked series name so the confirmation shows without clicking Link.
  useEffect(() => {
    const linkedId = currentProject?.seriesId;
    if (!linkedId) {
      setLinkedSeriesName(null);
      return;
    }
    let cancelled = false;
    void getSeries(linkedId)
      .then((series) => {
        if (!cancelled) setLinkedSeriesName(series?.name ?? null);
      })
      .catch(() => {
        if (!cancelled) setLinkedSeriesName(null);
      });
    return () => {
      cancelled = true;
    };
  }, [currentProject?.seriesId]);

  const handleLinkSeries = async () => {
    if (!currentProjectId) return;
    setLinkMessage(null);
    setIsLinking(true);
    const trimmed = seriesId.trim();
    try {
      await updateProject(currentProjectId, { seriesId: trimmed || null });
      if (currentProject) {
        setCurrentProject({ ...currentProject, seriesId: trimmed || undefined });
      }
      if (!trimmed) {
        setLinkedSeriesName(null);
        setLinkMessage('Cleared the series link for this project.');
        return;
      }
      const series = await getSeries(trimmed);
      setLinkedSeriesName(series?.name ?? null);
      setLinkMessage(
        series
          ? `Linked to series "${series.name}".`
          : 'Linked. New series — no master characters yet.'
      );
    } catch (err) {
      setLinkMessage(err instanceof Error ? err.message : 'Failed to link series');
    } finally {
      setIsLinking(false);
    }
  };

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

  const handleLoadReviewFile = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;

    setError(null);
    setApprovalMessage(null);

    try {
      const parsed: unknown = JSON.parse(await file.text());
      if (!isReviewImport(parsed)) {
        throw new Error('File does not look like a character labeling review JSON (missing "proposedUpserts" array).');
      }

      if (parsed.seriesId) setSeriesId(parsed.seriesId);
      if (parsed.episodeLabel) setEpisodeLabel(parsed.episodeLabel);

      setActiveJob({
        jobId: `local-import-${Date.now()}`,
        status: 'completed',
        progress: 1,
        seriesId: parsed.seriesId ?? seriesId.trim(),
        episodeLabel: parsed.episodeLabel ?? episodeLabel.trim(),
        extractedCharacters: parsed.extractedCharacters ?? [],
        proposals: parsed.proposedUpserts ?? [],
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load review JSON');
    }
  };

  const isRunning = Boolean(activeJob && !['completed', 'failed', 'cancelled'].includes(activeJob.status));
  const canSubmit = Boolean(currentProjectId && seriesId.trim() && episodeText.trim() && !isRunning);

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-4 p-4">
      {previousStage !== null && (
        <button
          type="button"
          onClick={() => setCurrentStage(previousStage)}
          className="inline-flex w-fit items-center gap-1.5 rounded-md border border-gray-300 px-2.5 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-100 dark:border-gray-600 dark:text-gray-200 dark:hover:bg-gray-800"
        >
          <ArrowLeft size={16} />
          Back
        </button>
      )}
      <section className="w-full border border-gray-200 bg-white p-4 dark:border-gray-700 dark:bg-gray-900">
        <div className="grid gap-3 md:grid-cols-[1fr_1fr_auto]">
          <label className="block">
            <span className="text-xs font-medium text-gray-700 dark:text-gray-200">Series ID</span>
            <div className="mt-1 flex gap-2">
              <input
                value={seriesId}
                onChange={(event) => setSeriesId(event.target.value)}
                className="h-9 w-full rounded-md border border-gray-300 bg-white px-2 text-sm text-gray-900 dark:border-gray-600 dark:bg-gray-950 dark:text-gray-100"
                placeholder="this-life"
              />
              <button
                type="button"
                onClick={handleLinkSeries}
                disabled={isLinking || !currentProjectId}
                title="Persist this Series ID onto the project so prompt-assembly stages use its master characters"
                className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-md border border-indigo-300 px-2.5 text-sm font-medium text-indigo-700 disabled:cursor-not-allowed disabled:opacity-50 dark:border-indigo-500/50 dark:text-indigo-300"
              >
                {isLinking ? <Loader2 size={14} className="animate-spin" /> : <Link2 size={14} />}
                Link to Project
              </button>
            </div>
            {currentProject?.seriesId ? (
              <span className="mt-1 block text-xs text-emerald-600 dark:text-emerald-300">
                Linked to series: {currentProject.seriesId}
                {linkedSeriesName
                  ? ` (${linkedSeriesName})`
                  : ' (series not created yet)'}
              </span>
            ) : (
              <span className="mt-1 block text-xs text-gray-400 dark:text-gray-500">
                Not linked to a project series
              </span>
            )}
            {linkMessage && (
              <span className="mt-1 block text-xs text-gray-500 dark:text-gray-400">{linkMessage}</span>
            )}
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
              title="Load a character-qa-xlsx-to-json.ts review JSON directly into the panel below, skipping the AI extraction job"
              className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-md border border-gray-300 px-2.5 text-sm font-medium text-gray-700 disabled:cursor-not-allowed disabled:opacity-50 dark:border-gray-600 dark:text-gray-200"
            >
              <FileUp size={14} />
              Load Review JSON
            </button>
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
            setActiveJob((prev) => (prev ? { ...prev, proposals: [] } : prev));
          }}
          onError={setError}
        />
      ) : null}

      {seriesId.trim() && (
        <MasterPromotionReviewPanel
          seriesId={seriesId.trim()}
          disabled={!currentProjectId}
          onCommitted={(proposal) =>
            setApprovalMessage(`Promoted "${proposal.attributeName}" to master for ${proposal.characterName}.`)
          }
          onError={setError}
        />
      )}
    </div>
  );
}
