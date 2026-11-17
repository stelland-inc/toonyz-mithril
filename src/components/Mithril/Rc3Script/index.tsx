"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Loader2, Play } from "lucide-react";
import { useMithril } from "../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { useMithrilAuth } from "../auth/MithrilAuthContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { Button } from "@/components/shadcnUI/Button";
import { Input } from "@/components/shadcnUI/Input";
import { Textarea } from "@/components/shadcnUI/Textarea";
import { getChapter } from "../services/firestore";
import { markRc3ScriptApproved, subscribeToRc3Runs } from "../services/firestore/rc3Runs";
import type { Rc3Run } from "../services/firestore/types";
import { useRc3Glossary } from "./hooks/useRc3Glossary";
import { useRc3ScriptOrchestrator, type Rc3ScriptJobUpdate } from "./hooks/useRc3ScriptOrchestrator";
import { RunDetail } from "./components/RunDetail";
import { buildBrief, DEFAULT_BRIEF_FORM, isRc3VoiceoverEnabled, type Rc3BriefForm } from "./utils/brief";
import { isRc3Enabled } from "@/lib/rc3/rc3Enabled";
import { formatRc3RunTag, rc3RunTags } from "./utils/runLabel";

type ProviderChoice = "" | "gemini" | "anthropic";

const FIELD_CLASS =
  "w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm text-gray-900 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-100";

/**
 * RC3 Script (#980): admin-only `visibility: 'tool'` stage. Runs RC3 prompts 01 (story
 * understanding) and 02 (adaptation script) on one source part, shows the checked result as
 * synopsis + screenplay, and lets the PD approve the script. Additive: nothing here reads or
 * writes Story Adaptation data.
 */
