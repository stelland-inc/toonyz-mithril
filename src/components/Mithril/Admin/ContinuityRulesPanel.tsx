"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";
import { ChevronRight, RotateCcw } from "lucide-react";
import { Button, Collapse, StatusBadge, cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import {
  ContinuityRulesError,
  continuityRulesView,
  dayOf,
  fetchContinuityRules,
  RULE_NAME_KEYS,
  type ContinuityRuleView,
  type ContinuityRulesResponse,
  type ContinuityRulesView,
} from "@/lib/rc3/continuityRules";

/**
 * RC4 E4c (owner decisions U-E4c-1 to U-E4c-7, 2026-11-18): the admin's read-only "Continuity rules" tab. Each check
 * either needs the owner's answer (S2) or only shows as a warning (S1); a check becomes a warning on its own after enough
 * answers that chose the AI's version. Plain language first; rule codes and stored reasons only under "Details". It
 * hides itself where the v4 path is off (`not_found`). Nothing here writes.
 */
type State =
  | { kind: "loading" }
  | { kind: "hidden" }
  | { kind: "error" }
  | { kind: "ready"; view: ContinuityRulesView };

export default function ContinuityRulesPanel({
  load = fetchContinuityRules,
}: {
  load?: () => Promise<ContinuityRulesResponse>;
}) {
  const { t } = useLanguage();
  const [state, setState] = useState<State>({ kind: "loading" });

  const refresh = useCallback(() => {
    setState({ kind: "loading" });
    load()
      .then((data) => setState({ kind: "ready", view: continuityRulesView(data) }))
      .catch((error: unknown) =>
        setState(
          error instanceof ContinuityRulesError && error.code === "not_found" ? { kind: "hidden" } : { kind: "error" }
        )
      );
  }, [load]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  if (state.kind === "hidden") return null;
  return (
    <section className="mx-auto max-w-3xl space-y-6" data-testid="continuity-rules">
      <h2 className="text-title font-semibold text-ink">{t("rc3_continuity_rules_title")}</h2>
      {state.kind === "loading" && <p className="text-small text-ink-subtle">{t("rc3_continuity_rules_loading")}</p>}
      {state.kind === "error" && (
        <div
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-status-failed/30 bg-status-failed/5 p-4"
          role="alert"
          data-testid="continuity-rules-error"
        >
          <p className="text-body text-ink">{t("rc3_continuity_rules_error")}</p>
          <Button variant="secondary" size="sm" onClick={refresh}>
            <RotateCcw aria-hidden className="size-4" />
            {t("rc3_continuity_rules_retry")}
          </Button>
        </div>
      )}
      {state.kind === "ready" && <Ready view={state.view} />}
    </section>
  );
}

function Ready({ view }: { view: ContinuityRulesView }) {
  const { t } = useLanguage();
  const summary: Record<ContinuityRulesView["summary"], string> = {
    missing: t("rc3_continuity_rules_summary_missing"),
    invalid: t("rc3_continuity_rules_summary_invalid"),
    all_answer: t("rc3_continuity_rules_summary_all_answer"),
    some_warnings: interpolate(t("rc3_continuity_rules_summary_some_warnings"), { count: String(view.warnings) }),
  };
  return (
    <>
      <p className="text-body text-ink-muted">
        {interpolate(t("rc3_continuity_rules_intro"), {
          percent: String(view.thresholdPercent),
          min: String(view.minLabels),
        })}
      </p>
      <div
        className={cn(
          "rounded-xl border p-4 text-body",
          view.summary === "invalid" ? "border-status-failed/30 bg-status-failed/5" : "border-line bg-surface"
        )}
        data-testid="continuity-rules-summary"
      >
        <p className="text-ink">{summary[view.summary]}</p>
        {view.summary !== "missing" && (
          // The missing record's summary already says it is not calibrated (browser check: no repeated line).
          <p className="mt-1 text-small text-ink-muted" data-testid="continuity-rules-when">
            {view.lastChange
              ? interpolate(t("rc3_continuity_rules_last_change"), { date: dayOf(view.lastChange) })
              : view.calibrated
                ? t("rc3_continuity_rules_no_change")
                : t("rc3_continuity_rules_not_calibrated")}
          </p>
        )}
      </div>
      <ul className="space-y-3" aria-label={t("rc3_continuity_rules_list")}>
        {view.rules.map((rule) => (
          <RuleRow key={rule.ruleId} rule={rule} min={view.minLabels} />
        ))}
      </ul>
      <Folded label={t("rc3_continuity_rules_always_title")} testId="continuity-rules-always">
        <p className="text-small text-ink-muted">{t("rc3_continuity_rules_always_help")}</p>
        <ul className="mt-2 space-y-2">
          {view.groups.map((group) => (
            <li key={group.key}>
              <p className="text-small font-medium text-ink">{t(group.key)}</p>
              <p className="font-label text-micro text-ink-subtle">{group.rules.join(", ")}</p>
            </li>
          ))}
        </ul>
      </Folded>
      <Folded label={t("rc3_continuity_rules_history_title")} testId="continuity-rules-history">
        {view.history.length === 0 ? (
          <p className="text-small text-ink-muted">{t("rc3_continuity_rules_no_change")}</p>
        ) : (
          <ul className="space-y-1.5">
            {view.history.map((entry, index) => (
              <li key={`${entry.at}-${index}`} className="text-small text-ink-muted">
                {interpolate(
                  t(
                    entry.kind === "warning"
                      ? "rc3_continuity_rules_history_warning"
                      : entry.kind === "answer"
                        ? "rc3_continuity_rules_history_answer"
                        : "rc3_continuity_rules_history_other"
                  ),
                  { date: dayOf(entry.at), rules: entry.rules.map((r) => ruleName(t, r)).join(", ") }
                )}
              </li>
            ))}
          </ul>
        )}
      </Folded>
    </>
  );
}

function ruleName(t: (key: TranslationKey) => string, ruleId: string): string {
  const key = RULE_NAME_KEYS[ruleId];
  return key ? t(key) : ruleId;
}

function RuleRow({ rule, min }: { rule: ContinuityRuleView; min: number }) {
  const { t } = useLanguage();
  return (
    <li className="rounded-xl border border-line bg-surface p-4" data-testid={`continuity-rule-${rule.ruleId}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="min-w-0 flex-1 text-body font-medium text-ink">{ruleName(t, rule.ruleId)}</p>
        <StatusBadge status={rule.stage === "S1" ? "info" : "draft"}>
          {t(rule.stage === "S1" ? "rc3_continuity_rules_stage_warning" : "rc3_continuity_rules_stage_answer")}
        </StatusBadge>
      </div>
      <p className="mt-1.5 text-small text-ink-muted">
        {rule.answers === 0
          ? t("rc3_continuity_rules_no_answers")
          : interpolate(t("rc3_continuity_rules_answers"), { answers: String(rule.answers), min: String(min) })}
        {rule.sharePercent != null && (
          <> · {interpolate(t("rc3_continuity_rules_share"), { percent: String(rule.sharePercent) })}</>
        )}
      </p>
      {rule.ready && <p className="mt-1 text-small text-status-draft">{t("rc3_continuity_rules_ready")}</p>}
      {rule.countFrom && (
        <p className="mt-1 text-small text-ink-muted">
          {interpolate(t("rc3_continuity_rules_returned"), { date: dayOf(rule.countFrom) })}
        </p>
      )}
      <Details rule={rule} />
    </li>
  );
}

function Details({ rule }: { rule: ContinuityRuleView }) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  return (
    <div className="mt-2" data-testid={`continuity-rule-details-${rule.ruleId}`}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="inline-flex items-center gap-1 rounded-md text-small text-ink-subtle transition-colors duration-200 hover:text-ink-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/70"
      >
        <ChevronRight aria-hidden className={cn("size-3 transition-transform duration-200 ease-out-expo", open && "rotate-90")} />
        {t("rc3_continuity_rules_details")}
      </button>
      <Collapse open={open}>
        <div className="mt-1.5 space-y-0.5 border-l border-line pl-3 text-small text-ink-subtle">
          <div className="font-label">{rule.ruleId}</div>
          {rule.since ? <div>{interpolate(t("rc3_continuity_rules_since"), { date: dayOf(rule.since) })}</div> : null}
          {rule.reason ? <div>{rule.reason}</div> : null}
        </div>
      </Collapse>
    </div>
  );
}

function Folded({ label, testId, children }: { label: string; testId: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-xl border border-line bg-surface" data-testid={testId}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full items-center gap-2 rounded-xl px-4 py-3 text-left text-body font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/70"
      >
        <ChevronRight aria-hidden className={cn("size-4 transition-transform duration-200 ease-out-expo", open && "rotate-90")} />
        {label}
      </button>
      <Collapse open={open}>
        <div className="px-4 pb-4">{children}</div>
      </Collapse>
    </div>
  );
}
