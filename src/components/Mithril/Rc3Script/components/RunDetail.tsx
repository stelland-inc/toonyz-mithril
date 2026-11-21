"use client";

import { useMemo, useState } from "react";
import { BadgeCheck, CheckCircle, Cpu, ExternalLink, Loader2, ShieldCheck } from "lucide-react";
import { Disclosure, DocumentView, Panel, SegmentTabs, StatusPill, type StatusTone } from "@/features/studio/Workspace";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import { isRc3ScriptApproved, isRc3ScriptApprovedEarlier, Rc3ApprovalError, rc3MissingSheets } from "../../services/firestore/rc3Runs";
import { ApproveAnyway } from "./ApproveAnyway";
import { FidelityContractPanel } from "./FidelityContractPanel";
import { Rc3Progress } from "./Rc3Progress";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import type { IdConverterEntity, Rc3Call, Rc3Issue, Rc3Run, Rc3RunStatus } from "../../services/firestore/types";
import { rc3CallUrl } from "../utils/brief";
import { glossaryGaps } from "../utils/sheets";
import type { OutdatedReason, SourceMatch } from "../utils/sourceVersion";
import { useRc3AutoStart } from "../hooks/useRc3AutoStart";
import { useRc3SheetDocs } from "../hooks/useRc3SheetDocs";
import { rc3ApproveLabel } from "../utils/autoStart";
import { GlossaryGaps } from "./GlossaryGaps";
import { SourceChecks } from "./SourceChecks";
import { DirectionSection } from "./DirectionSection";
import { ScriptBeatEditor } from "./ScriptBeatEditor";

const STATUS_KEYS: Record<Rc3RunStatus, TranslationKey> = {
  running: "rc3_script_status_running",
  blocked: "rc3_script_status_blocked",
  failed: "rc3_script_status_failed",
  ready: "rc3_script_status_ready",
};

const STATUS_TONES: Record<Rc3RunStatus, StatusTone> = {
  running: "running",
  blocked: "blocked",
  failed: "failed",
  ready: "ready",
};

const CALL_STAGE_KEYS: Record<Rc3Call["stage"], TranslationKey> = {
  rc3_story_understanding: "rc3_script_call_story",
  rc3_adaptation_script: "rc3_script_call_script",
};

