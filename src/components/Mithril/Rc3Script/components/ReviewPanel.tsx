"use client";

import { AlertTriangle, CheckCircle, Info, OctagonAlert, RotateCcw, ShieldCheck } from "lucide-react";
import { cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type { ReviewCounts, ReviewItem, ReviewLocation, ReviewSeverity } from "../utils/reviewItems";
import { checkActions } from "../utils/scriptRepairs";

/** Most locations a card lists before "+N more". */
const MAX_LOCATIONS = 6;

const SEVERITY_KEYS: Record<ReviewSeverity, TranslationKey> = {
  blocking: "rc3_review_severity_blocking",
  warning: "rc3_check_severity_warning",
  info: "rc3_review_severity_note",
};

const SEVERITY_TONES: Record<ReviewSeverity, string> = {
  blocking: "border-status-failed/30 bg-status-failed/[0.07]",
  warning: "border-status-draft/25 bg-status-draft/[0.07]",
  info: "border-line bg-white/[0.02]",
};

const SEVERITY_TEXT: Record<ReviewSeverity, string> = {
  blocking: "text-status-failed",
  warning: "text-status-draft",
  info: "text-ink-subtle",
};

const SEVERITY_ICONS: Record<ReviewSeverity, typeof Info> = {
  blocking: OctagonAlert,
  warning: AlertTriangle,
  info: Info,
};

/** Each script check code's sentence (the backend's `check_script` and fidelity codes); `SCHEMA:…` codes share one. */
const CHECK_TITLES: Record<string, TranslationKey> = {
  UNKNOWN_LOCATION: "rc3_review_check_UNKNOWN_LOCATION",
  UNKNOWN_SOURCE: "rc3_review_check_UNKNOWN_SOURCE",
  UNKNOWN_ACTOR: "rc3_review_check_UNKNOWN_ACTOR",
  DUPLICATE_ACTOR: "rc3_review_check_DUPLICATE_ACTOR",
  UNKNOWN_EVENT: "rc3_review_check_UNKNOWN_EVENT",
  DIALOGUE_SPEAKER_COUNT: "rc3_review_check_DIALOGUE_SPEAKER_COUNT",
  DIALOGUE_DELIVERY: "rc3_review_check_DIALOGUE_DELIVERY",
  VOICEOVER_DISABLED: "rc3_review_check_VOICEOVER_DISABLED",
  VISUAL_DELIVERY: "rc3_review_check_VISUAL_DELIVERY",
  UNKNOWN_CHANGE_SOURCE: "rc3_review_check_UNKNOWN_CHANGE_SOURCE",
  REQUIRED_EVENT_MISSING: "rc3_review_check_REQUIRED_EVENT_MISSING",
  LOCKED_DIALOGUE_CHANGED: "rc3_review_check_LOCKED_DIALOGUE_CHANGED",
  DUPLICATE_BEAT: "rc3_review_check_DUPLICATE_BEAT",
  DUPLICATE_SCENE: "rc3_review_check_DUPLICATE_SCENE",
  SCHEMA: "rc3_review_check_SCHEMA",
  LOCKED_LINE_MISSING: "rc3_review_check_LOCKED_LINE_MISSING",
  LOCKED_LINE_CHANGED: "rc3_review_check_LOCKED_LINE_CHANGED",
  REQUIRED_MOMENT_MISSING: "rc3_review_check_REQUIRED_MOMENT_MISSING",
  DIALOGUE_INVENTED: "rc3_review_check_DIALOGUE_INVENTED",
};

/** A check code's sentence; a code without wording gets the general one (its code stays visible as a detail). */
export function checkTitleKey(code: string): TranslationKey {
  return CHECK_TITLES[code.split(":", 1)[0]] ?? "rc3_review_check_other";
}

/** "Scene 2, line 3", or "Scene 2" for a finding about a whole scene. */
export function useLocationLabel() {
  const { t } = useLanguage();
  return (where: ReviewLocation) =>
    where.line === null
      ? interpolate(t("rc3_script_edit_scene"), { n: String(where.scene) })
      : interpolate(t("rc3_source_checks_line"), { scene: String(where.scene), line: String(where.line) });
}

/**
 * The summary line: what needs attention before approval, what is worth a look, and notes; or that nothing is.
 * #1093 D9: `noScript` (a blocked run) leads with "No script was written" and never says "No issues found".
 */
export function ReviewSummary({ counts, noScript = false }: { counts: ReviewCounts; noScript?: boolean }) {
  const { t } = useLanguage();
  const parts: { tone: ReviewSeverity; text: string }[] = [];
  if (noScript) parts.push({ tone: "blocking", text: t("rc3_review_summary_no_script") });
  const say = (n: number, one: TranslationKey, many: TranslationKey) => (n === 1 ? t(one) : interpolate(t(many), { n: String(n) }));
  if (counts.blocking > 0)
    parts.push({ tone: "blocking", text: say(counts.blocking, "rc3_review_summary_blocking_one", "rc3_review_summary_blocking_many") });
  if (counts.review > 0)
    parts.push({ tone: "warning", text: say(counts.review, "rc3_review_summary_review_one", "rc3_review_summary_review_many") });
  if (counts.notes > 0) parts.push({ tone: "info", text: say(counts.notes, "rc3_review_summary_notes_one", "rc3_review_summary_notes_many") });

  if (parts.length === 0) {
    return (
      <p role="status" className="flex items-center gap-2 text-sm font-medium text-status-completed" data-testid="rc3-review-summary">
        <CheckCircle className="size-4 shrink-0" aria-hidden />
        {t("rc3_review_summary_clear")}
      </p>
    );
  }
  return (
    <ul role="status" className="space-y-1" data-testid="rc3-review-summary">
      {parts.map((part) => {
        const Icon = SEVERITY_ICONS[part.tone];
        return (
          <li key={part.tone} className={cn("flex items-center gap-2 text-sm font-semibold", SEVERITY_TEXT[part.tone])} data-tone={part.tone}>
            <Icon className="size-4 shrink-0" aria-hidden />
            {part.text}
          </li>
        );
      })}
    </ul>
  );
}

function Locations({ locations, unplaced = [], onGoToBeat }: { locations: ReviewLocation[]; unplaced?: string[]; onGoToBeat?: (beatId: string) => void }) {
  const { t } = useLanguage();
  const label = useLocationLabel();
  if (locations.length === 0 && unplaced.length === 0) return null;
  const shown = locations.slice(0, MAX_LOCATIONS);
  const more = locations.length - shown.length;
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs text-ink-muted">
      <span className="text-ink-subtle">{t("rc3_review_found_at")}:</span>
      {shown.map((where, i) =>
        onGoToBeat ? (
          <button
            key={`${where.beatId}-${where.line}`}
            type="button"
            onClick={() => onGoToBeat(where.beatId)}
            title={t("rc3_review_go_to_line")}
            className="rounded-full border border-line bg-white/[0.04] px-2 py-0.5 font-medium text-ink outline-none transition-colors hover:border-brand-strong/50 hover:text-brand-strong focus-visible:ring-2 focus-visible:ring-brand-strong/60"
            data-testid="rc3-review-location"
          >
            {label(where)} <span className="font-mono text-[10px] text-ink-subtle">{where.beatId}</span>
          </button>
        ) : (
          // #1091: not a link, so plain text, not a chip that looks pressable.
          <span key={`${where.beatId}-${where.line}`} className="text-ink" data-testid="rc3-review-location">
            {label(where)} <span className="font-mono text-[10px] text-ink-subtle">{where.beatId}</span>
            {i < shown.length - 1 && <span className="text-ink-subtle">,</span>}
          </span>
        )
      )}
      {more > 0 && <span>{interpolate(t("rc3_review_more"), { n: String(more) })}</span>}
      {unplaced.map((id) =>
        // #1091 D8: the backend records a scene the model left without an id as "?".
        id === "?" ? (
          <span key={id} className="text-ink-subtle" data-testid="rc3-review-unplaced">
            {t("rc3_review_unplaced_no_id")}
          </span>
        ) : (
          <span key={id} className="font-mono text-[11px] text-ink-subtle" data-testid="rc3-review-unplaced">
            {id}
          </span>
        )
      )}
    </div>
  );
}

