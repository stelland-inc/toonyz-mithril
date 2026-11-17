"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { Rc3VisualQa } from "../../services/firestore/types";

/**
 * Batch 6 (warn-only): what the vision model found when it checked a keyframe or a clip against
 * the plan. Each mismatch says what was expected, what was seen and what to change.
 */
export function VisualQaLine({ check, testId }: { check: Rc3VisualQa | null | undefined; testId: string }) {
  const { t } = useLanguage();
  if (!check) return null;
  if (check.level === null || check.error) {
    return (
      <p className="text-xs text-gray-500 dark:text-gray-400" data-testid={testId}>
        {interpolate(t("rc3_visual_qa_not_run"), { error: check.error ?? "" })}
      </p>
    );
  }
  const findings = check.findings ?? [];
  if (findings.length === 0) {
    return (
      <p className="text-xs text-gray-500 dark:text-gray-400" data-testid={testId}>
        {interpolate(t("rc3_visual_qa_ok"), {
          passed: String(check.passed ?? 0),
          asked: String(check.asked ?? 0),
          unsure: String(check.unsure ?? 0),
        })}
      </p>
    );
  }
  return (
    <div
      className="space-y-1 rounded border border-amber-200 bg-amber-50 px-3 py-1 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200"
      data-testid={testId}
      data-level={check.level}
    >
      <div className="font-bold">{interpolate(t("rc3_visual_qa_issues"), { n: String(findings.length) })}</div>
      <ul className="list-disc space-y-0.5 pl-4">
        {findings.map((f) => (
          <li key={f.id} className={f.severity === "hard" ? "text-red-700 dark:text-red-300" : undefined} data-severity={f.severity}>
            {f.question}{" "}
            {interpolate(t("rc3_visual_qa_expected_seen"), { expected: f.expected, seen: f.seen })}{" "}
            {interpolate(t("rc3_visual_qa_fix"), { fix: f.correction })}
          </li>
        ))}
      </ul>
    </div>
  );
}
