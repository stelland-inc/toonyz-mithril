"use client";

import { useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { Button } from "@/features/studio/StudioButton";
import type { Rc3VisualFacts } from "../../services/firestore/types";
import { StoryGradeNote, StoryVerdictLabel } from "./StoryVerdictLabel";
import { jobFailureText } from "@/lib/credits/refusal";

/**
 * Fact authority, Slice 5: the keyframe checked against the approved facts (door swing and hinge, camera angle, hair
 * and so on). A picture that contradicts them, or could not be checked, holds its video until it is drawn again or
 * the owner accepts it as it is, with a reason: the card says so here, not only at the video step. Before, the card
 * showed only the plan check ("19 of 19 passed") while this check had failed.
 */
export function VisualFactsLine({
  facts,
  imageKey,
  testId,
  onAccept,
}: {
  facts: Rc3VisualFacts | null | undefined;
  imageKey: string | null | undefined;
  testId: string;
  /** Accept the current picture as it is; resolves to an error to show, or null when done. */
  onAccept?: (reason: string) => Promise<string | null>;
}) {
  const { t } = useLanguage();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!facts) return null;
  const accepted = facts.ownerAccepted && facts.ownerAccepted.imageKey === imageKey ? facts.ownerAccepted : null;
  if (accepted) {
    return (
      <p className="text-xs text-ink-muted" data-testid={testId} data-status="accepted">
        {interpolate(t("rc3_facts_accepted"), { reason: accepted.reason })}
      </p>
    );
  }
  // 12-18: the story verdict, apart from the picture notes (only when the check recorded one)
  const story = <StoryVerdictLabel verdict={facts} testId={`${testId}-verdict`} />;
  if (facts.status === "passed") {
    const passed = (
      <p className="text-xs text-ink-muted" data-testid={testId} data-status="passed">
        {t("rc3_facts_check_passed")}
      </p>
    );
    return facts.storySeverity ? <div className="space-y-1">{story}{passed}</div> : passed;
  }
  const findings = facts.findings ?? [];
  const title =
    facts.status === "redraw"
      ? t("rc3_facts_check_redraw")
      : facts.status === "unchecked"
        ? interpolate(t("rc3_facts_check_unchecked"), { error: jobFailureText(facts.error) })
        : interpolate(t("rc3_facts_check_failed"), { n: String(findings.length) });
  const submit = async () => {
    if (!onAccept || !reason.trim()) return;
    setBusy(true);
    setError(null);
    const failed = await onAccept(reason.trim());
    setBusy(false);
    setError(failed);
  };
  return (
    <div
      className="space-y-1.5 rounded border px-3 py-2 text-xs border-status-failed/30 bg-status-failed/10 text-status-failed"
      data-testid={testId}
      data-status={facts.status}
    >
      {story}
      <div className="font-bold">{title}</div>
      {findings.length > 0 && (
        <ul className="list-disc space-y-0.5 pl-4">
          {findings.map((f) => (
            <li key={f.id} data-kind={f.kind}>
              {f.seen ? interpolate(t("rc3_facts_check_seen"), { seen: f.seen }) : f.question}
              {f.correction ? <> {interpolate(t("rc3_visual_qa_fix"), { fix: f.correction })}</> : null}
              <StoryGradeNote grade={f} />
            </li>
          ))}
        </ul>
      )}
      {onAccept && facts.status !== "redraw" && imageKey && (
        <div className="space-y-1.5 pt-1 text-ink">
          <label className="block text-ink-muted" htmlFor={`${testId}-reason`}>
            {t("rc3_facts_accept_reason")}
          </label>
          <textarea
            id={`${testId}-reason`}
            className="w-full rounded border border-line bg-transparent px-2 py-1 text-xs"
            rows={2}
            maxLength={500}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            data-testid={`${testId}-reason`}
          />
          <Button
            variant="outline"
            size="sm"
            onClick={submit}
            disabled={busy || !reason.trim()}
            data-testid={`${testId}-accept`}
          >
            {t("rc3_facts_accept")}
          </Button>
          {error && <p className="text-status-failed" role="alert">{error}</p>}
        </div>
      )}
    </div>
  );
}
