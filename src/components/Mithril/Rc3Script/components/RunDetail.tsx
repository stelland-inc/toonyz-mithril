"use client";

import { useMemo, useState } from "react";
import { CheckCircle, Loader2 } from "lucide-react";
import { Button } from "@/components/shadcnUI/Button";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import { isRc3ScriptApproved, isRc3ScriptApprovedEarlier, Rc3ApprovalError } from "../../services/firestore/rc3Runs";
import { ApproveAnyway } from "./ApproveAnyway";
import { FidelityContractPanel } from "./FidelityContractPanel";
import { Rc3Progress } from "./Rc3Progress";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import type { IdConverterEntity, Rc3Call, Rc3Issue, Rc3Run, Rc3RunStatus } from "../../services/firestore/types";
import { rc3CallUrl } from "../utils/brief";
import { glossaryGaps } from "../utils/sheets";
import { useRc3AutoStart } from "../hooks/useRc3AutoStart";
import { rc3ApproveLabel } from "../utils/autoStart";
import { GlossaryGaps } from "./GlossaryGaps";
import { DirectionSection } from "./DirectionSection";
import { ScriptBeatEditor } from "./ScriptBeatEditor";

const STATUS_KEYS: Record<Rc3RunStatus, TranslationKey> = {
  running: "rc3_script_status_running",
  blocked: "rc3_script_status_blocked",
  failed: "rc3_script_status_failed",
  ready: "rc3_script_status_ready",
};

const STATUS_STYLES: Record<Rc3RunStatus, string> = {
  running: "bg-blue-100 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300",
  blocked: "bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300",
  failed: "bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300",
  ready: "bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300",
};

const CALL_STAGE_KEYS: Record<Rc3Call["stage"], TranslationKey> = {
  rc3_story_understanding: "rc3_script_call_story",
  rc3_adaptation_script: "rc3_script_call_script",
};

