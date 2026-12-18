"use client";

import { useMemo } from "react";
import { Loader2 } from "lucide-react";
import { cn } from "@/ui";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { jobFailureText } from "@/lib/credits/refusal";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type { Rc3ReviewRepairStage, Rc3ReviewSeverity, Rc3Run, Rc3SemanticFinding } from "../../services/firestore/types";
import { useRc3SemanticReview, type SemanticReviewStartError } from "../hooks/useRc3SemanticReview";
import { findLocations, groupFindings, semanticReviewView, type SemanticReviewView } from "../utils/semanticReview";
import { useLocationLabel } from "./ReviewPanel";
import { TechnicalDetails } from "./DirectionReviewRail";

const SEVERITY_KEYS: Record<Rc3ReviewSeverity, TranslationKey> = {
  critical: "rc3_semantic_review_severity_critical",
  major: "rc3_semantic_review_severity_major",
  minor: "rc3_semantic_review_severity_minor",
};

const STAGE_KEYS: Record<Rc3ReviewRepairStage, TranslationKey> = {
  story: "rc3_semantic_review_stage_story",
  script: "rc3_semantic_review_stage_script",
  direction: "rc3_semantic_review_stage_direction",
  assets: "rc3_semantic_review_stage_assets",
  storyboard: "rc3_semantic_review_stage_storyboard",
  generation: "rc3_semantic_review_stage_generation",
  edit: "rc3_semantic_review_stage_edit",
};

const START_ERROR_KEYS: Record<string, TranslationKey> = {
  script_changed: "rc3_semantic_review_refused_script_changed",
  review_running: "rc3_semantic_review_refused_running",
};

const NOT_RUN_KEYS: Record<string, TranslationKey> = {
  balance_too_low: "rc3_semantic_review_not_run_balance",
  no_credits: "rc3_semantic_review_not_run_no_credits",
};

/**
 * #1059: what the model found when it compared the script's meaning with the story. Advisory: it sits beside the
 * approval and changes nothing about it. Reads its own documents; renders nothing until the server says the feature is
 * on and the script is ready.
 */
export function SemanticReview({
  run,
  projectId,
  enabled,
  onGoToBeat,
}: {
  run: Rc3Run;
  projectId: string | null;
  enabled: boolean;
  onGoToBeat?: (beatId: string) => void;
}) {
  const on = enabled && run.status === "ready" && Boolean(projectId) && Boolean(run.views);
  const { reviews, readFailed, start, starting, startError } = useRc3SemanticReview({ projectId, runId: run.id, enabled: on });
  const digest = run.views?.scriptDigest;
  if (!on || !digest) return null;
  return (
    <SemanticReviewSection
      view={semanticReviewView(reviews, digest, Date.now() / 1000)}
      script={run.script}
      readFailed={readFailed}
      starting={starting}
      startError={startError}
      onStart={() => void start(digest)}
      onGoToBeat={onGoToBeat}
    />
  );
}