function GoToLine({ where, onGoToBeat, label }: { where?: ReviewLocation; onGoToBeat?: (beatId: string) => void; label?: string }) {
  const { t } = useLanguage();
  if (!where || !onGoToBeat) return null;
  return (
    <button
      type="button"
      onClick={() => onGoToBeat(where.beatId)}
      className="inline-flex h-7 items-center rounded-full bg-brand/15 px-3 text-xs font-semibold text-brand-strong outline-none transition-colors hover:bg-brand/25 focus-visible:ring-2 focus-visible:ring-brand-strong/60"
      data-testid="rc3-review-go-to-line"
    >
      {label ?? t("rc3_review_go_to_line")}
    </button>
  );
}

/**
 * #1091: the ways past a check that editing cannot fix, as the server allows them. The run's own state decides what is
 * passed; the card's code decides which of these it shows (`checkActions`).
 */
export interface CheckCardActions {
  /** `reasonCanApprove` for the run's errors, and the run can be approved now (spec D3). */
  reasonCanApprove: boolean;
  /** Every error on the run allows a reason (spec §4: otherwise the override cards say "after the others"). */
  everyErrorAllowsReason: boolean;
  /** Opens the footer's reason box (spec D4). */
  onApproveWithReason?: () => void;
  /** The toolbar's run action (spec D6). */
  onRunAgain?: () => void;
  runAgainDisabled?: boolean;
  /**
   * The run is approved or outdated: nothing on a check card can be acted on, so the card says only what and where
   * (the outdated card above says what to do). Without it the "why" sentence would ask for an action no button offers.
   */
  closed?: boolean;
}