function IssueList({ title, issues }: { title: string; issues: Rc3Issue[] }) {
  if (issues.length === 0) return null;
  return (
    <section className="space-y-1">
      <h4 className="text-sm font-bold text-amber-700 dark:text-amber-300">{title}</h4>
      <ul className="space-y-1 text-sm text-gray-700 dark:text-gray-300">
        {issues.map((issue, index) => (
          <li key={`${issue.code}-${index}`} className="rounded border border-amber-200 bg-amber-50 px-3 py-2 dark:border-amber-900 dark:bg-amber-950/30">
            <span className="font-mono text-xs font-bold">{issue.code}</span>{" "}
            <span className="font-mono text-xs text-gray-500">{issue.path}</span>
            <div>{issue.message}</div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function approvedAtLabel(run: Rc3Run): string {
  const at = run.approval?.approvedAt;
  return at && typeof at.toDate === "function" ? at.toDate().toLocaleString() : "";
}

interface RunDetailProps {
  run: Rc3Run;
  onApprove: (run: Rc3Run, reason?: string) => Promise<void>;
  /** Needed for the Direction section (#981), which shows once the script is approved. */
  projectId?: string | null;
  /** The session user, written as the direction approver. */
  approver?: { id: string; name: string } | null;
  /** #991 D5: false when a stepper step hosts this section alone, so it renders no child section. */
  nested?: boolean;
  /** The project glossary (#1013). `null` or empty: nothing to compare, so no gap list. */
  glossary?: IdConverterEntity[] | null;
}

export function RunDetail({ run, onApprove, projectId = null, approver = null, nested = true, glossary = null }: RunDetailProps) {
  const { t } = useLanguage();
  const [view, setView] = useState<"story" | "screenplay" | "edit">("story");
  const [approving, setApproving] = useState(false);
  const [approveError, setApproveError] = useState<string | null>(null);
  // Audit P0.3: the server asked for a reason to approve over check errors that allow it.
  const [needsReason, setNeedsReason] = useState(false);
  // Audit P1.1: the fidelity contract, where the server runs it.
  const config = useRc3Config();

  const { start: startAuto, error: autoError, clearError: clearAutoError } = useRc3AutoStart({ projectId });

  const approved = isRc3ScriptApproved(run);
  const approvedEarlier = isRc3ScriptApprovedEarlier(run);
  // Editing needs a ready run (#995 D8); a run that left ready also drops the tab.
  const canEdit = run.status === "ready" && Boolean(projectId) && run.script !== null;
  const activeView = view === "edit" && !canEdit ? "story" : view;
  const canApprove = run.status === "ready" && run.views !== null && !approved;
  const gaps = useMemo(
    () =>
      run.script
        ? glossaryGaps({ script: run.script, storyPack: run.storyPack, glossary, sourceItemRefs: run.sourceItemRefs })
        : [],
    [run.script, run.storyPack, run.sourceItemRefs, glossary]
  );

  const handleApprove = async (reason?: string) => {
    setApproving(true);
    setApproveError(null);
    clearAutoError();
    try {
      if (reason) await onApprove(run, reason);
      else await onApprove(run);
      setNeedsReason(false);
      // The approval is saved; starting direction is best effort and never undoes it (#1023 R1, R7).
      if (projectId) await startAuto("direction", { runId: run.id });
    } catch (error) {
      console.error("Failed to approve RC3 script:", error);
      if (error instanceof Rc3ApprovalError) {
        setApproveError(error.message);
        setNeedsReason(error.code === "override_reason_required");
      } else {
        setApproveError(t("rc3_script_approve_failed"));
      }
    } finally {
      setApproving(false);
    }
  };

  return (
    <div className="space-y-4 rounded-lg border border-gray-200 p-4 dark:border-gray-700">
      <div className="flex flex-wrap items-center gap-3">
        <span className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${STATUS_STYLES[run.status]}`}>
          {run.status === "running" && <Loader2 className="mr-1 inline h-3 w-3 animate-spin" />}
          {t(STATUS_KEYS[run.status])}
        </span>
        <Rc3Progress progress={run.progress} busy={run.status === "running"} testId="run-progress" />
        {run.model && (
          <span className="text-sm text-gray-600 dark:text-gray-400">
            {t("rc3_script_model")}: <span className="font-mono">{run.model.provider} / {run.model.model}</span>
          </span>
        )}
        {run.previousStateFrom && (
          // Batch 8: 01 read where the previous episode left its characters and props.
          <span className="text-sm text-gray-600 dark:text-gray-400" data-testid="run-previous-state">
            {t("rc3_script_previous_state")}
          </span>
        )}
      </div>

      {run.error && (
        <div className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
          <span className="font-bold">{t("rc3_script_error")}</span>
          {run.error.stage ? <span className="font-mono text-xs"> ({run.error.stage})</span> : null}: {run.error.message}
        </div>
      )}

      <IssueList title={t("rc3_script_story_issues")} issues={run.storyIssues} />
      <IssueList title={t("rc3_script_script_issues")} issues={run.scriptIssues} />

      {run.views && (
        <>
          {run.checkErrors.length > 0 ? (
            <section className="space-y-1">
              <h4 className="text-sm font-bold text-red-700 dark:text-red-300">{t("rc3_script_check_errors")}</h4>
              <ul className="flex flex-wrap gap-2">
                {run.checkErrors.map((code) => {
                  const refs = run.checkErrorRefs?.[code] ?? [];
                  return (
                    <li key={code} className="rounded bg-red-100 px-2 py-0.5 font-mono text-xs text-red-700 dark:bg-red-900/40 dark:text-red-300">
                      <span>{code}</span>
                      {refs.length > 0 && <span className="font-bold"> · {refs.join(", ")}</span>}
                    </li>
                  );
                })}
              </ul>
            </section>
          ) : (
            <p className="text-sm text-green-700 dark:text-green-300">{t("rc3_script_check_clean")}</p>
          )}

          {(run.unnamedSpeakerRepairs?.length ?? 0) > 0 && (
            <p className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-300">
              {interpolate(t("rc3_script_unnamed_speaker_repaired"), {
                beats: run.unnamedSpeakerRepairs!.map((r) => r.beatId).join(", "),
              })}
            </p>
          )}

          <GlossaryGaps gaps={gaps} />

          <div className="space-y-2">
            <div className="flex gap-2">
              {(canEdit ? (["story", "screenplay", "edit"] as const) : (["story", "screenplay"] as const)).map((tab) => (
                <Button
                  key={tab}
                  variant={activeView === tab ? "default" : "outline"}
                  className="h-auto px-3 py-1 text-sm"
                  onClick={() => setView(tab)}
                >
                  {t(
                    tab === "story"
                      ? "rc3_script_view_story"
                      : tab === "screenplay"
                        ? "rc3_script_view_screenplay"
                        : "rc3_script_edit_tab"
                  )}
                </Button>
              ))}
            </div>
            {config?.fidelityContract && projectId && (
              <FidelityContractPanel
                projectId={projectId}
                partIndex={run.source?.partIndex ?? 0}
                runId={run.id}
                editorName={approver?.name ?? ""}
                scriptDigest={run.views?.scriptDigest}
              />
            )}
            {activeView === "edit" && projectId ? (
              <ScriptBeatEditor run={run} projectId={projectId} />
            ) : (
              <pre className="max-h-[28rem] overflow-auto whitespace-pre-wrap rounded bg-gray-50 p-3 text-sm text-gray-800 dark:bg-gray-900 dark:text-gray-200">
                {activeView === "story" ? run.views.story : run.views.screenplay}
              </pre>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-3">
            {approved && run.approval ? (
              <span className="inline-flex items-center gap-2 text-sm font-medium text-green-700 dark:text-green-300">
                <CheckCircle className="h-4 w-4" />
                {interpolate(t("rc3_script_approved_by"), {
                  name: run.approval.approvedBy.name,
                  time: approvedAtLabel(run),
                })}
              </span>
            ) : (
              canApprove && (
                <Button className="h-auto gap-2 px-4 py-1.5 text-sm" onClick={() => handleApprove()} disabled={approving}>
                  {approving ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle className="h-4 w-4" />}
                  {t(projectId ? rc3ApproveLabel("script").key : "rc3_script_approve")}
                </Button>
              )
            )}
            {approvedEarlier && (
              <span role="status" className="text-sm font-medium text-amber-700 dark:text-amber-300">
                {t("rc3_script_edit_approve_again")}
              </span>
            )}
            {approveError && <span className="text-sm text-red-600 dark:text-red-400">{approveError}</span>}
            {needsReason && !approved && (
              <ApproveAnyway testId="script-approve-anyway" busy={approving} onApprove={(reason) => handleApprove(reason)} />
            )}
            {autoError && autoError.code === "sheets_missing" ? (
              // Batch 2: direction waits for the sheets instead of starting with none.
              <span role="status" className="text-sm text-amber-700 dark:text-amber-300" data-testid="direction-waits-for-sheets">
                {t("rc3_auto_start_waits_for_sheets")}
              </span>
            ) : (
              autoError && (
                <span role="alert" className="text-sm text-red-600 dark:text-red-400">
                  {interpolate(t("rc3_auto_start_failed"), {
                    stage: t("rc3_direction_step_title"),
                    code: autoError.message || autoError.code,
                    step: t("rc3_step_pick_direction"),
                  })}
                </span>
              )
            )}
          </div>
        </>
      )}

      {nested && approved && projectId && <DirectionSection projectId={projectId} run={run} approver={approver} />}

      {run.calls.length > 0 && (
        <section className="space-y-1">
          <h4 className="text-sm font-bold text-gray-700 dark:text-gray-300">{t("rc3_script_calls")}</h4>
          <ul className="space-y-1 text-sm text-gray-600 dark:text-gray-400">
            {run.calls.map((call) => {
              const url = rc3CallUrl(call.s3Key);
              return (
                <li key={call.s3Key} className="flex flex-wrap items-center gap-3">
                  <span>{t(CALL_STAGE_KEYS[call.stage])}</span>
                  <span className="font-mono text-xs">{call.promptVersion}</span>
                  <span className="font-mono text-xs">{(call.latencyMs / 1000).toFixed(1)}s</span>
                  {call.usage && <span className="font-mono text-xs">{call.usage.totalTokens} tok</span>}
                  {call.status === "failed" && (
                    <span className="text-xs font-bold text-red-600 dark:text-red-400">{t("rc3_script_call_failed")}</span>
                  )}
                  {url && (
                    <a href={url} target="_blank" rel="noreferrer" className="text-xs text-blue-600 underline dark:text-blue-400">
                      {t("rc3_script_call_open")}
                    </a>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </div>
  );
}
