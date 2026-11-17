"use client";

import { useEffect, useMemo, useState } from "react";
import { CheckCircle, Loader2 } from "lucide-react";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import {
  isRc3ScriptApproved,
  isRc3ScriptApprovedEarlier,
  rc3MissingSheets,
  saveRc3SceneText,
  subscribeToRc3Directions,
} from "../../services/firestore/rc3Runs";
import type { IdConverterEntity, Rc3Call, Rc3Direction, Rc3Issue, Rc3Run, Rc3RunStatus } from "../../services/firestore/types";
import { rc3CallUrl } from "../utils/brief";
import { glossaryGaps } from "../utils/sheets";
import { useRc3AutoStart } from "../hooks/useRc3AutoStart";
import { useRc3SheetDocs } from "../hooks/useRc3SheetDocs";
import { rc3ApproveLabel, rc3HasCurrentDirection } from "../utils/autoStart";
import { GlossaryGaps } from "./GlossaryGaps";
import { DirectionSection } from "./DirectionSection";
import { ScriptBeatEditor } from "./ScriptBeatEditor";
import { SceneTextPanel, sceneTextOptions } from "./SceneTextPanel";

const STATUS_KEYS: Record<Rc3RunStatus, TranslationKey> = {
  running: "rc3_script_status_running",
  blocked: "rc3_script_status_blocked",
  failed: "rc3_script_status_failed",
  ready: "rc3_script_status_ready",
};

const STATUS_STYLES: Record<Rc3RunStatus, string> = {
  running: "bg-brand/15 text-brand-strong",
  blocked: "bg-status-draft/15 text-status-draft",
  failed: "bg-status-failed/15 text-status-failed",
  ready: "bg-status-completed/15 text-status-completed",
};

const CALL_STAGE_KEYS: Record<Rc3Call["stage"], TranslationKey> = {
  rc3_story_understanding: "rc3_script_call_story",
  rc3_adaptation_script: "rc3_script_call_script",
};