const ACTION_PRIMARY =
  "inline-flex h-7 items-center gap-1.5 rounded-full bg-brand/15 px-3 text-xs font-semibold text-brand-strong outline-none transition-colors hover:bg-brand/25 focus-visible:ring-2 focus-visible:ring-brand-strong/60 disabled:cursor-not-allowed disabled:opacity-50";
const ACTION_SECONDARY =
  "inline-flex h-7 items-center gap-1.5 rounded-full border border-line bg-white/[0.04] px-3 text-xs font-semibold text-ink outline-none transition-colors hover:border-brand-strong/50 hover:text-brand-strong focus-visible:ring-2 focus-visible:ring-brand-strong/60 disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:border-line disabled:hover:text-ink";

/** "Approve with a reason" and "Write the script again", each only where it applies. Renders nothing otherwise. */
export function CheckActionButtons({
  approveWithReason,
  runAgain,
  actions,
}: {
  approveWithReason: boolean;
  runAgain: boolean;
  actions?: CheckCardActions;
}) {
  const { t } = useLanguage();
  const showApprove = approveWithReason && Boolean(actions?.onApproveWithReason);
  const showRun = runAgain && Boolean(actions?.onRunAgain);
  if (!showApprove && !showRun) return null;
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      {showApprove && (
        <button type="button" onClick={actions!.onApproveWithReason} className={ACTION_PRIMARY} data-testid="rc3-review-approve-with-reason">
          <ShieldCheck className="size-3.5" aria-hidden />
          {t("rc3_review_approve_with_reason")}
        </button>
      )}
      {showRun && (
        <button
          type="button"
          onClick={actions!.onRunAgain}
          disabled={actions!.runAgainDisabled}
          title={t("rc3_review_run_again_hint")}
          className={ACTION_SECONDARY}
          data-testid="rc3-review-run-again"
        >
          <RotateCcw className="size-3.5" aria-hidden />
          {t("rc3_review_run_again")}
        </button>
      )}
    </span>
  );
}

/** A check card's decisions with the run's actions applied. Without `actions` it offers only "Go to line". */
export function checkCardActions(item: Extract<ReviewItem, { kind: "check" }>, actions?: CheckCardActions) {
  return checkActions(item, {
    reasonCanApprove: actions?.reasonCanApprove ?? false,
    everyErrorAllowsReason: actions?.everyErrorAllowsReason ?? true,
    canRunAgain: Boolean(actions?.onRunAgain),
  });
}

function Card({ severity, testId, children }: { severity: ReviewSeverity; testId: string; children: React.ReactNode }) {
  const { t } = useLanguage();
  const Icon = SEVERITY_ICONS[severity];
  return (
    <li className={cn("space-y-1.5 rounded-xl border px-3 py-2.5", SEVERITY_TONES[severity])} data-testid={testId} data-severity={severity}>
      <p className={cn("flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.08em]", SEVERITY_TEXT[severity])}>
        <Icon className="size-3.5 shrink-0" aria-hidden />
        {t(SEVERITY_KEYS[severity])}
      </p>
      {children}
    </li>
  );
}

/**
 * Step 2 UX: the Script step's Review panel. A summary that matches the findings, then one card per finding: what was
 * found, why it matters, where, and what to do next. "Go to line" opens the line in "Edit lines"; without `onGoToBeat`
 * (a run that cannot be edited) no such action shows. #1091: a check card offers only what the server allows for its
 * code (`checkActions`): "Go to line" where editing can fix it, else "Approve with a reason" or "Write the script
 * again" from `actions`.
 */
