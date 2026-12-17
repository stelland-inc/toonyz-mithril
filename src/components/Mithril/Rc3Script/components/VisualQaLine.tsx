"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { Rc3VisualQa } from "../../services/firestore/types";
import { StoryGradeNote, StoryVerdictLabel } from "./StoryVerdictLabel";
import { jobFailureText } from "@/lib/credits/refusal";

/**
 * Batch 6 (warn-only): what the vision model found when it checked a keyframe or a clip against
 * the plan. Each mismatch says what was expected, what was seen and what to change.
 */
export function VisualQaLine({ check, testId }: { check: Rc3VisualQa | null | undefined; testId: string }) {
  const { t } = useLanguage();
  if (!check) return null;
  if (check.level === null || check.error) {
    return (
      <p className="text-xs text-ink-muted" data-testid={testId}>
        {interpolate(t("rc3_visual_qa_not_run"), { error: jobFailureText(check.error) })}
      </p>
    );
  }
  const findings = check.findings ?? [];
  // 12-18: the story verdict, apart from the picture notes (only when the check recorded one)
  const story = <StoryVerdictLabel verdict={check} testId={`${testId}-verdict`} />;
  if (findings.length === 0) {
    const ok = (
      <p className="text-xs text-ink-muted" data-testid={testId}>
        {interpolate(t("rc3_visual_qa_ok"), {
          passed: String(check.passed ?? 0),
          asked: String(check.asked ?? 0),
          unsure: String(check.unsure ?? 0),
        })}
      </p>
    );
    return check.storySeverity ? <div className="space-y-1">{story}{ok}</div> : ok;
  }
  return (
    <div
      className="space-y-1 rounded border px-3 py-1 text-xs border-status-draft/30 bg-status-draft/10 text-status-draft"
      data-testid={testId}
      data-level={check.level}
    >
      {story}
      <div className="font-bold">{interpolate(t("rc3_visual_qa_issues"), { n: String(findings.length) })}</div>
      <ul className="list-disc space-y-0.5 pl-4">
        {findings.map((f) => (
          <li key={f.id} className={f.severity === "hard" ? "text-status-failed" : undefined} data-severity={f.severity}>
            {f.question}{" "}
            {interpolate(t("rc3_visual_qa_expected_seen"), { expected: f.expected, seen: f.seen })}{" "}
            {interpolate(t("rc3_visual_qa_fix"), { fix: f.correction })}
            <StoryGradeNote grade={f} />
          </li>
        ))}
      </ul>
    </div>
  );
}
