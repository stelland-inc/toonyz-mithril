"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type { Rc3NarrativeCheck, Rc3NarrativePart, Rc3NarrativePlanSummary } from "../../services/firestore/types";

const PART_LABELS: Record<Rc3NarrativePart, TranslationKey> = {
  setup: "rc3_story_plan_part_setup",
  inciting_incident: "rc3_story_plan_part_inciting_incident",
  rising_action: "rc3_story_plan_part_rising_action",
  climax: "rc3_story_plan_part_climax",
  resolution: "rc3_story_plan_part_resolution",
};

/** The wording for each check code; a code the backend adds later is skipped until it gets one. */
const CHECK_MESSAGES: Record<string, TranslationKey> = {
  CLIMAX_MISSING: "rc3_story_plan_check_CLIMAX_MISSING",
  RESOLUTION_MISSING: "rc3_story_plan_check_RESOLUTION_MISSING",
  RESOLUTION_BEFORE_CLIMAX: "rc3_story_plan_check_RESOLUTION_BEFORE_CLIMAX",
  BEAT_MISSING: "rc3_story_plan_check_BEAT_MISSING",
  CARRIER_MISSING: "rc3_story_plan_check_CARRIER_MISSING",
  DURATION_OFF: "rc3_story_plan_check_DURATION_OFF",
};

/** A plan the script was written from (`ready` or `repaired`); none for a run without one or that fell back. */
export function hasStoryPlan(plan: Rc3NarrativePlanSummary | null | undefined): plan is Rc3NarrativePlanSummary {
  return usablePlan(plan);
}

function usablePlan(plan: Rc3NarrativePlanSummary | null | undefined): boolean {
  return Boolean(plan && (plan.status === "ready" || plan.status === "repaired") && plan.premise);
}

/** Why a run has no plan, in plain words: the stage was skipped or its plan could not be used. */
const NO_PLAN_REASONS: Record<string, TranslationKey> = {
  trailer: "rc3_story_plan_skipped_trailer",
  no_target: "rc3_story_plan_skipped_no_target",
  source_too_long: "rc3_story_plan_skipped_source_too_long",
  truncated: "rc3_story_plan_failed_truncated",
  still_invalid: "rc3_story_plan_failed_still_invalid",
};

/** The message for a run whose plan was skipped or failed; null when the run has a plan or no plan record. */
export function storyPlanMissingReason(plan: Rc3NarrativePlanSummary | null | undefined): TranslationKey | null {
  if (!plan || usablePlan(plan)) return null;
  if (plan.status === "skipped") return NO_PLAN_REASONS[plan.reason ?? ""] ?? "rc3_story_plan_skipped_other";
  return NO_PLAN_REASONS[plan.reason ?? ""] ?? "rc3_story_plan_failed_other";
}

/** Whether the run shows the Story plan panel: with its plan, or with why it has none (any run of the switch). */
export function showsStoryPlanPanel(plan: Rc3NarrativePlanSummary | null | undefined): boolean {
  return hasStoryPlan(plan) || storyPlanMissingReason(plan) !== null;
}

/**
 * Stream B: how the whole story was read and planned for the chosen length before the script was written: the story
 * in one line, the climax and why, what was shortened or left out and what that cost, and the time for each part.
 * Then the script compared with the plan (warn-only). For a run whose plan was skipped or could not be used, says so
 * and why, in plain words. Renders nothing for a run with no plan record (the backend switch
 * `rc4_narrative_plan_enabled` off, or an older run).
 */