export function ReviewList({
  items,
  onGoToBeat,
  actions,
}: {
  items: ReviewItem[];
  onGoToBeat?: (beatId: string) => void;
  actions?: CheckCardActions;
}) {
  const { t } = useLanguage();
  const label = useLocationLabel();
  if (items.length === 0) return null;
  return (
    <ul className="space-y-2.5" data-testid="rc3-review-items">
      {items.map((item, index) => {
        switch (item.kind) {
          case "outdated":
            return (
              <Card key="outdated" severity={item.severity} testId="rc3-review-outdated">
                <h4 className="text-sm font-semibold text-ink">
                  {t(item.reason === "glossary_changed" ? "rc3_script_outdated_glossary_title" : "rc3_script_outdated_title")}
                </h4>
                <p className="text-xs leading-relaxed text-ink-muted">
                  {t(item.reason === "glossary_changed" ? "rc3_script_outdated_glossary_body" : "rc3_script_outdated_body")}
                </p>
              </Card>
            );
          case "check": {
            const decided = checkCardActions(item, actions);
            // #1091 D7: a line is a button only where editing it can clear the check.
            const goTo = decided.goToLine ? onGoToBeat : undefined;
            return (
              <Card key={`check-${item.code}`} severity={item.severity} testId={`rc3-review-check-${item.code}`}>
                <h4 className="text-sm font-semibold text-ink">{t(checkTitleKey(item.code))}</h4>
                {!actions?.closed && (
                  <p className="text-xs leading-relaxed text-ink-muted" data-testid="rc3-review-check-why">
                    {t(decided.whyKey)}
                    {decided.afterOthers && <> {t("rc3_review_reason_after_others")}</>}
                  </p>
                )}
                <Locations locations={item.locations} unplaced={item.unplaced} onGoToBeat={goTo} />
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono text-[10px] text-ink-subtle">{interpolate(t("rc3_review_check_code"), { code: item.code })}</span>
                  <span className="flex flex-wrap items-center gap-1.5">
                    <GoToLine where={item.locations[0]} onGoToBeat={goTo} />
                    <CheckActionButtons approveWithReason={decided.approveWithReason} runAgain={decided.runAgain} actions={actions} />
                  </span>
                </div>
              </Card>
            );
          }
          case "unnamedSpeaker":
            return (
              <Card key="unnamed" severity={item.severity} testId="rc3-review-unnamed-speaker">
                <h4 className="text-sm font-semibold text-ink">{t("rc3_review_unnamed_title")}</h4>
                <p className="text-xs leading-relaxed text-ink-muted">{t("rc3_review_unnamed_why")}</p>
                <Locations locations={item.locations} unplaced={item.unplaced} onGoToBeat={onGoToBeat} />
                <div className="flex justify-end">
                  <GoToLine where={item.locations[0]} onGoToBeat={onGoToBeat} />
                </div>
              </Card>
            );
          case "newNames":
            return (
              <Card key="names" severity={item.severity} testId="rc3-review-new-names">
                <h4 className="text-sm font-semibold text-ink">{t("rc3_glossary_gaps_title")}</h4>
                <p className="text-xs leading-relaxed text-ink-muted">
                  {t("rc3_glossary_gaps_hint")} {t("rc3_review_new_names_next")}
                </p>
                <ul className="space-y-2 pt-1">
                  {item.names.map(({ gap, locations, context }) => (
                    <li key={`${gap.kind}:${gap.id}`} className="space-y-1 border-t border-line/60 pt-2" data-testid={`rc3-review-name-${gap.id}`}>
                      <p className="flex min-w-0 items-baseline gap-2 text-sm">
                        <span className="font-semibold text-ink">{gap.name}</span>
                        <span className="truncate font-mono text-[10px] text-ink-subtle">{gap.id}</span>
                      </p>
                      {context && <p className="line-clamp-2 text-xs italic leading-relaxed text-ink-muted">“{context}”</p>}
                      {locations.length > 0 ? (
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="text-xs text-ink-subtle">
                            {t("rc3_review_found_at")}: {label(locations[0])}
                            {locations.length > 1 ? ` ${interpolate(t("rc3_review_more"), { n: String(locations.length - 1) })}` : ""}
                          </span>
                          <GoToLine where={locations[0]} onGoToBeat={onGoToBeat} label={t("rc3_review_review_name")} />
                        </div>
                      ) : (
                        <p className="text-xs text-ink-subtle">{t("rc3_review_name_unplaced")}</p>
                      )}
                    </li>
                  ))}
                </ul>
              </Card>
            );
          case "storyNote":
          case "scriptNote":
            return (
              <Card key={`${item.kind}-${index}`} severity={item.severity} testId={`rc3-review-${item.kind}`}>
                <h4 className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-subtle">
                  {t(item.kind === "storyNote" ? "rc3_script_story_issues" : "rc3_script_script_issues")}
                </h4>
                <p className="text-sm leading-relaxed text-ink">{item.issue.message}</p>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono text-[10px] text-ink-subtle">
                    {item.issue.code}
                    {item.issue.path ? ` · ${item.issue.path}` : ""}
                  </span>
                  <GoToLine where={item.location ?? undefined} onGoToBeat={onGoToBeat} />
                </div>
              </Card>
            );
        }
      })}
    </ul>
  );
}
