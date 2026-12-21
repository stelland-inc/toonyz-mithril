"use client";

import { useEffect, useState } from "react";
import { Clock } from "lucide-react";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import {
  acceptDurationAdvice,
  dismissDurationAdvice,
  fetchDurationAdvice,
  noteState,
  reasonText,
  redoText,
  type DurationAdviceView,
  type DurationNoteChoice,
} from "../utils/durationAdvice";

export interface DurationAdviceNoteProps {
  projectId: string;
  runId: string;
  /** The Direction step passes its direction, so the suggestion also reads its shots and the model's own range. */
  directionId?: string | null;
  /** Read again when this changes (the script's digest: an edit can change what the story needs). */
  refreshKey?: string | null;
  testId?: string;
}

/**
 * Production overhaul 12-18: "This story needs about 45–52 seconds…", with "Use 48 seconds" / "Keep 30 seconds" and a
 * folded "Why". Inline and optional: never a dialog, never in the way of Next. A failed read shows nothing.
 */
export function DurationAdviceNote({ projectId, runId, directionId = null, refreshKey = null, testId = "duration-advice" }: DurationAdviceNoteProps) {
  const { t } = useLanguage();
  const [view, setView] = useState<DurationAdviceView | null>(null);
  const [choice, setChoice] = useState<DurationNoteChoice>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);

  useEffect(() => {
    let live = true;
    setChoice(null);
    setError(false);
    fetchDurationAdvice({ projectId, runId, directionId })
      .then((next) => live && setView(next))
      .catch(() => live && setView(null));
    return () => {
      live = false;
    };
  }, [projectId, runId, directionId, refreshKey]);

  const state = noteState(view, choice);
  if (state.phase === "hidden") return null;

  if (state.phase === "accepted") {
    return (
      <div role="status" className="space-y-1 rounded-xl border border-line bg-surface-raised/40 px-3.5 py-3 text-sm" data-testid={`${testId}-accepted`}>
        <p className="font-medium text-ink">{interpolate(t("rc3_duration_advice_accepted"), { sec: state.sec })}</p>
        {state.redo.length > 0 && (
          <p className="text-[13px] leading-relaxed text-ink-muted" data-testid={`${testId}-redo`}>
            {interpolate(t("rc3_duration_advice_redo"), { steps: redoText(t, state.redo) })}
          </p>
        )}
      </div>
    );
  }
  if (state.phase === "kept") {
    return (
      <p role="status" className="text-xs text-ink-muted" data-testid={`${testId}-kept`}>
        {interpolate(t("rc3_duration_advice_kept"), { sec: state.sec })}
      </p>
    );
  }

  const { advice } = state;
  const ids = { projectId, runId, directionId };
  const decide = async (accept: boolean) => {
    setBusy(true);
    setError(false);
    try {
      if (accept) {
        const result = await acceptDurationAdvice(ids, advice.recommendedSec);
        setChoice({ kind: "accepted", sec: result.targetSec, redo: result.redo ?? [] });
      } else {
        await dismissDurationAdvice(ids);
        setChoice({ kind: "kept", sec: advice.targetSec });
      }
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  };

  return (
    <aside
      className="space-y-2.5 rounded-xl border border-status-draft/30 bg-status-draft/[0.07] px-3.5 py-3"
      role="note"
      data-testid={testId}
      data-basis={advice.basis}
    >
      <p className="flex items-start gap-2 text-sm font-medium leading-snug text-ink">
        <Clock aria-hidden className="mt-0.5 size-4 shrink-0 text-status-draft" />
        <span data-testid={`${testId}-text`}>
          {interpolate(t("rc3_duration_advice_title"), {
            low: advice.suggestedLowSec,
            high: advice.suggestedHighSec,
            target: advice.targetSec,
          })}
        </span>
      </p>
      <div className="flex flex-wrap gap-2">
        <Button type="button" size="sm" disabled={busy} onClick={() => void decide(true)} data-testid={`${testId}-use`}>
          {interpolate(t("rc3_duration_advice_use"), { sec: advice.recommendedSec })}
        </Button>
        <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void decide(false)} data-testid={`${testId}-keep`}>
          {interpolate(t("rc3_duration_advice_keep"), { sec: advice.targetSec })}
        </Button>
      </div>
      {error && (
        <p role="alert" className="text-xs text-status-failed" data-testid={`${testId}-error`}>
          {t("rc3_duration_advice_error")}
        </p>
      )}
      <details className="text-[13px] text-ink-muted">
        <summary className="inline-flex min-h-6 cursor-pointer items-center rounded outline-none hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/60">
          {t("rc3_duration_advice_why")}
        </summary>
        <ul className="mt-1.5 list-disc space-y-1 pl-5 leading-relaxed" data-testid={`${testId}-reasons`}>
          {advice.reasons.map((reason) => (
            <li key={reason.key}>{reasonText(t, reason)}</li>
          ))}
        </ul>
        <p className="mt-1.5">
          {t(advice.basis === "direction" ? "rc3_duration_advice_source_direction" : "rc3_duration_advice_source_estimate")}
          {" "}
          {t("rc3_duration_advice_hint")}
        </p>
      </details>
    </aside>
  );
}
