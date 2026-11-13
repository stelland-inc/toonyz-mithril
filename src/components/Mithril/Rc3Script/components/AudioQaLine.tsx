"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import type { Rc3AudioQa } from "../../services/firestore/types";

const KIND_KEYS: Record<string, TranslationKey> = {
  true_peak: "rc3_audio_qa_true_peak",
  clipping: "rc3_audio_qa_clipping",
  silence: "rc3_audio_qa_silence",
  loudness: "rc3_audio_qa_loudness",
  truncation: "rc3_audio_qa_truncation",
  intelligibility: "rc3_audio_qa_intelligibility",
};

const LEVEL_STYLE: Record<string, string> = {
  ok: "text-gray-600 dark:text-gray-400",
  warn: "text-amber-700 dark:text-amber-300",
  fail: "text-red-700 dark:text-red-300",
};

function value(kind: string, raw: unknown): string {
  if (typeof raw !== "number") return String(raw ?? "-");
  if (kind === "silence") return String(Math.round(raw * 100));
  return kind === "intelligibility" ? raw.toFixed(2) : raw.toFixed(1);
}

/**
 * Audio V5: the warn-only audio QA record of a clip or a cut (audit §7.5): the worst level, then
 * each check that is not ok. Nothing is blocked by it.
 */
export function AudioQaLine({ qa, testId }: { qa: Rc3AudioQa | null | undefined; testId: string }) {
  const { t } = useLanguage();
  if (!qa) return null;
  if (qa.error) {
    return (
      <p className={`text-xs ${LEVEL_STYLE.warn}`} data-testid={testId}>
        {interpolate(t("rc3_audio_qa_failed"), { error: qa.error })}
      </p>
    );
  }
  const issues = qa.checks.filter((c) => c.level !== "ok");
  const level = t(qa.level === "fail" ? "rc3_audio_qa_level_fail" : qa.level === "warn" ? "rc3_audio_qa_level_warn" : "rc3_audio_qa_level_ok");
  return (
    <p className={`text-xs ${LEVEL_STYLE[qa.level] ?? LEVEL_STYLE.ok}`} data-testid={testId}>
      {interpolate(t("rc3_audio_qa"), { level })}
      {issues.map((c) => {
        const key = KIND_KEYS[c.kind];
        return (
          <span key={c.kind}>
            {" · "}
            {key
              ? interpolate(t(key), { value: value(c.kind, c.value), target: value(c.kind, c.target) })
              : c.message}
          </span>
        );
      })}
    </p>
  );
}