export function StoryPlanSummary({
  plan,
  check,
  scriptDigest,
}: {
  plan: Rc3NarrativePlanSummary | null | undefined;
  check?: Rc3NarrativeCheck | null;
  scriptDigest?: string | null;
}) {
  const { t } = useLanguage();
  const missing = storyPlanMissingReason(plan);
  if (missing) {
    return (
      <section className="space-y-1 text-sm" data-testid="rc3-story-plan-missing">
        <p className="leading-relaxed text-ink">{t(missing)}</p>
        <p className="text-xs text-ink-muted">{t("rc3_story_plan_missing_hint")}</p>
      </section>
    );
  }
  if (!hasStoryPlan(plan)) return null;

  const compressed = plan.compressed ?? [];
  const dropped = plan.dropped ?? [];
  const tradeoffs = plan.tradeoffs ?? [];
  const parts = plan.parts ?? [];
  const warnings = (check?.warnings ?? []).filter((w) => CHECK_MESSAGES[w.code]);
  const stale = Boolean(check && scriptDigest && check.scriptDigest && check.scriptDigest !== scriptDigest);

  const warningText = (w: Rc3NarrativeCheck["warnings"][number]) =>
    interpolate(t(CHECK_MESSAGES[w.code]), {
      event: w.code === "CARRIER_MISSING" ? (w.carrierEvent ?? w.event ?? "") : (w.event ?? ""),
      total: String(w.totalSec ?? ""),
      target: String(w.targetSec ?? ""),
    });

  return (
    <section className="space-y-4 text-sm" data-testid="rc3-story-plan">
      {plan.targetDurationSec ? (
        <p className="text-xs text-ink-muted">
          {interpolate(t("rc3_story_plan_hint"), { seconds: String(plan.targetDurationSec) })}
        </p>
      ) : null}
      {plan.sentToScript === false && (
        <p className="text-xs text-status-draft" data-testid="rc3-story-plan-not-sent">
          {t("rc3_story_plan_not_sent")}
        </p>
      )}

      <div className="space-y-1">
        <h4 className="text-xs font-semibold text-ink-muted">{t("rc3_story_plan_premise")}</h4>
        <p className="leading-relaxed text-ink">{plan.premise}</p>
      </div>

      {plan.climax && (
        <div className="space-y-1">
          <h4 className="text-xs font-semibold text-ink-muted">{t("rc3_story_plan_climax")}</h4>
          <p className="leading-relaxed text-ink">{plan.climax.event}</p>
          <p className="text-xs leading-relaxed text-ink-muted">
            <span className="font-medium">{t("rc3_story_plan_climax_why")}</span> {plan.climax.reason}
          </p>
        </div>
      )}

      {parts.length > 0 && (
        <div className="space-y-1.5">
          <h4 className="text-xs font-semibold text-ink-muted">{t("rc3_story_plan_time")}</h4>
          <ul className="space-y-1" data-testid="rc3-story-plan-parts">
            {parts.map((p, i) => (
              <li key={`${p.part}-${i}`} className="flex items-baseline justify-between gap-3">
                <span className="text-ink">{PART_LABELS[p.part] ? t(PART_LABELS[p.part]) : p.part}</span>
                <span className="tabular-nums text-ink-muted">
                  {interpolate(t("rc3_story_plan_seconds"), { seconds: String(p.seconds) })}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="space-y-1.5">
        <h4 className="text-xs font-semibold text-ink-muted">{t("rc3_story_plan_shortened")}</h4>
        {compressed.length === 0 && dropped.length === 0 ? (
          <p className="text-ink-muted">{t("rc3_story_plan_nothing_cut")}</p>
        ) : (
          <ul className="space-y-2" data-testid="rc3-story-plan-cuts">
            {compressed.map((c, i) => (
              <li key={`c${i}`} className="leading-relaxed text-ink">
                {interpolate(t("rc3_story_plan_merged"), { events: (c.events ?? []).join(" · "), into: c.into })}
              </li>
            ))}
            {dropped.map((d, i) => (
              <li key={`d${i}`} className="space-y-0.5">
                <p className="leading-relaxed text-ink">{interpolate(t("rc3_story_plan_left_out"), { event: d.event })}</p>
                {d.reason && <p className="text-xs leading-relaxed text-ink-muted">{d.reason}</p>}
                {d.carriedBy && (
                  <p className="text-xs leading-relaxed text-ink-muted">
                    {interpolate(t("rc3_story_plan_carried_by"), { carrier: d.carriedBy })}
                  </p>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      {tradeoffs.length > 0 && (
        <div className="space-y-1.5">
          <h4 className="text-xs font-semibold text-ink-muted">{t("rc3_story_plan_tradeoffs")}</h4>
          <ul className="list-disc space-y-1 pl-4 text-ink" data-testid="rc3-story-plan-tradeoffs">
            {tradeoffs.map((line, i) => (
              <li key={i} className="leading-relaxed">{line}</li>
            ))}
          </ul>
        </div>
      )}

      {warnings.length > 0 && (
        <div className="space-y-1.5" data-testid="rc3-story-plan-checks">
          <h4 className="text-xs font-semibold text-status-draft">{t("rc3_story_plan_checks")}</h4>
          <p className="text-xs text-ink-muted">{t(stale ? "rc3_story_plan_checks_stale" : "rc3_story_plan_checks_hint")}</p>
          <ul className="space-y-2">
            {warnings.map((w, i) => (
              <li
                key={i}
                className="rounded-xl border border-status-draft/25 bg-status-draft/[0.07] px-3 py-2.5 leading-relaxed text-ink"
              >
                {warningText(w)}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