function IssueList({ title, issues }: { title: string; issues: Rc3Issue[] }) {
  if (issues.length === 0) return null;
  return (
    <section className="space-y-2">
      <h4 className="text-xs font-semibold uppercase tracking-[0.08em] text-status-draft">{title}</h4>
      <ul className="space-y-2 text-sm text-ink-muted">
        {issues.map((issue, index) => (
          <li key={`${issue.code}-${index}`} className="rounded-xl border border-status-draft/25 bg-status-draft/[0.07] px-3 py-2.5">
            <span className="font-mono text-xs font-semibold text-status-draft">{issue.code}</span>{" "}
            <span className="font-mono text-xs text-ink-subtle">{issue.path}</span>
            <div className="mt-1 leading-relaxed text-ink">{issue.message}</div>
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
  /** Audit RC3-03: whether the run was written from the applied story. An outdated run cannot be approved, so no
   *  paid Direction starts from it; the backend refuses it too. */
  sourceMatch?: SourceMatch;
  /** UX follow-up (21 Nov): why the run is outdated, so a glossary-only change is named as such. */
  outdatedReason?: OutdatedReason;
}

export function RunDetail({
  run,
  onApprove,
  projectId = null,
  approver = null,
  nested = true,
  glossary = null,
  sourceMatch,
  outdatedReason,
}: RunDetailProps) {
  const { t } = useLanguage();
  const [view, setView] = useState<"story" | "screenplay" | "edit">("story");
  const [approving, setApproving] = useState(false);
  const [approveError, setApproveError] = useState<string | null>(null);
  // Audit P0.3: the server asked for a reason to approve over check errors that allow it.
  const [needsReason, setNeedsReason] = useState(false);
  // Audit P1.1: the fidelity contract, where the server runs it.
  const config = useRc3Config();
  // Approval saved but Direction waits for sheets (#1025 R6): count of what is missing.
  const [waitingCount, setWaitingCount] = useState<number | null>(null);

  const { start: startAuto, error: autoError, clearError: clearAutoError } = useRc3AutoStart({ projectId });

  const sheetDocs = useRc3SheetDocs(projectId);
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
  const outdated = sourceMatch === "outdated";
  const canApprove = run.status === "ready" && run.views !== null && !approved && !outdated;
  const gaps = useMemo(
    () =>
      run.script
        ? glossaryGaps({ script: run.script, storyPack: run.storyPack, glossary, sourceItemRefs: run.sourceItemRefs })
        : [],
    [run.script, run.storyPack, run.sourceItemRefs, glossary]
  );

  const approveSpec = rc3ApproveLabel("script", { missingCount });
  const approveLabel = approveSpec.params ? interpolate(t(approveSpec.key), approveSpec.params) : t(approveSpec.key);

  const handleApprove = async (reason?: string) => {
    setApproving(true);
    setApproveError(null);
    clearAutoError();
    setWaitingCount(null);
    try {
      if (reason) await onApprove(run, reason);
      else await onApprove(run);
      setNeedsReason(false);
      // The approval is saved; starting direction is best effort and never undoes it (#1023 R1, R7).
      if (projectId) {
        const result = await startAuto("direction", { runId: run.id });
        if (result.started === false && result.reason === "waiting") {
          setWaitingCount(result.missing.characters.length + result.missing.locations.length);
        }
      }
    } catch (error) {
      console.error("Failed to approve RC3 script:", error);
      if (error instanceof Rc3ApprovalError) {
        // Audit N4: the server refuses a script of an earlier story or glossary; say so in the producer's language.
        setApproveError(
          error.code === "script_source_outdated"
            ? t("rc3_script_outdated_no_approve")
            : error.code === "script_glossary_outdated"
              ? t("rc3_script_outdated_glossary_no_approve")
              : error.message
        );
        setNeedsReason(error.code === "override_reason_required");
      } else {
        setApproveError(t("rc3_script_approve_failed"));
      }
    } finally {
      setApproving(false);
    }
  };

  const views = canEdit ? (["story", "screenplay", "edit"] as const) : (["story", "screenplay"] as const);
  const viewLabel = (tab: "story" | "screenplay" | "edit") =>
    t(tab === "story" ? "rc3_script_view_story" : tab === "screenplay" ? "rc3_script_view_screenplay" : "rc3_script_edit_tab");
  const hasChecks =
    Boolean(run.views) ||
    run.storyIssues.length > 0 ||
    run.scriptIssues.length > 0 ||
    (run.sourceChecks?.findings?.length ?? 0) > 0 ||
    (run.sourceChecks?.failed?.length ?? 0) > 0;
  const gapIds = useMemo(() => new Set(gaps.map((g) => g.id)), [gaps]);

  return (
    <div className="space-y-5">
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_19rem]">
        {/* The document */}
        <section className="min-w-0 space-y-4 rounded-3xl border border-line bg-surface-raised/40 p-5 shadow-card">
          <div className="flex flex-wrap items-center gap-3">
            <StatusPill tone={STATUS_TONES[run.status]}>{t(STATUS_KEYS[run.status])}</StatusPill>
            <Rc3Progress progress={run.progress} busy={run.status === "running"} testId="run-progress" />
            {run.previousStateFrom && (
              // Batch 8: 01 read where the previous episode left its characters and props.
              <span className="text-xs text-ink-muted" data-testid="run-previous-state">
                {t("rc3_script_previous_state")}
              </span>
            )}
          </div>

          {run.error && (
            <div className="rounded-2xl border border-status-failed/30 bg-status-failed/10 px-4 py-3 text-sm text-status-failed">
              <span className="font-semibold">{t("rc3_script_error")}</span>
              {run.error.stage ? <span className="font-mono text-xs"> ({run.error.stage})</span> : null}: {run.error.message}
            </div>
          )}

          {run.views && (
            <div className="space-y-4">
              <SegmentTabs items={views.map((tab) => ({ id: tab, label: viewLabel(tab) }))} value={activeView} onChange={setView} />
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
                <DocumentView>{activeView === "story" ? run.views.story : run.views.screenplay}</DocumentView>
              )}
            </div>
          )}
        </section>

        {/* Checks, the decision, and what the model did */}
        <aside className="min-w-0 space-y-4">
          {hasChecks && (
            <Panel title={t("rc3_ws_checks")} icon={ShieldCheck}>
              <div className="space-y-4">
                {run.views &&
                  (run.checkErrors.length > 0 ? (
                    <section className="space-y-2">
                      <h4 className="text-xs font-semibold uppercase tracking-[0.08em] text-status-failed">{t("rc3_script_check_errors")}</h4>
                      <ul className="flex flex-wrap gap-1.5">
                        {run.checkErrors.map((code) => {
                          const refs = run.checkErrorRefs?.[code] ?? [];
                          return (
                            <li key={code} className="rounded-lg border border-status-failed/25 bg-status-failed/10 px-2 py-1 font-mono text-xs text-status-failed">
                              <span>{code}</span>
                              {refs.length > 0 && <span className="font-semibold"> · {refs.join(", ")}</span>}
                            </li>
                          );
                        })}
                      </ul>
                    </section>
                  ) : (
                    <p className="flex items-center gap-2 text-sm font-medium text-status-completed">
                      <CheckCircle className="size-4 shrink-0" aria-hidden />
                      {t("rc3_script_check_clean")}
                    </p>
                  ))}

                {run.views && (run.unnamedSpeakerRepairs?.length ?? 0) > 0 && (
                  <p className="rounded-xl border border-status-draft/25 bg-status-draft/[0.07] px-3 py-2.5 text-sm text-status-draft">
                    {interpolate(t("rc3_script_unnamed_speaker_repaired"), {
                      beats: run.unnamedSpeakerRepairs!.map((r) => r.beatId).join(", "),
                    })}
                  </p>
                )}

                <IssueList title={t("rc3_script_story_issues")} issues={run.storyIssues} />
                <IssueList title={t("rc3_script_script_issues")} issues={run.scriptIssues} />

                {/* Audit RC3-06 / RC3-13: compared with the story text; warn-only. */}
                <SourceChecks
                  checks={run.sourceChecks}
                  shownIds={gapIds}
                  scriptDigest={run.views?.scriptDigest}
                  script={run.script}
                  storyPack={run.storyPack}
                />

                {run.views && <GlossaryGaps gaps={gaps} />}
              </div>
            </Panel>
          )}

          {run.views && (
            <Panel title={t("rc3_ws_approval")} icon={BadgeCheck}>
              <div className="space-y-3">
                {approved && run.approval ? (
                  <p className="flex items-start gap-2 text-sm font-medium text-status-completed">
                    <CheckCircle className="mt-0.5 size-4 shrink-0" aria-hidden />
                    <span>
                      {interpolate(t("rc3_script_approved_by"), {
                        name: run.approval.approvedBy.name,
                        time: approvedAtLabel(run),
                      })}
                    </span>
                  </p>
                ) : outdated && run.status === "ready" ? (
                  <p role="status" className="text-sm text-status-draft" data-testid="script-outdated-no-approve">
                    {t(
                      outdatedReason === "glossary_changed"
                        ? "rc3_script_outdated_glossary_no_approve"
                        : "rc3_script_outdated_no_approve"
                    )}
                  </p>
                ) : (
                  canApprove && (
                    <Button className="h-11 w-full gap-2" onClick={() => handleApprove()} disabled={approving}>
                      {approving ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle className="h-4 w-4" />}
                      {projectId ? approveLabel : t("rc3_script_approve")}
                    </Button>
                  )
                )}
                {approvedEarlier && (
                  <span role="status" className="block text-sm font-medium text-status-draft">
                    {t("rc3_script_edit_approve_again")}
                  </span>
                )}
                {approveError && <p className="text-sm text-status-failed">{approveError}</p>}
                {needsReason && !approved && !outdated && (
                  <ApproveAnyway testId="script-approve-anyway" busy={approving} onApprove={(reason) => handleApprove(reason)} />
                )}
                {waitingCount !== null && (
                  // Batch 2 and #1025: the approval is saved and direction waits for the sheets. The
                  // count comes with #1025's lists; a refusal without lists keeps batch 2's line.
                  <span role="status" className="block text-sm text-status-draft" data-testid="direction-waits-for-sheets">
                    {waitingCount > 0
                      ? interpolate(t("rc3_direction_waits_for_sheets"), { count: waitingCount })
                      : t("rc3_auto_start_waits_for_sheets")}
                  </span>
                )}
                {autoError && (
                  <span role="alert" className="block text-sm text-status-failed">
                    {interpolate(t("rc3_auto_start_failed"), {
                      stage: t("rc3_direction_step_title"),
                      code: autoError.message || autoError.code,
                      step: t("rc3_step_pick_direction"),
                    })}
                  </span>
                )}
              </div>
            </Panel>
          )}

          {(run.calls.length > 0 || run.model) && (
            <Disclosure title={t("rc3_script_calls")} icon={Cpu}>
              {run.model && (
                <p className="border-b border-line px-5 py-3 text-xs text-ink-subtle">
                  {t("rc3_script_model")}: <span className="font-mono text-ink-muted">{run.model.provider} / {run.model.model}</span>
                </p>
              )}
              <ul className="divide-y divide-line text-sm text-ink-muted">
                {run.calls.map((call) => {
                  const url = rc3CallUrl(call.s3Key);
                  return (
                    <li key={call.s3Key} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-3">
                      <span className="text-ink">{t(CALL_STAGE_KEYS[call.stage])}</span>
                      <span className="font-mono text-xs">{call.promptVersion}</span>
                      <span className="font-mono text-xs">{(call.latencyMs / 1000).toFixed(1)}s</span>
                      {call.usage && <span className="font-mono text-xs">{call.usage.totalTokens} tok</span>}
                      {call.status === "failed" && (
                        <span className="text-xs font-semibold text-status-failed">{t("rc3_script_call_failed")}</span>
                      )}
                      {url && (
                        <a
                          href={url}
                          target="_blank"
                          rel="noreferrer"
                          className="ml-auto inline-flex items-center gap-1 text-xs text-brand-strong underline-offset-4 hover:underline"
                        >
                          {t("rc3_script_call_open")}
                          <ExternalLink className="size-3" aria-hidden />
                        </a>
                      )}
                    </li>
                  );
                })}
              </ul>
            </Disclosure>
          )}
        </aside>
      </div>

      {nested && approved && projectId && <DirectionSection projectId={projectId} run={run} approver={approver} />}
    </div>
  );
}