export default function Rc3Script({ nested = true }: { nested?: boolean } = {}) {
  const { storySplitter, isStageSkipped, rc3Selection, setRc3Selection } = useMithril();
  const { currentProjectId } = useProject();
  const glossary = useRc3Glossary(currentProjectId);
  const { user } = useMithrilAuth();
  // #991: the kill-switch gates every load and subscription, not just the render.
  const rc3Allowed = isRc3Enabled();
  const { t } = useLanguage();

  const [splitParts, setSplitParts] = useState<string[]>([]);
  // Starts from the part picked earlier in this project, so coming back to the step keeps it.
  const [partIndex, setPartIndex] = useState(rc3Selection.partIndex ?? 0);
  const [form, setForm] = useState<Rc3BriefForm>(DEFAULT_BRIEF_FORM);
  const [provider, setProvider] = useState<ProviderChoice>("");
  const [runs, setRuns] = useState<Rc3Run[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [jobError, setJobError] = useState<string | null>(null);

  // Same source as Story Adaptation: the Story Splitter parts, or the chapter when the
  // splitter is skipped.
  useEffect(() => {
    if (!rc3Allowed) return;
    const loadParts = async () => {
      if (isStageSkipped(2)) {
        if (!currentProjectId) {
          setSplitParts([]);
          return;
        }
        try {
          const chapter = await getChapter(currentProjectId);
          setSplitParts(chapter?.content ? [chapter.content] : []);
        } catch (err) {
          console.error("Failed to load chapter:", err);
          setSplitParts([]);
        }
        return;
      }
      const parts = storySplitter.result?.parts;
      setSplitParts(parts && parts.length > 0 ? parts.map((part) => part.text) : []);
    };
    loadParts();
  }, [rc3Allowed, storySplitter.result, isStageSkipped, currentProjectId]);

  // Another project: its selection starts empty, so the part starts at the first one too.
  const projectRef = useRef(currentProjectId);
  useEffect(() => {
    if (projectRef.current === currentProjectId) return;
    projectRef.current = currentProjectId;
    setPartIndex(0);
    setSelectedRunId(null);
  }, [currentProjectId]);

  useEffect(() => {
    if (!rc3Allowed || !currentProjectId) {
      setRuns([]);
      return;
    }
    return subscribeToRc3Runs(currentProjectId, setRuns);
  }, [rc3Allowed, currentProjectId]);

  const handleJobUpdate = useCallback((update: Rc3ScriptJobUpdate) => {
    if (update.status === "failed" || update.status === "cancelled") {
      setJobError(update.error ?? update.status);
    }
  }, []);

  const { submitJob, cancelJob, pendingCompletedUpdates, clearPendingUpdates } = useRc3ScriptOrchestrator({
    projectId: currentProjectId,
    onJobUpdate: handleJobUpdate,
    enabled: rc3Allowed,
  });

  // Jobs that finished while this page was closed: apply once, then clear.
  useEffect(() => {
    if (pendingCompletedUpdates.length === 0) return;
    pendingCompletedUpdates.forEach(handleJobUpdate);
    clearPendingUpdates();
  }, [pendingCompletedUpdates, handleJobUpdate, clearPendingUpdates]);

  // Numbered against every run so labels match the stepper pickers; listed for the picked part
  // only. A run with no part on its doc (none are written that way today) shows under every part.
  const runTags = useMemo(() => rc3RunTags(runs), [runs]);
  const partRuns = useMemo(
    () =>
      runs.filter((run) => {
        const runPart = run.source?.partIndex ?? null;
        return runPart === null || runPart === partIndex;
      }),
    [runs, partIndex]
  );
  const selectedRun = partRuns.find((run) => run.id === selectedRunId) ?? partRuns[0] ?? null;

  // A new part is a new choice: later steps drop their picks and default to this part's newest
  // approved run (#991 D6 + part default).
  const handlePartChange = (next: number) => {
    setPartIndex(next);
    setSelectedRunId(null);
    setRc3Selection({ partIndex: next, runId: null, directionId: null, storyboardId: null });
  };
  // Running or approving on a part also tells later steps which part is in use, for a user who
  // never touched the dropdown.
  const rememberPart = () => {
    if (rc3Selection.partIndex !== partIndex) setRc3Selection({ partIndex });
  };
  const sourceText = splitParts[partIndex] ?? "";
  const canRun = !submitting && sourceText.trim().length > 0;

  const handleRun = async () => {
    setSubmitting(true);
    setSubmitError(null);
    setJobError(null);
    rememberPart();
    const response = await submitJob({
      text: sourceText,
      partIndex,
      brief: buildBrief(form),
      llmProvider: provider === "" ? undefined : provider,
    });
    setSubmitting(false);
    if (!response.success) {
      setSubmitError(response.error ?? "");
      return;
    }
    if (response.jobId) setSelectedRunId(response.jobId);
  };

  const handleApprove = async (run: Rc3Run, reason?: string) => {
    if (!currentProjectId || !user || !run.views) return;
    rememberPart();
    const approver = { id: user.id, name: user.displayName || user.email };
    if (reason) await markRc3ScriptApproved(currentProjectId, run.id, run.views.scriptDigest, approver, reason);
    else await markRc3ScriptApproved(currentProjectId, run.id, run.views.scriptDigest, approver);
  };

  if (!isRc3Enabled()) {
    return (
      <div className="p-6 text-sm text-gray-600 dark:text-gray-400">{t("rc3_script_disabled")}</div>
    );
  }

  return (
    <div className="mx-auto w-full max-w-6xl space-y-6">
      <div className="flex items-center gap-3">
        <h2 className="text-xl font-bold text-gray-900 dark:text-gray-100">{t("rc3_script_title")}</h2>
      </div>

      <section className="space-y-4 rounded-lg border border-gray-200 p-4 dark:border-gray-700">
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="space-y-1 text-sm">
            <span className="font-medium text-gray-700 dark:text-gray-300">{t("rc3_script_source")}</span>
            <select
              className={FIELD_CLASS}
              value={partIndex}
              onChange={(event) => handlePartChange(Number(event.target.value))}
              disabled={splitParts.length === 0}
            >
              {splitParts.map((_, index) => (
                <option key={index} value={index}>
                  {interpolate(t("rc3_script_source_part"), { n: index + 1 })}
                </option>
              ))}
            </select>
          </label>

          <label className="space-y-1 text-sm">
            <span className="font-medium text-gray-700 dark:text-gray-300">{t("rc3_script_provider")}</span>
            <select
              className={FIELD_CLASS}
              value={provider}
              onChange={(event) => setProvider(event.target.value as ProviderChoice)}
            >
              <option value="">{t("rc3_script_provider_default")}</option>
              <option value="gemini">Gemini</option>
              <option value="anthropic">Anthropic</option>
            </select>
          </label>

          <label className="space-y-1 text-sm">
            <span className="font-medium text-gray-700 dark:text-gray-300">{t("rc3_script_purpose")}</span>
            <Input value={form.purpose} onChange={(event) => setForm({ ...form, purpose: event.target.value })} />
          </label>

          <label className="space-y-1 text-sm">
            <span className="font-medium text-gray-700 dark:text-gray-300">{t("rc3_script_target_duration")}</span>
            <Input
              type="number"
              min={1}
              value={form.targetDurationSec}
              onChange={(event) =>
                setForm({ ...form, targetDurationSec: Math.max(1, Number(event.target.value) || 1) })
              }
            />
          </label>

          <label className="space-y-1 text-sm sm:col-span-2">
            <span className="font-medium text-gray-700 dark:text-gray-300">{t("rc3_script_style")}</span>
            <Input value={form.style} onChange={(event) => setForm({ ...form, style: event.target.value })} />
          </label>

          <label className="space-y-1 text-sm sm:col-span-2">
            <span className="font-medium text-gray-700 dark:text-gray-300">{t("rc3_script_conditions")}</span>
            <Textarea
              rows={4}
              value={form.productionConditions}
              onChange={(event) => setForm({ ...form, productionConditions: event.target.value })}
            />
            <span className="block text-xs text-gray-500 dark:text-gray-400">{t("rc3_script_conditions_hint")}</span>
          </label>

          {isRc3VoiceoverEnabled() && (
            // Audio V6: narration is optional per run.
            <label className="flex items-center gap-2 text-sm sm:col-span-2">
              <input
                type="checkbox"
                data-testid="rc3-allow-voiceover"
                checked={Boolean(form.allowVoiceover)}
                onChange={(event) => setForm({ ...form, allowVoiceover: event.target.checked })}
              />
              <span className="font-medium text-gray-700 dark:text-gray-300">{t("rc3_script_allow_voiceover")}</span>
              <span className="text-xs text-gray-500 dark:text-gray-400">{t("rc3_script_allow_voiceover_hint")}</span>
            </label>
          )}
        </div>

        {splitParts.length === 0 && (
          <p className="text-sm text-amber-700 dark:text-amber-300">{t("rc3_script_no_source")}</p>
        )}

        <div className="flex flex-wrap items-center gap-3">
          <Button className="h-auto gap-2 px-4 py-2 text-sm" onClick={handleRun} disabled={!canRun}>
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
            {submitting ? t("rc3_script_running") : t("rc3_script_run")}
          </Button>
          {selectedRun?.status === "running" && (
            <Button
              variant="outline"
              className="h-auto px-3 py-2 text-sm"
              onClick={() => cancelJob(selectedRun.jobId)}
            >
              {t("rc3_script_cancel")}
            </Button>
          )}
          {submitError && <span className="text-sm text-red-600 dark:text-red-400">{submitError}</span>}
          {jobError && (
            <span className="text-sm text-red-600 dark:text-red-400">
              {t("rc3_script_job_failed")}: {jobError}
            </span>
          )}
        </div>
      </section>

      <section className="space-y-3">
        <h3 className="text-lg font-bold text-gray-900 dark:text-gray-100">{t("rc3_script_runs")}</h3>
        {partRuns.length === 0 ? (
          <p className="text-sm text-gray-500 dark:text-gray-400">{t("rc3_script_no_runs")}</p>
        ) : (
          <>
            <div className="flex flex-wrap gap-2">
              {partRuns.map((run) => (
                <Button
                  key={run.id}
                  variant={run.id === selectedRun?.id ? "default" : "outline"}
                  className="h-auto px-3 py-1 font-mono text-xs"
                  onClick={() => setSelectedRunId(run.id)}
                >
                  {formatRc3RunTag(runTags[run.id], (n) => interpolate(t("rc3_script_source_part"), { n }))}
                </Button>
              ))}
            </div>
            {selectedRun && (
              <RunDetail
                key={selectedRun.id}
                run={selectedRun}
                onApprove={handleApprove}
                projectId={currentProjectId}
                glossary={glossary}
                nested={nested}
                approver={user ? { id: user.id, name: user.displayName || user.email } : null}
              />
            )}
          </>
        )}
      </section>
    </div>
  );
}
