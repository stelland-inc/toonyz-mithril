"use client";

import { useEffect, useState } from "react";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/shadcnUI/Card";
import { Badge } from "@/components/shadcnUI/Badge";
import { Button } from "@/components/shadcnUI/Button";
import { Textarea } from "@/components/shadcnUI/Textarea";
import { Label } from "@/components/shadcnUI/Label";
import { X, CheckCircle2, Eye, RefreshCw, AlertTriangle } from "lucide-react";
import {
  subscribeToHumanReviewStatus,
  submitHumanReview,
  previewRegenerate,
  requestRegenerate,
  promoteRegeneration,
} from "@/components/Mithril/services/firestore/qaReview";
import type {
  FlaggedJudgeVerdict,
} from "@/components/Mithril/services/firestore/qaReview";
import type {
  Gate4JudgeDetails,
  Gate7JudgeDetails,
  Gate10JudgeDetails,
  HumanReviewDecision,
  IntentJudgeDetails,
  HumanReviewDoc,
  RegeneratePreviewResult,
} from "@/components/Mithril/services/firestore/types";
import { subscribeToJob, type JobQueueDocument } from "@/components/Mithril/services/firestore/jobQueue";
import { AdaptedStoryTable } from "@/components/Mithril/StoryAdaptation/components/AdaptedStoryTable";
import { computeSummaryDiff } from "@/components/Mithril/StoryAdaptation/utils/adaptationSummaryDiff";
import type { AdaptedScene } from "@/components/Mithril/services/firestore/types";

// Gates wired for actual regeneration (#696) — must match
// `SUPPORTED_REGEN_GATES` in `app/core/qa_regenerate.py`. Gate 3 and Gate 10
// aren't wired yet: their regen unit is a single entity/clip inside a larger
// job, not the job itself.
const REGEN_SUPPORTED_GATES = new Set(["gate7_prop_style_identity", "gate4_story_adaptation_break"]);

interface QaReviewItemDetailProps {
  verdict: FlaggedJudgeVerdict;
  job: JobQueueDocument | undefined;
  onClose: () => void;
}

function isGate4Details(gate: string, details: unknown): details is Gate4JudgeDetails {
  return gate === "gate4_story_adaptation_break" && !!details;
}

function isGate7Details(gate: string, details: unknown): details is Gate7JudgeDetails {
  return gate === "gate7_prop_style_identity" && !!details;
}

function isGate10Details(gate: string, details: unknown): details is Gate10JudgeDetails {
  return gate === "gate10_webnovel_trailer_camera" && !!details;
}

function isIntentDetails(gate: string, details: unknown): details is IntentJudgeDetails {
  return gate === "intent" && !!details;
}

// Gates whose evidence is the rendered clip itself: the reviewer has to watch it to judge
// the verdict, so the video is shown and Release waits for an interaction with it.
const VIDEO_GATES = new Set(["gate10_webnovel_trailer_camera", "intent"]);

const INTENT_FIELD_LABELS: Record<string, string> = {
  shot_type: "Shot size",
  camera_movement: "Camera movement",
  character_count: "People on screen",
};

/**
 * GPU `intent` evaluator: what the storyboard asked for vs what the VLM read off the
 * render, per field. Near misses (one rung on the shot-size ladder) are shown but were
 * not counted as disagreements — see `intent_verdict.py`.
 */