export function SemanticReviewSection({
  view,
  script,
  readFailed = false,
  starting = false,
  startError = null,
  onStart,
  onGoToBeat,
}: {
  view: SemanticReviewView;
  script: Rc3Run["script"];
  readFailed?: boolean;
  starting?: boolean;
  startError?: SemanticReviewStartError | null;
  onStart: () => void;
  onGoToBeat?: (beatId: string) => void;
}) {
  const { t, language } = useLanguage();
  const { kind, review, outdated } = view;
  const groups = useMemo(() => groupFindings(review?.findings ?? []), [review]);

  const header = (
    <>
      <h4 className="text-xs font-semibold uppercase tracking-[0.08em] text-status-draft">{t("rc3_semantic_review_title")}</h4>
      <p className="text-xs text-ink-muted">{t("rc3_semantic_review_hint")}</p>
    </>
  );
  if (readFailed) {
    return (
      <section className="space-y-2" data-testid="rc3-semantic-review" data-state="unreadable">
        {header}
        <p className="text-sm text-status-failed">{t("rc3_semantic_review_unreadable")}</p>
      </section>
    );
  }
  if (kind === "loading") return null;

  const reason = () => {
    switch (kind) {
      case "never":
        return t("rc3_semantic_review_never");
      case "failed":
        return review?.error?.message
          ? interpolate(t("rc3_semantic_review_failed_why"), { reason: jobFailureText(review.error.message, language) })
          : t("rc3_semantic_review_failed");
      case "lost":
        return t("rc3_semantic_review_lost");
      case "notRun":
        return t(NOT_RUN_KEYS[review?.refusalCode ?? ""] ?? "rc3_semantic_review_not_run");
      case "blocked":
        return t("rc3_semantic_review_blocked");
      case "superseded":
        return t("rc3_semantic_review_superseded");
      default:
        return null;
    }
  };
  const why = reason();
  // A review running on an earlier version does not stop one of this version.
  const canStart = kind !== "running" || outdated;
  const startErrorText = startError
    ? startError.code && startError.code in START_ERROR_KEYS
      ? t(START_ERROR_KEYS[startError.code])
      : startError.message || t("rc3_semantic_review_start_failed")
    : null;

  return (
    <section className="space-y-2" data-testid="rc3-semantic-review" data-state={kind} data-outdated={outdated ? "yes" : "no"}>
      {header}
      {outdated && kind !== "superseded" && (
        <p role="status" className="text-sm font-medium text-status-draft" data-testid="rc3-semantic-review-outdated">
          {t("rc3_semantic_review_outdated")}
        </p>
      )}
      {kind === "running" && (
        <p role="status" className="flex items-center gap-2 text-sm text-ink-muted">
          <Loader2 className="size-4 shrink-0 animate-spin" aria-hidden />
          {t("rc3_semantic_review_running")}
        </p>
      )}
      {why && <p className="break-words text-sm text-ink-muted">{why}</p>}
      {kind === "done" && groups.length === 0 && !review?.issues.length && (
        <p className="text-sm text-ink-muted">{t("rc3_semantic_review_none")}</p>
      )}

      {review && (
        <div className={cn("space-y-3", outdated && "opacity-60")} data-testid="rc3-semantic-review-result">
          {groups.map((group) => (
            <div key={group.severity} className="space-y-2" data-testid={`rc3-semantic-review-${group.severity}`}>
              <p className="text-xs font-semibold text-ink-muted">
                {interpolate(t(SEVERITY_KEYS[group.severity]), { n: String(group.findings.length) })}
              </p>
              <ul className="space-y-2">
                {group.findings.map((finding, i) => (
                  <Finding key={i} finding={finding} script={script} onGoToBeat={onGoToBeat} />
                ))}
              </ul>
            </div>
          ))}
          {review.issues.length > 0 && (
            <ul className="space-y-1 text-sm text-ink-muted" data-testid="rc3-semantic-review-issues">
              {review.issues.map((issue, i) => (
                <li key={i}>{issue.message}</li>
              ))}
            </ul>
          )}
          {review.unverifiedItems.length > 0 && (
            <details className="text-sm" data-testid="rc3-semantic-review-unverified">
              <summary className="cursor-pointer text-xs text-ink-muted">
                {interpolate(t("rc3_semantic_review_unverified"), { n: String(review.unverifiedItems.length) })}
              </summary>
              <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-ink-muted">
                {review.unverifiedItems.map((item, i) => (
                  <li key={i}>{item}</li>
                ))}
              </ul>
            </details>
          )}
        </div>
      )}

      {startErrorText && (
        <p role="alert" className="text-sm text-status-failed">
          {startErrorText}
        </p>
      )}
      {canStart && (
        <Button variant="outline" size="sm" onClick={onStart} disabled={starting} data-testid="rc3-semantic-review-start">
          {starting && <Loader2 className="animate-spin" aria-hidden />}
          {t(kind === "never" ? "rc3_semantic_review_start" : "rc3_semantic_review_again")}
        </Button>
      )}
    </section>
  );
}

function Finding({
  finding,
  script,
  onGoToBeat,
}: {
  finding: Rc3SemanticFinding;
  script: Rc3Run["script"];
  onGoToBeat?: (beatId: string) => void;
}) {
  const { t } = useLanguage();
  const locationLabel = useLocationLabel();
  const places = useMemo(() => findLocations(script, finding.location), [script, finding.location]);
  return (
    <li className="space-y-1 rounded-xl border border-status-draft/25 bg-status-draft/[0.07] px-3 py-2.5 text-sm">
      <p className="leading-relaxed text-ink">{finding.observation}</p>
      <p className="text-xs leading-relaxed text-ink-muted">
        {interpolate(t("rc3_semantic_review_fix"), { fix: finding.suggested_fix })}
      </p>
      <p className="text-xs text-ink-subtle">
        {interpolate(t("rc3_semantic_review_repair"), { stage: t(STAGE_KEYS[finding.repair_stage]) })}
      </p>
      {onGoToBeat && places.length > 0 && (
        <div className="flex flex-wrap gap-x-3 gap-y-1">
          {places.map((place) => (
            <button
              key={`${place.beatId}-${place.line}`}
              type="button"
              onClick={() => onGoToBeat(place.beatId)}
              className="text-xs font-medium text-brand-strong underline-offset-4 outline-none hover:underline focus-visible:underline"
              data-testid="rc3-semantic-review-go-to-line"
            >
              {locationLabel(place)}
            </button>
          ))}
        </div>
      )}
      {finding.location && <TechnicalDetails label={t("rc3_state_review_details")}>{finding.location}</TechnicalDetails>}
    </li>
  );
}