function IssueList({ title, issues }: { title: string; issues: Rc3Issue[] }) {
  if (issues.length === 0) return null;
  return (
    <section className="space-y-1">
      <h4 className="text-sm font-bold text-status-draft">{title}</h4>
      <ul className="space-y-1 text-sm text-ink-muted">
        {issues.map((issue, index) => (
          <li key={`${issue.code}-${index}`} className="rounded border px-3 py-2 border-status-draft/30 bg-status-draft/10">
            <span className="font-mono text-xs font-bold">{issue.code}</span>{" "}
            <span className="font-mono text-xs text-ink-subtle">{issue.path}</span>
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
  onApprove: (run: Rc3Run) => Promise<void>;
  /** Needed for the Direction section (#981), which shows once the script is approved. */
  projectId?: string | null;
  /** The session user, written as the direction approver. */
  approver?: { id: string; name: string } | null;
  /** #991 D5: false when a stepper step hosts this section alone, so it renders no child section. */
  nested?: boolean;
  /** The project glossary (#1013). `null` or empty: nothing to compare, so no gap list. */
  glossary?: IdConverterEntity[] | null;
  /** #1030 R8: open the beat editor on this beat ("Shorten the line" from the video step). */
  focusBeatId?: string | null;
  onFocusDone?: () => void;
}

export function RunDetail({
  run,
  onApprove,
  projectId = null,
  approver = null,
  nested = true,
  glossary = null,
  focusBeatId = null,
  onFocusDone,
}: RunDetailProps) {
  const { t } = useLanguage();
  // #1030 R8: a beat to shorten opens the edit view straight away.
  const [view, setView] = useState<"story" | "screenplay" | "edit">(focusBeatId ? "edit" : "story");
  useEffect(() => {
    if (focusBeatId) setView("edit");
  }, [focusBeatId]);
  const [approving, setApproving] = useState(false);
  const [approveError, setApproveError] = useState<string | null>(null);
  // Approval saved but Direction waits for sheets (#1025 R6): count of what is missing.
  const [waitingCount, setWaitingCount] = useState<number | null>(null);

  const { start: startAuto, error: autoError, clearError: clearAutoError } = useRc3AutoStart({ projectId });

  const sheetDocs = useRc3SheetDocs(projectId);
  // #1027 S17: a direction that still fits the script covers a re-approval, so the label is plain.
  const [directions, setDirections] = useState<Rc3Direction[]>([]);
  useEffect(() => {
    setDirections([]);
    if (!projectId) return;
    return subscribeToRc3Directions(projectId, run.id, setDirections);
  }, [projectId, run.id]);
  // The same test the backend applies; empty while the sheet docs load, so the label fails open.
  const missingCount = useMemo(() => {
    if (!sheetDocs.loaded) return 0;
    const missing = rc3MissingSheets(run.script, sheetDocs.props, sheetDocs.backgrounds);
    return missing.characters.length + missing.locations.length;
  }, [sheetDocs, run.script]);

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

  const sceneTextChoices = useMemo(
    () => sceneTextOptions({ script: run.script, sourceItemRefs: run.sourceItemRefs, sceneText: run.sceneText }),
    [run.script, run.sourceItemRefs, run.sceneText]
  );

  const approveSpec = rc3ApproveLabel("script", { missingCount, hasCurrentDirection: rc3HasCurrentDirection(directions, run) });
  const approveLabel = approveSpec.params ? interpolate(t(approveSpec.key), approveSpec.params) : t(approveSpec.key);

  const handleApprove = async () => {
    setApproving(true);
    setApproveError(null);
    clearAutoError();
    setWaitingCount(null);
    try {
      await onApprove(run);
      // The approval is saved; starting direction is best effort and never undoes it (#1023 R1, R7).
      if (projectId) {
        const result = await startAuto("direction", { runId: run.id });
        if (result.started === false && result.reason === "waiting") {
          setWaitingCount(result.missing.characters.length + result.missing.locations.length);
        }
      }
    } catch (error) {
      console.error("Failed to approve RC3 script:", error);
      setApproveError(t("rc3_script_approve_failed"));
    } finally {
      setApproving(false);
    }
  };

  return (
    <div className="space-y-4 rounded-lg border p-4 border-line">
      <div className="flex flex-wrap items-center gap-3">
        <span className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${STATUS_STYLES[run.status]}`}>
          {run.status === "running" && <Loader2 className="mr-1 inline h-3 w-3 animate-spin" />}
          {t(STATUS_KEYS[run.status])}
        </span>
        {run.model && (
          <span className="text-sm text-ink-muted">
            {t("rc3_script_model")}: <span className="font-mono">{run.model.provider} / {run.model.model}</span>
          </span>
        )}
      </div>

      {run.error && (
        <div className="rounded border px-3 py-2 text-sm border-status-failed/30 bg-status-failed/10 text-status-failed">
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
              <h4 className="text-sm font-bold text-status-failed">{t("rc3_script_check_errors")}</h4>
              <ul className="flex flex-wrap gap-2">
                {run.checkErrors.map((code) => {
                  const refs = run.checkErrorRefs?.[code] ?? [];
                  return (
                    <li key={code} className="rounded px-2 py-0.5 font-mono text-xs bg-status-failed/15 text-status-failed">
                      <span>{code}</span>
                      {refs.length > 0 && <span className="font-bold"> · {refs.join(", ")}</span>}
                    </li>
                  );
                })}
              </ul>
            </section>
          ) : (
            <p className="text-sm text-status-completed">{t("rc3_script_check_clean")}</p>
          )}

          {(run.unnamedSpeakerRepairs?.length ?? 0) > 0 && (
            <p className="rounded border px-3 py-2 text-sm border-status-draft/30 bg-status-draft/10 text-status-draft">
              {interpolate(t("rc3_script_unnamed_speaker_repaired"), {
                beats: run.unnamedSpeakerRepairs!.map((r) => r.beatId).join(", "),
              })}
            </p>
          )}

          <GlossaryGaps gaps={gaps} />

          {/* Only a run the backend wrote `sceneText` for (gate ON, #1037). */}
          {Array.isArray(run.sceneText) && projectId && (
            <SceneTextPanel
              entries={run.sceneText}
              beats={sceneTextChoices.beats}
              items={sceneTextChoices.items}
              disabled={!canEdit}
              onChange={(entries) => void saveRc3SceneText(projectId, run.id, entries)}
            />
          )}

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
            {activeView === "edit" && projectId ? (
              <ScriptBeatEditor run={run} projectId={projectId} focusBeatId={focusBeatId} onFocusDone={onFocusDone} />
            ) : (
              <pre className="max-h-[28rem] overflow-auto whitespace-pre-wrap rounded p-3 text-sm bg-surface-raised text-ink">
                {activeView === "story" ? run.views.story : run.views.screenplay}
              </pre>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-3">
            {approved && run.approval ? (
              <span className="inline-flex items-center gap-2 text-sm font-medium text-status-completed">
                <CheckCircle className="h-4 w-4" />
                {interpolate(t("rc3_script_approved_by"), {
                  name: run.approval.approvedBy.name,
                  time: approvedAtLabel(run),
                })}
              </span>
            ) : (
              canApprove && (
                <Button className="h-auto gap-2 px-4 py-1.5 text-sm" onClick={handleApprove} disabled={approving}>
                  {approving ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle className="h-4 w-4" />}
                  {projectId ? approveLabel : t("rc3_script_approve")}
                </Button>
              )
            )}
            {approvedEarlier && (
              <span role="status" className="text-sm font-medium text-status-draft">
                {t("rc3_script_edit_approve_again")}
              </span>
            )}
            {approveError && <span className="text-sm text-status-failed">{approveError}</span>}
            {waitingCount !== null && (
              <span role="status" className="text-sm font-medium text-status-draft">
                {interpolate(t("rc3_direction_waits_for_sheets"), { count: waitingCount })}
              </span>
            )}
            {autoError && (
              <span role="alert" className="text-sm text-status-failed">
                {interpolate(t("rc3_auto_start_failed"), {
                  stage: t("rc3_direction_step_title"),
                  code: autoError.code,
                  step: t("rc3_step_pick_direction"),
                })}
              </span>
            )}
          </div>
        </>
      )}

      {nested && approved && projectId && <DirectionSection projectId={projectId} run={run} approver={approver} />}

      {run.calls.length > 0 && (
        <section className="space-y-1">
          <h4 className="text-sm font-bold text-ink-muted">{t("rc3_script_calls")}</h4>
          <ul className="space-y-1 text-sm text-ink-muted">
            {run.calls.map((call) => {
              const url = rc3CallUrl(call.s3Key);
              return (
                <li key={call.s3Key} className="flex flex-wrap items-center gap-3">
                  <span>{t(CALL_STAGE_KEYS[call.stage])}</span>
                  <span className="font-mono text-xs">{call.promptVersion}</span>
                  <span className="font-mono text-xs">{(call.latencyMs / 1000).toFixed(1)}s</span>
                  {call.usage && <span className="font-mono text-xs">{call.usage.totalTokens} tok</span>}
                  {call.status === "failed" && (
                    <span className="text-xs font-bold text-status-failed">{t("rc3_script_call_failed")}</span>
                  )}
                  {url && (
                    <a href={url} target="_blank" rel="noreferrer" className="text-xs underline text-brand-strong">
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