function IntentComparison({ details }: { details: IntentJudgeDetails }) {
  const rows = [
    ...(details.disagreements ?? []).map((d) => ({ ...d, kind: "disagree" as const })),
    ...(details.near_misses ?? []).map((d) => ({ ...d, kind: "near" as const })),
  ];
  return (
    <div className="space-y-2">
      <Label className="text-xs uppercase text-gray-500">
        Storyboard vs render ({details.scored_fields} field(s) scored)
      </Label>
      {rows.length > 0 ? (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-gray-500">
              <th className="py-1 pr-3 font-medium">Field</th>
              <th className="py-1 pr-3 font-medium">Storyboard asked for</th>
              <th className="py-1 pr-3 font-medium">Model saw</th>
              <th className="py-1 font-medium" />
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.kind}-${r.field}`} className="border-t border-gray-200 dark:border-gray-800">
                <td className="py-1 pr-3">{INTENT_FIELD_LABELS[r.field] ?? r.field}</td>
                <td className="py-1 pr-3 font-mono text-xs">
                  {String(r.expected ?? "—")}
                  {r.expected_closing ? ` → ${r.expected_closing}` : ""}
                </td>
                <td className="py-1 pr-3 font-mono text-xs">{String(r.predicted ?? "—")}</td>
                <td className="py-1">
                  <Badge variant={r.kind === "disagree" ? "destructive" : "secondary"}>
                    {r.kind === "disagree" ? "disagrees" : "near miss"}
                  </Badge>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="text-sm text-gray-500">No per-field disagreement recorded.</p>
      )}
      {(details.unlabelled_fields?.length ?? 0) > 0 && (
        <p className="text-xs text-gray-500">
          Not scored (nothing checkable in the storyboard): {details.unlabelled_fields.join(", ")}
        </p>
      )}
      {(details.unparseable?.length ?? 0) > 0 && (
        <p className="text-xs text-gray-500">
          Not scored (model answer unreadable): {details.unparseable.map((u) => u.field).join(", ")}
        </p>
      )}
    </div>
  );
}

/** Gate 7 result panel: original vs regenerated prop sheet, side by side. */
function Gate7RegenResult({
  originalUrl,
  regenUrl,
}: {
  originalUrl: string | undefined;
  regenUrl: string | undefined;
}) {
  return (
    <div className="grid grid-cols-2 gap-3">
      <div>
        <Label className="text-xs uppercase text-gray-500">Original</Label>
        {originalUrl ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={originalUrl} alt="Original prop sheet" className="mt-1 w-full rounded-md border border-gray-200 dark:border-gray-800" />
        ) : (
          <p className="text-sm text-gray-500 mt-1">No image on the flagged job.</p>
        )}
      </div>
      <div>
        <Label className="text-xs uppercase text-gray-500">Regenerated</Label>
        {regenUrl ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={regenUrl} alt="Regenerated prop sheet" className="mt-1 w-full rounded-md border border-gray-200 dark:border-gray-800" />
        ) : (
          <p className="text-sm text-gray-500 mt-1">Regeneration job has no image yet.</p>
        )}
      </div>
    </div>
  );
}

/**
 * Gate 4 result panel: a metrics delta plus the full regenerated adaptation,
 * collapsed by default. The regen job runs with persist_result=False, so this
 * is read-only — nothing here writes back to the canonical storyAdaptation
 * doc, matching the "comparison run only" note shown above it.
 */
function Gate4RegenResult({
  original,
  regenerated,
  promotedJobId,
  regenerationJobId,
  onPromote,
  promoting,
  promoteError,
}: {
  original: JobQueueDocument["story_adaptation_result"] | undefined;
  regenerated: JobQueueDocument["story_adaptation_result"] | undefined;
  promotedJobId: string | undefined;
  regenerationJobId: string;
  onPromote: () => void;
  promoting: boolean;
  promoteError: string | null;
}) {
  const [expandedScenes, setExpandedScenes] = useState<Set<number>>(new Set());
  const noop = () => {};

  if (!regenerated) {
    return <p className="text-sm text-gray-500">Regeneration completed with no adaptation result.</p>;
  }

  const diff = computeSummaryDiff(original, regenerated);
  const alreadyPromoted = promotedJobId === regenerationJobId;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-sm rounded-md bg-gray-50 dark:bg-black/20 px-3 py-2">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <span className="text-xs font-semibold uppercase text-gray-500">Regenerated vs original</span>
          <span>Scenes {diff.left.sceneCount} → {diff.right.sceneCount}</span>
          <span>Clips {diff.left.totalClips} → {diff.right.totalClips}</span>
        </div>
        {alreadyPromoted ? (
          <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-600 dark:text-emerald-400">
            <CheckCircle2 className="w-3.5 h-3.5" /> Promoted
          </span>
        ) : (
          <Button size="sm" variant="outline" disabled={promoting} onClick={onPromote}>
            {promoting ? "Promoting…" : "Promote to production"}
          </Button>
        )}
      </div>
      {promoteError && (
        <div className="p-2 rounded-md bg-red-50 dark:bg-red-900/20 text-red-600 dark:text-red-400 text-xs">
          {promoteError}
        </div>
      )}
      <AdaptedStoryTable
        scenes={(regenerated.adaptedScenes ?? []) as AdaptedScene[]}
        expandedScenes={expandedScenes}
        onToggleScene={(i) => setExpandedScenes((prev) => {
          const next = new Set(prev);
          next.has(i) ? next.delete(i) : next.add(i);
          return next;
        })}
        onSetAllScenes={setExpandedScenes}
        onUpdateClip={noop}
        references={regenerated.ragReferences}
      />
    </div>
  );
}

export function QaReviewItemDetail({ verdict, job, onClose }: QaReviewItemDetailProps) {
  const [existingReview, setExistingReview] = useState<HumanReviewDoc | null>(null);
  const [note, setNote] = useState("");
  const [submitting, setSubmitting] = useState<HumanReviewDecision | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hasInteracted, setHasInteracted] = useState(false);

  const [regenPreview, setRegenPreview] = useState<RegeneratePreviewResult | null>(null);
  const [regenPreviewLoading, setRegenPreviewLoading] = useState(false);
  const [regenConfirming, setRegenConfirming] = useState(false);
  const [regenSubmitting, setRegenSubmitting] = useState(false);
  const [regenError, setRegenError] = useState<string | null>(null);
  const [regenJob, setRegenJob] = useState<JobQueueDocument | null>(null);
  const [promoting, setPromoting] = useState(false);
  const [promoteError, setPromoteError] = useState<string | null>(null);

  const regenSupported = REGEN_SUPPORTED_GATES.has(verdict.gate);

  useEffect(() => {
    setExistingReview(null);
    setNote("");
    setError(null);
    setHasInteracted(false);
    setRegenPreview(null);
    setRegenConfirming(false);
    setRegenError(null);
    setRegenJob(null);
    setPromoting(false);
    setPromoteError(null);
    const unsubscribe = subscribeToHumanReviewStatus(
      verdict.jobId,
      verdict.gate,
      setExistingReview,
    );
    return () => unsubscribe();
  }, [verdict.jobId, verdict.gate]);

  // Live status of the last regeneration job for this (job, gate), if any —
  // no polling, straight Firestore subscription like every other job status.
  useEffect(() => {
    const regenJobId = existingReview?.regeneration_job_id;
    if (!regenJobId) {
      setRegenJob(null);
      return;
    }
    return subscribeToJob(regenJobId, setRegenJob);
  }, [existingReview?.regeneration_job_id]);

  async function handleOpenRegenerateConfirm() {
    setRegenError(null);
    setRegenPreviewLoading(true);
    try {
      const preview = await previewRegenerate(verdict.jobId, verdict.gate);
      setRegenPreview(preview);
      setRegenConfirming(true);
    } catch (err) {
      setRegenError(err instanceof Error ? err.message : "Failed to preview regenerate");
    } finally {
      setRegenPreviewLoading(false);
    }
  }

  async function handleConfirmRegenerate() {
    setRegenError(null);
    setRegenSubmitting(true);
    try {
      await submitHumanReview(verdict.jobId, verdict.gate, "regenerate_requested", note.trim() || undefined);
      await requestRegenerate(verdict.jobId, verdict.gate);
      setRegenConfirming(false);
    } catch (err) {
      setRegenError(err instanceof Error ? err.message : "Failed to enqueue regeneration");
    } finally {
      setRegenSubmitting(false);
    }
  }

  async function handlePromote() {
    setPromoteError(null);
    setPromoting(true);
    try {
      await promoteRegeneration(verdict.jobId, verdict.gate);
    } catch (err) {
      setPromoteError(err instanceof Error ? err.message : "Failed to promote regeneration");
    } finally {
      setPromoting(false);
    }
  }

  const isGate10 = verdict.gate === "gate10_webnovel_trailer_camera";
  const isVideoGate = VIDEO_GATES.has(verdict.gate);
  const videoUrl = job?.video_url;

  async function handleDecision(decision: HumanReviewDecision) {
    setError(null);
    setSubmitting(decision);
    try {
      await submitHumanReview(verdict.jobId, verdict.gate, decision, note.trim() || undefined);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit review");
    } finally {
      setSubmitting(null);
    }
  }

  const releaseDisabled = !hasInteracted || submitting !== null;

  return (
    <Card className="dark:bg-[#211F21] dark:border-gray-800">
      <CardHeader>
        <div className="flex justify-between items-start">
          <div>
            <CardTitle className="text-xl">{verdict.gate}</CardTitle>
          </div>
          <Button variant="ghost" size="sm" onClick={onClose}>
            <X className="w-4 h-4" />
          </Button>
        </div>
      </CardHeader>
      <CardContent
        className="space-y-4"
        onClick={() => setHasInteracted(true)}
        onFocus={() => setHasInteracted(true)}
      >
        <div className="flex items-center gap-2">
          <Badge variant={verdict.verdict === "fail" ? "destructive" : "outline"}>
            {verdict.verdict ?? "unknown"}
          </Badge>
          {verdict.model && <span className="text-xs text-gray-500">judge model: {verdict.model}</span>}
          {existingReview && (
            <Badge variant="secondary" className="ml-auto">
              human decision: {existingReview.decision}
            </Badge>
          )}
        </div>

        <div>
          <Label className="text-xs uppercase text-gray-500">Reason</Label>
          <p className="text-sm mt-1 whitespace-pre-wrap">{verdict.reason ?? "No reason recorded."}</p>
        </div>

        {isVideoGate && (
          <div>
            <Label className="text-xs uppercase text-gray-500">
              {isGate10 ? "Trailer video" : "Rendered clip"}
            </Label>
            {videoUrl ? (
              <video
                src={videoUrl}
                controls
                className="mt-2 w-full max-w-xl rounded-md border border-gray-200 dark:border-gray-800"
                onPlay={() => setHasInteracted(true)}
                onEnded={() => setHasInteracted(true)}
              />
            ) : (
              <p className="text-sm text-gray-500 mt-1">No video_url on this job.</p>
            )}
          </div>
        )}

        {isGate10Details(verdict.gate, verdict.details) && (
          <div className="grid grid-cols-2 gap-2 text-sm">
            <div>
              <Label className="text-xs uppercase text-gray-500">Instructed technique</Label>
              <p>{verdict.details.instructed_technique ?? "none named"}</p>
            </div>
            <div>
              <Label className="text-xs uppercase text-gray-500">Camera checked</Label>
              <p>{String(verdict.details.camera_checked)}</p>
            </div>
            <div>
              <Label className="text-xs uppercase text-gray-500">Actual duration</Label>
              <p>{verdict.details.actual_duration}s</p>
            </div>
            <div>
              <Label className="text-xs uppercase text-gray-500">Requested duration</Label>
              <p>{verdict.details.requested_duration ?? "—"}s</p>
            </div>
          </div>
        )}

        {isIntentDetails(verdict.gate, verdict.details) && (
          <IntentComparison details={verdict.details} />
        )}

        {isGate4Details(verdict.gate, verdict.details) && (
          <div className="grid grid-cols-2 gap-4">
            {(["model_a", "model_b"] as const).map((key) => {
              const modelResult = (verdict.details as Gate4JudgeDetails)[key];
              return (
                <div
                  key={key}
                  className="border border-gray-200 dark:border-gray-800 rounded-md p-3 space-y-2"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-gray-500">{modelResult.model}</span>
                    <Badge variant={modelResult.verdict === "fail" ? "destructive" : "secondary"}>
                      {modelResult.verdict}
                    </Badge>
                  </div>
                  <p className="text-xs text-gray-500">{modelResult.reason}</p>
                  <ul className="text-xs space-y-1">
                    {modelResult.answers.map((answer) => (
                      <li key={answer.question}>
                        <span className="font-medium">{answer.question}</span>:{" "}
                        <span className={answer.verdict === "fail" ? "text-red-500" : "text-green-600"}>
                          {answer.verdict}
                        </span>
                        {answer.reason ? ` — ${answer.reason}` : ""}
                      </li>
                    ))}
                  </ul>
                </div>
              );
            })}
            {(verdict.details as Gate4JudgeDetails).disagreement_questions && (
              <div className="col-span-2 text-xs text-yellow-600">
                Disagreement on:{" "}
                {(verdict.details as Gate4JudgeDetails).disagreement_questions?.join(", ")}
              </div>
            )}
          </div>
        )}

        {isGate7Details(verdict.gate, verdict.details) && (
          <div className="grid grid-cols-2 gap-2 text-sm">
            <div>
              <Label className="text-xs uppercase text-gray-500">Style score</Label>
              <p>{verdict.details.style_score ?? "—"} (pass: {String(verdict.details.style_pass)})</p>
            </div>
            <div>
              <Label className="text-xs uppercase text-gray-500">Style drift</Label>
              <p>{verdict.details.style_drift ?? "—"}</p>
            </div>
            <div>
              <Label className="text-xs uppercase text-gray-500">Identity score</Label>
              <p>
                {verdict.details.identity_score ?? "n/a"} (threshold {verdict.details.identity_threshold})
              </p>
            </div>
            <div>
              <Label className="text-xs uppercase text-gray-500">Retry fired</Label>
              <p>{String(verdict.details.style_retry_fired)}</p>
            </div>
          </div>
        )}

        {verdict.details &&
          !isGate4Details(verdict.gate, verdict.details) &&
          !isGate7Details(verdict.gate, verdict.details) &&
          !isGate10Details(verdict.gate, verdict.details) &&
          !isIntentDetails(verdict.gate, verdict.details) && (
            <pre className="text-xs bg-gray-50 dark:bg-black/30 rounded-md p-3 overflow-auto max-h-64">
              {JSON.stringify(verdict.details, null, 2)}
            </pre>
          )}

        <div>
          <Label htmlFor="reviewer-note" className="text-xs uppercase text-gray-500">
            Reviewer note (optional)
          </Label>
          <Textarea
            id="reviewer-note"
            value={note}
            onChange={(e) => {
              setNote(e.target.value);
              setHasInteracted(true);
            }}
            placeholder="Notes for this decision…"
            className="mt-1"
          />
        </div>

        {error && (
          <div className="p-3 rounded-md bg-red-50 dark:bg-red-900/20 text-red-600 dark:text-red-400 text-sm">
            {error}
          </div>
        )}

        {!hasInteracted && !isVideoGate && (
          <p className="text-xs text-gray-500 flex items-center gap-1">
            <Eye className="w-3 h-3" /> Review the reason/details above (or add a note) before releasing.
          </p>
        )}
        {!hasInteracted && isVideoGate && (
          <p className="text-xs text-gray-500 flex items-center gap-1">
            <Eye className="w-3 h-3" /> Watch the {isGate10 ? "trailer video" : "clip"} above before releasing.
          </p>
        )}

        {existingReview?.regeneration_job_id && (
          <div className="p-3 rounded-md bg-blue-50 dark:bg-blue-900/20 text-sm space-y-1">
            <div className="flex items-center gap-2">
              <RefreshCw className="w-3.5 h-3.5" />
              <span>
                Regeneration attempt {existingReview.regeneration_attempt_count ?? 1}:{" "}
                <span className="font-medium">{regenJob?.status ?? "loading…"}</span>
              </span>
            </div>
            <p className="text-xs text-gray-500">
              Job {existingReview.regeneration_job_id}
              {verdict.gate === "gate4_story_adaptation_break" &&
                (existingReview.promoted_job_id === existingReview.regeneration_job_id
                  ? " · promoted to production"
                  : " · comparison run only, production adaptation was not overwritten")}
            </p>
          </div>
        )}

        {existingReview?.regeneration_job_id && regenJob?.status === "completed" && (
          <div className="space-y-2">
            <Label className="text-xs uppercase text-gray-500">Regeneration result</Label>
            {verdict.gate === "gate7_prop_style_identity" && (
              <Gate7RegenResult originalUrl={job?.image_url} regenUrl={regenJob?.image_url} />
            )}
            {verdict.gate === "gate4_story_adaptation_break" && (
              <Gate4RegenResult
                original={job?.story_adaptation_result}
                regenerated={regenJob?.story_adaptation_result}
                promotedJobId={existingReview.promoted_job_id}
                regenerationJobId={existingReview.regeneration_job_id}
                onPromote={handlePromote}
                promoting={promoting}
                promoteError={promoteError}
              />
            )}
          </div>
        )}

        {existingReview?.regeneration_job_id && regenJob?.status === "failed" && (
          <div className="p-3 rounded-md bg-red-50 dark:bg-red-900/20 text-red-600 dark:text-red-400 text-sm">
            Regeneration job failed{regenJob?.error_message ? `: ${regenJob.error_message}` : "."}
          </div>
        )}

        {regenConfirming && regenPreview && (
          <div className="p-3 rounded-md border border-yellow-300 dark:border-yellow-800 bg-yellow-50 dark:bg-yellow-900/20 text-sm space-y-2">
            <div className="flex items-center gap-2 font-medium">
              <AlertTriangle className="w-4 h-4" />
              Confirm regenerate
            </div>
            <p>
              Attempt {regenPreview.attempt_number} of {regenPreview.max_attempts}. Estimated cost{" "}
              <span className="font-medium">
                ${regenPreview.estimated_cost_usd.toFixed(regenPreview.estimated_cost_usd < 0.01 ? 4 : 2)}
              </span>
              {regenPreview.cost_is_estimate ? " (rough estimate)" : ""}.
            </p>
            {verdict.gate === "gate4_story_adaptation_break" && (
              <p className="text-xs text-gray-500">
                This re-runs the whole adaptation as a comparison job — it will NOT overwrite the
                production story adaptation that downstream stages already consumed.
              </p>
            )}
            <div className="flex gap-2 justify-end">
              <Button variant="ghost" size="sm" onClick={() => setRegenConfirming(false)} disabled={regenSubmitting}>
                Cancel
              </Button>
              <Button size="sm" onClick={handleConfirmRegenerate} disabled={regenSubmitting}>
                {regenSubmitting ? "Enqueuing…" : "Confirm regenerate"}
              </Button>
            </div>
          </div>
        )}

        {regenError && (
          <div className="p-3 rounded-md bg-red-50 dark:bg-red-900/20 text-red-600 dark:text-red-400 text-sm">
            {regenError}
          </div>
        )}
      </CardContent>
      <CardFooter className="flex flex-wrap gap-2 justify-end items-center">
        <p className="text-xs text-gray-500 mr-auto">
          {regenSupported
            ? "Decisions are recorded for judge calibration. Regenerate re-runs the flagged unit."
            : "Decisions are recorded for judge calibration; regenerate isn't wired for this gate yet."}
        </p>
        {regenSupported && (
          <Button
            variant="outline"
            size="sm"
            disabled={regenPreviewLoading || regenSubmitting || submitting !== null}
            onClick={handleOpenRegenerateConfirm}
          >
            <RefreshCw className="w-4 h-4 mr-1" />
            {regenPreviewLoading ? "Checking…" : "Request regenerate"}
          </Button>
        )}
        <Button
          variant="outline"
          size="sm"
          disabled={submitting !== null}
          onClick={() => handleDecision("acknowledged")}
        >
          <CheckCircle2 className="w-4 h-4 mr-1" />
          {submitting === "acknowledged" ? "Saving…" : "Acknowledge"}
        </Button>
        <Button
          size="sm"
          disabled={releaseDisabled}
          className="bg-[#619CD1] hover:bg-[#4A84BA]"
          onClick={() => handleDecision("released")}
          title={!hasInteracted ? "Review the detail above first" : undefined}
        >
          {submitting === "released" ? "Saving…" : "Release"}
        </Button>
      </CardFooter>
    </Card>
  );
}
