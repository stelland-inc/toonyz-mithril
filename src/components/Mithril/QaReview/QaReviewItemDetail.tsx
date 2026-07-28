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
import { X, CheckCircle2, Eye } from "lucide-react";
import {
  subscribeToHumanReviewStatus,
  submitHumanReview,
} from "@/components/Mithril/services/firestore/qaReview";
import type {
  FlaggedJudgeVerdict,
} from "@/components/Mithril/services/firestore/qaReview";
import type {
  Gate4JudgeDetails,
  Gate7JudgeDetails,
  Gate10JudgeDetails,
  HumanReviewDecision,
  HumanReviewDoc,
} from "@/components/Mithril/services/firestore/types";
import type { JobQueueDocument } from "@/components/Mithril/services/firestore/jobQueue";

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

export function QaReviewItemDetail({ verdict, job, onClose }: QaReviewItemDetailProps) {
  const [existingReview, setExistingReview] = useState<HumanReviewDoc | null>(null);
  const [note, setNote] = useState("");
  const [submitting, setSubmitting] = useState<HumanReviewDecision | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hasInteracted, setHasInteracted] = useState(false);

  useEffect(() => {
    setExistingReview(null);
    setNote("");
    setError(null);
    setHasInteracted(false);
    const unsubscribe = subscribeToHumanReviewStatus(
      verdict.jobId,
      verdict.gate,
      setExistingReview,
    );
    return () => unsubscribe();
  }, [verdict.jobId, verdict.gate]);

  const isGate10 = verdict.gate === "gate10_webnovel_trailer_camera";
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
            <CardDescription>
              Job {verdict.jobId} {job?.project_id ? `· project ${job.project_id}` : ""}
            </CardDescription>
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

        {isGate10 && (
          <div>
            <Label className="text-xs uppercase text-gray-500">Trailer video</Label>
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
          !isGate10Details(verdict.gate, verdict.details) && (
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

        {!hasInteracted && !isGate10 && (
          <p className="text-xs text-gray-500 flex items-center gap-1">
            <Eye className="w-3 h-3" /> Review the reason/details above (or add a note) before releasing.
          </p>
        )}
        {!hasInteracted && isGate10 && (
          <p className="text-xs text-gray-500 flex items-center gap-1">
            <Eye className="w-3 h-3" /> Watch the trailer video above before releasing.
          </p>
        )}
      </CardContent>
      <CardFooter className="flex flex-wrap gap-2 justify-end items-center">
        {/*
          Decisions are captured, not acted on: they persist to
          job_queue/{jobId}/human_review/{gate} and nothing downstream consumes
          them yet. Acknowledge/Release are honest about that (they only claim to
          record), and their released-vs-acknowledged split is the judge
          false-positive signal the calibration rollup needs (#695). "Request
          regenerate" is hidden until it actually enqueues a re-run (#696) --
          it was the one control whose label promised an action it never performed.
        */}
        <p className="text-xs text-gray-500 mr-auto">
          Decisions are recorded for judge calibration; no automatic re-run yet.
        </p>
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
