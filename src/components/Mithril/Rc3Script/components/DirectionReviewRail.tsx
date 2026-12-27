"use client";

import { jobFailureText } from "@/lib/credits/refusal";
import { useEffect, useState, type ReactNode } from "react";
import {
  AlertOctagon,
  BookOpenText,
  Camera,
  CheckCircle,
  CircleCheck,
  CircleDashed,
  Clock,
  Image as ImageIcon,
  Loader2,
  Map as MapIcon,
  PencilLine,
  RotateCcw,
  ShieldCheck,
  TriangleAlert,
  Type,
  type LucideIcon,
} from "lucide-react";
import { cn } from "@/ui";
import { Button } from "@/features/studio/StudioButton";
import { StatusPill, type StatusTone } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import { fetchRc3PlaceNeeds, type Rc3PlaceNeeds, type Rc3Wall } from "@/lib/rc3/rc3Places";
import type { Rc3Direction, Rc3DirectionStatus, Rc3Issue, Rc3Run } from "../../services/firestore/types";
import { adviceLabel, shotIdTest, shotRuleLabel } from "../utils/directionReading";
import { STORY_REASONING_CODE_WORDS, STORY_REASONING_STAGE_WORDS, readStoryReasoning } from "../utils/storyReasoning";
import { SHOT_BUDGET } from "../utils/directionReading";
import { AGREE_KIND, FACT_KIND, REVIEW_GROUPS, VIEWPOINT_CHOICE, adviceGroup, canOverride, checkItems, stagingWarnings, type CheckItem, type Readiness, type ReviewGroup, type ReviewSeverity } from "../utils/directionReview";
import { sceneLabel, shotIdIn, shotLabel, withoutIds } from "../utils/shotLabels";
import { ReviewContinue } from "./ReviewContinue";
import { DurationAdviceNote } from "./DurationAdviceNote";

/** The codes and paths behind a sentence, one click away. */
export function TechnicalDetails({ label, children }: { label: string; children: ReactNode }) {
  return (
    <details className="mt-1.5 text-xs text-ink-muted">
      <summary className="inline-flex min-h-6 cursor-pointer items-center rounded outline-none hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/60">{label}</summary>
      <code className="mt-1 block break-words font-mono text-xs leading-relaxed">{children}</code>
    </details>
  );
}

/** Review notes: the sentence first, the codes and paths folded under "details" (handoff: no raw codes up front). */
export function IssueList({ title, issues, onOpenShot }: { title: string; issues: Rc3Issue[]; /** Takes the producer to the shot a note is about. */ onOpenShot?: (shotId: string) => void }) {
  const { t } = useLanguage();
  if (issues.length === 0) return null;
  return (
    <section className="space-y-2">
      <h5 className="text-sm font-semibold text-status-draft">{title}</h5>
      <ul className="space-y-2 text-sm">
        {issues.map((issue, index) => {
          const shotId = shotIdIn(`${issue.message} ${issue.path ?? ""}`);
          return (
            <li key={`${issue.code}-${index}`} className="rounded-xl border border-status-draft/25 bg-status-draft/[0.07] px-3.5 py-2.5">
              <p className="leading-relaxed text-ink">{withoutIds(t, issue.message)}</p>
              {onOpenShot && shotId && (
                <Button size="sm" variant="outline" className="mt-2" onClick={() => onOpenShot(shotId)}>
                  {interpolate(t("rc3_issue_open_shot"), { shot: shotLabel(t, shotId) })}
                </Button>
              )}
              <TechnicalDetails label={t("rc3_state_review_details")}>{[issue.code, issue.path, issue.repair_owner].filter(Boolean).join(" · ")}</TechnicalDetails>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Names the direction could not link, or did not use. With `nameOf` the values are ids: the name is shown, the id on hover. */
export function IdList({ title, ids, nameOf }: { title: string; ids: string[]; nameOf?: (id: string) => string }) {
  if (ids.length === 0) return null;
  return (
    <div className="space-y-1.5">
      {title && <div className="text-xs font-medium text-ink-muted">{title}</div>}
      <ul className="flex flex-wrap gap-1.5">
        {ids.map((id) => (
          <li
            key={id}
            title={id}
            className="inline-flex items-center gap-1.5 rounded-lg border border-status-draft/25 bg-status-draft/[0.08] px-2 py-1 text-xs text-status-draft"
          >
            {nameOf ? nameOf(id) : id}
          </li>
        ))}
      </ul>
    </div>
  );
}

const WALL_KEYS: Record<Rc3Wall, TranslationKey> = {
  far: "rc3_place_wall_far",
  left: "rc3_place_wall_left",
  right: "rc3_place_wall_right",
  behind: "rc3_place_wall_behind",
};

/**
 * Owner decision B-3: before the direction is approved (keyframes are drawn right after the storyboard), which walls
 * the shots face and which still have no background picture. A wall without one is invented anew in every keyframe.
 * Read only; shown with place sets; quiet when the check cannot be read.
 */
function PlateNeeds({ projectId, run, direction, onGoToSheets, labelOf }: {
  projectId: string;
  run: Rc3Run;
  direction: Rc3Direction;
  onGoToSheets?: () => void;
  /** A place's readable name when its sheet is named by its id. */
  labelOf: (name: string) => string;
}) {
  const { t } = useLanguage();
  const config = useRc3Config();
  // Keyed by the direction and its version: an edited or another direction never shows the last one's walls.
  const key = `${projectId}/${run.id}/${direction.id}/${direction.directionDigest ?? ""}`;
  const [read, setRead] = useState<{ key: string; needs: Rc3PlaceNeeds[] } | null>(null);
  // Both statuses lead to approval, and keyframes are drawn right after it.
  const enabled =
    Boolean(config?.placeSets) && (direction.status === "ready" || direction.status === "review") && Boolean(direction.direction);

  useEffect(() => {
    if (!enabled) return;
    let live = true;
    fetchRc3PlaceNeeds(projectId, run.id, direction.id)
      .then((result) => live && setRead({ key, needs: result.backgrounds }))
      .catch(() => live && setRead(null));
    return () => {
      live = false;
    };
  }, [enabled, key, projectId, run.id, direction.id]);

  const needs = read?.key === key ? read.needs : null;
  if (!enabled || !needs || needs.length === 0) return null;
  const missing = needs.flatMap((bg) => bg.walls.filter((w) => !w.covered).map((w) => ({ bg, wall: w })));
  const unread = needs.filter((bg) => !bg.hasRecord);
  if (missing.length === 0 && unread.length === 0) {
    // Only when some wall is known: shots whose wall is not known keep the word match, which says nothing here.
    if (!needs.some((bg) => bg.walls.length > 0)) return null;
    return (
      <p className="text-xs text-ink-muted" data-testid="plate-needs-ok">
        {t("rc3_direction_plates_ok")}
      </p>
    );
  }
  return (
    <section className="space-y-2 rounded-xl border border-status-draft/25 bg-status-draft/[0.07] px-3.5 py-3" data-testid="plate-needs">
      <p className="text-sm font-semibold text-ink">{t("rc3_direction_plates_title")}</p>
      <ul className="space-y-1.5 text-sm leading-relaxed text-ink-muted">
        {missing.map(({ bg, wall }) => (
          <li key={`${bg.assetId}:${wall.wall}`} data-testid={`plate-needed-${bg.backgroundId}-${wall.wall}`}>
            {interpolate(t("rc3_direction_plates_missing"), {
              place: labelOf(bg.name),
              wall: t(WALL_KEYS[wall.wall]),
              shots: wall.shots.map((id) => shotLabel(t, id)).join(", "),
            })}
          </li>
        ))}
        {unread.map((bg) => (
          <li key={`${bg.assetId}:record`} data-testid={`plate-record-missing-${bg.backgroundId}`}>
            {interpolate(t("rc3_direction_plates_no_record"), { place: labelOf(bg.name) })}
          </li>
        ))}
      </ul>
      {onGoToSheets && (
        <Button variant="outline" className="h-auto px-3 py-1 text-sm" onClick={onGoToSheets}>
          {t("rc3_direction_go_to_sheets")}
        </Button>
      )}
    </section>
  );
}

const GROUP_WORDS: Record<ReviewGroup, { label: TranslationKey; icon: LucideIcon }> = {
  blockers: { label: "rc3_review_group_blockers", icon: AlertOctagon },
  story: { label: "rc3_review_group_story", icon: BookOpenText },
  camera: { label: "rc3_review_group_camera", icon: Camera },
  staging: { label: "rc3_review_group_staging", icon: MapIcon },
  duration: { label: "rc3_review_group_duration", icon: Clock },
  text: { label: "rc3_review_group_text", icon: Type },
  sheets: { label: "rc3_review_group_sheets", icon: ImageIcon },
};

const SEVERITY_WORDS: Record<ReviewSeverity, { label: TranslationKey; tone: string }> = {
  blocker: { label: "rc3_review_severity_blocker", tone: "text-status-failed" },
  override: { label: "rc3_review_severity_override", tone: "text-status-failed" },
  warning: { label: "rc3_review_severity_warning", tone: "text-status-draft" },
  suggestion: { label: "rc3_review_severity_suggestion", tone: "text-status-info" },
};

interface ReviewItem {
  key: string;
  severity: ReviewSeverity;
  group: ReviewGroup;
  title: string;
  /** On the title, for tests and for support. */
  testId?: string;
  shotId?: string | null;
  sceneId?: string | null;
  why?: string;
  action?: string;
  code?: string;
  /** The title already says what the code means: the code stays on hover only. */
  plain?: boolean;
  /** Where the producer goes to deal with it. */
  open?: { label: string; onClick: () => void };
  body?: ReactNode;
}

function ReviewRow({ item, onOpenShot }: { item: ReviewItem; onOpenShot: (shotId: string) => void }) {
  const { t } = useLanguage();
  const severity = SEVERITY_WORDS[item.severity];
  return (
    <li className="space-y-1.5 rounded-xl border border-line bg-white/[0.02] px-3.5 py-3" data-severity={item.severity} data-code={item.code}>
      <p className={cn("flex items-center gap-1.5 text-xs font-semibold", severity.tone)}>
        {item.severity === "suggestion" ? <CircleDashed aria-hidden className="size-3.5" /> : item.severity === "warning" ? <TriangleAlert aria-hidden className="size-3.5" /> : <AlertOctagon aria-hidden className="size-3.5" />}
        {t(severity.label)}
      </p>
      <p className="text-sm font-medium leading-snug text-ink" data-testid={item.testId} title={item.code}>
        {item.title}
      </p>
      {(item.shotId || item.sceneId) && (
        <p className="text-xs">
          {item.shotId ? (
            <button
              type="button"
              onClick={() => onOpenShot(item.shotId!)}
              className="inline-flex min-h-6 items-center rounded font-medium text-brand-strong outline-none hover:underline focus-visible:ring-2 focus-visible:ring-brand-strong/60"
            >
              {shotLabel(t, item.shotId)}
            </button>
          ) : (
            <span className="text-ink-muted">{sceneLabel(t, item.sceneId!)}</span>
          )}
        </p>
      )}
      {item.why && <p className="text-[13px] leading-relaxed text-ink-muted">{item.why}</p>}
      {item.action && (
        <p className="text-[13px] leading-relaxed text-ink">
          <span className="text-ink-muted">{t("rc3_review_do")} </span>
          {item.action}
        </p>
      )}
      {item.body}
      {item.open && (
        <button
          type="button"
          onClick={item.open.onClick}
          className="inline-flex min-h-7 items-center rounded text-[13px] font-medium text-brand-strong outline-none hover:underline focus-visible:ring-2 focus-visible:ring-brand-strong/60"
        >
          {item.open.label}
        </button>
      )}
      {item.code && !item.plain && <TechnicalDetails label={t("rc3_state_review_details")}>{item.code}</TechnicalDetails>}
    </li>
  );
}

export interface ReviewContext {
  projectId: string;
  run: Rc3Run;
  direction: Rc3Direction;
  /** Where a shot rule's sentence points: an edit here, or a reason and a new run. */
  editable: boolean;
  scriptCurrent: boolean;
  /** Labels of the sheets that changed since this direction read them. */
  changedSheets: string[];
  beatTexts: Record<string, string>;
  nameOf: (id: string) => string;
  onOpenShot: (shotId: string) => void;
  onOpenStaging: () => void;
  /** Stage 4A: how many position questions hold the approval, and where they are answered. */
  holding?: number;
  /** Shots whose positions can no longer be compared: they hold it too. */
  unsure?: number;
  onOpenPositions?: () => void;
  onGoToSheets?: () => void;
}

/** Every finding of a direction that is not a check error: what to look at, and ideas. */
export function reviewFindings(t: (key: TranslationKey) => string, ctx: Omit<ReviewContext, "projectId" | "run">): ReviewItem[] {
  const { direction, beatTexts, nameOf } = ctx;
  const items: ReviewItem[] = [];
  if (direction.framingWarnings && direction.framingWarnings.length > 0) {
    items.push({
      key: "framing",
      severity: "warning",
      group: "camera",
      title: interpolate(t("rc3_direction_framing_warning"), { shots: direction.framingWarnings.map((id) => shotLabel(t, id)).join(", ") }),
      testId: "direction-framing-warning",
      why: t("rc3_review_framing_why"),
      action: t("rc3_review_framing_action"),
    });
  }
  const budget = direction.shotBudget;
  if (budget && (budget.over || budget.under) && !direction.checkErrors.includes(SHOT_BUDGET)) {
    items.push({
      key: "budget",
      severity: "warning",
      group: "duration",
      title: interpolate(t(budget.over ? "rc3_direction_shot_budget_over" : "rc3_direction_shot_budget_under"), { shots: budget.shots, target: budget.targetSec, low: budget.low, high: budget.high }),
      testId: "direction-shot-budget",
      action: t("rc3_review_budget_action"),
    });
  }
  if (direction.direction && (ctx.holding || ctx.unsure) && ctx.onOpenPositions) {
    items.push({
      key: "positions",
      severity: "blocker",
      group: "blockers",
      title: ctx.holding
        ? interpolate(t("rc4_positions_review_title"), { count: String(ctx.holding) })
        : interpolate(t("rc4_positions_review_unsure"), { count: String(ctx.unsure) }),
      testId: "direction-positions-count",
      why: t(ctx.holding ? "rc4_positions_review_why" : "rc4_positions_review_unsure_why"),
      open: { label: t("rc4_positions_open"), onClick: ctx.onOpenPositions },
    });
  }
  const waiting = direction.stateValidationSummary?.reviewScenes?.length ?? 0;
  if (direction.direction && waiting > 0) {
    items.push({
      key: "state-review",
      severity: "warning",
      group: "staging",
      title: interpolate(t("rc3_state_review_direction_count"), { count: String(waiting) }),
      testId: "direction-review-count",
      why: t("rc3_review_state_review_why"),
      open: { label: t("rc3_review_open_staging"), onClick: ctx.onOpenStaging },
    });
  }
  const staged = stagingWarnings(direction);
  if (direction.direction && staged > 0) {
    items.push({
      key: "staging",
      severity: "warning",
      group: "staging",
      title: interpolate(t("rc3_review_staging_title"), { count: String(staged) }),
      why: t("rc3_review_staging_why"),
      open: { label: t("rc3_review_open_staging"), onClick: ctx.onOpenStaging },
    });
  }
  const missing = direction.missing;
  if (missing.characters.length + missing.locations.length + (missing.items ?? []).length > 0) {
    items.push({
      key: "missing",
      severity: "warning",
      group: "sheets",
      title: t("rc3_direction_missing"),
      why: t("rc3_review_missing_why"),
      open: ctx.onGoToSheets ? { label: t("rc3_direction_go_to_sheets"), onClick: ctx.onGoToSheets } : undefined,
      body: (
        <div className="space-y-2 pt-1">
          <IdList title={t("rc3_direction_missing_characters")} ids={missing.characters} nameOf={nameOf} />
          <IdList title={t("rc3_direction_missing_locations")} ids={missing.locations} nameOf={nameOf} />
          <IdList title={t("rc3_direction_missing_items")} ids={missing.items ?? []} nameOf={nameOf} />
        </div>
      ),
    });
  }
  const named = (list: Array<{ name: string; docId: string }>) => list.map((bg) => bg.name || bg.docId);
  if (direction.unused.length > 0) {
    items.push({ key: "unused", severity: "suggestion", group: "sheets", title: t("rc3_direction_unused"), body: <IdList title="" ids={named(direction.unused)} /> });
  }
  if (direction.unlinked.length > 0) {
    items.push({ key: "unlinked", severity: "suggestion", group: "sheets", title: t("rc3_direction_unlinked"), body: <IdList title="" ids={named(direction.unlinked)} /> });
  }
  const isShot = shotIdTest(direction);
  (direction.directionAdvice ?? []).forEach((advice, index) => {
    const head = advice.ref?.split("/", 1)[0] ?? null;
    items.push({
      key: `advice-${index}`,
      severity: "suggestion",
      group: adviceGroup(advice.code),
      title: adviceLabel(t, advice, (id) => beatTexts[id], nameOf, isShot),
      shotId: head && isShot(head) ? head : null,
    });
  });
  items.push(...storyReasoningItems(t, direction, beatTexts, isShot));
  return items;
}

/**
 * Production overhaul (12-18): the Story Reasoning review, read-only. A critical issue is a warning, any other a
 * suggestion; none ever blocks approval. A review made before the latest Direction edit says so.
 */
function storyReasoningItems(
  t: (key: TranslationKey) => string,
  direction: Rc3Direction,
  beatTexts: Record<string, string>,
  isShot: (id: string) => boolean,
): ReviewItem[] {
  const review = readStoryReasoning(direction);
  if (!review) return [];
  if (review.status === "failed") {
    return [{ key: "story-reasoning-failed", severity: "suggestion", group: "story", title: t("rc4_story_reasoning_failed"), testId: "story-reasoning-failed" }];
  }
  return review.issues.map((issue, index) => {
    const shot = issue.refs.find(isShot) ?? null;
    const beats = issue.refs.filter((ref) => !isShot(ref));
    const lines = beats.map((id) => (beatTexts[id] ? `${id} “${beatTexts[id]}”` : id)).join(", ");
    return {
      key: `story-reasoning-${index}`,
      severity: issue.severity === "critical" && !review.stale ? "warning" : "suggestion",
      group: "story",
      title: interpolate(t("rc4_story_reasoning_title"), { kind: t(STORY_REASONING_CODE_WORDS[issue.code]) }),
      testId: "story-reasoning-issue",
      shotId: shot,
      why: issue.why,
      action: issue.fix,
      code: issue.code,
      body: (
        <div className="space-y-0.5 text-xs text-ink-muted">
          {lines && <p>{interpolate(t("rc4_story_reasoning_lines"), { beats: lines })}</p>}
          <p>{interpolate(t("rc4_story_reasoning_from"), { stage: t(STORY_REASONING_STAGE_WORDS[issue.introducedAt]) })}</p>
          {review.stale && <p>{t("rc4_story_reasoning_stale")}</p>}
        </div>
      ),
    };
  });
}

function checkRow(t: (key: TranslationKey) => string, item: CheckItem, editable: boolean): ReviewItem {
  const plain = shotRuleLabel(t, item.code, editable ? "editable" : "locked");
  return {
    key: item.code,
    severity: item.severity,
    group: "blockers",
    title: plain ?? t(item.words.title),
    why: t(item.words.why),
    action: plain ? undefined : t(item.words.action),
    shotId: item.shotId,
    sceneId: item.sceneId,
    code: item.code,
    plain: Boolean(plain),
  };
}

const READINESS_WORDS: Record<Readiness, { title: TranslationKey; line: TranslationKey; icon: LucideIcon; tone: string; ring: string }> = {
  approved: { title: "rc3_ready_approved", line: "rc3_ready_approved_line", icon: CheckCircle, tone: "text-status-completed", ring: "border-status-completed/35 bg-status-completed/[0.07]" },
  ready: { title: "rc3_ready_ready", line: "rc3_ready_ready_line", icon: CircleCheck, tone: "text-status-completed", ring: "border-status-completed/35 bg-status-completed/[0.07]" },
  ready_warnings: { title: "rc3_ready_warnings", line: "rc3_ready_warnings_line", icon: TriangleAlert, tone: "text-status-draft", ring: "border-status-draft/35 bg-status-draft/[0.07]" },
  needs_reason: { title: "rc3_ready_reason", line: "rc3_ready_reason_line", icon: PencilLine, tone: "text-status-draft", ring: "border-status-draft/35 bg-status-draft/[0.07]" },
  needs_fix: { title: "rc3_ready_fix", line: "rc3_ready_fix_line", icon: AlertOctagon, tone: "text-status-failed", ring: "border-status-failed/35 bg-status-failed/[0.07]" },
  outdated: { title: "rc3_ready_outdated", line: "rc3_ready_outdated_line", icon: RotateCcw, tone: "text-status-draft", ring: "border-status-draft/35 bg-status-draft/[0.07]" },
  not_ready: { title: "rc3_ready_not", line: "rc3_ready_not_line", icon: CircleDashed, tone: "text-ink-muted", ring: "border-line bg-white/[0.02]" },
};

const STATUS_KEYS: Record<Rc3DirectionStatus, TranslationKey> = {
  running: "rc3_direction_status_running",
  blocked: "rc3_direction_status_blocked",
  review: "rc3_direction_status_review",
  failed: "rc3_direction_status_failed",
  ready: "rc3_direction_status_ready",
};

export const STATUS_TONES: Record<Rc3DirectionStatus, StatusTone> = {
  running: "running",
  blocked: "blocked",
  review: "blocked",
  failed: "failed",
  ready: "ready",
};

/** Can it be approved, and on what terms: one sentence, the counts behind it, then the buttons the caller gives. */
/** The one line that says it, for places without the card. */
export function readinessTitle(state: Readiness): TranslationKey {
  return READINESS_WORDS[state].title;
}

export function ReadinessCard({ state, counts, children }: { state: Readiness; counts: Record<ReviewSeverity, number>; children?: ReactNode }) {
  const { t } = useLanguage();
  const word = READINESS_WORDS[state];
  const shown = (["blocker", "override", "warning", "suggestion"] as const).filter((severity) => counts[severity] > 0);
  return (
    <section className={cn("rounded-2xl border p-4 sm:p-5", word.ring)} aria-label={t("rc3_ws_approval")} data-testid="direction-readiness" data-state={state}>
      <p className="text-xs font-medium text-ink-muted">{t("rc3_ws_approval")}</p>
      <p className={cn("mt-1.5 flex items-center gap-2 text-base font-semibold", word.tone)}>
        <word.icon aria-hidden className="size-[18px] shrink-0" />
        {t(word.title)}
      </p>
      <p className="mt-1.5 text-sm leading-relaxed text-ink-muted">{t(word.line)}</p>
      {shown.length > 0 && (
        <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-sm">
          {shown.map((severity) => (
            <li key={severity} className="text-ink-muted" data-count={severity}>
              {t(SEVERITY_WORDS[severity].label)} <span className={cn("font-semibold tabular-nums", SEVERITY_WORDS[severity].tone)}>{counts[severity]}</span>
            </li>
          ))}
        </ul>
      )}
      {children && <div className="mt-4 space-y-3 empty:hidden">{children}</div>}
    </section>
  );
}

/**
 * Slice 3: the owner chooses where the camera stands in a shot whose camera side nobody decided. Each side of the door
 * is offered with who stands there (a proposal from the staging, never applied by itself); the camera can also take one
 * person's place (their point of view). The direction is approved again afterwards.
 */
function ViewpointChoice({ projectId, runId, direction, shotId }: { projectId: string; runId: string; direction: Rc3Direction; shotId: string }) {
  const { t } = useLanguage();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const finding = (direction.factCheck?.blocking ?? []).find((b) => b.shotId === shotId && VIEWPOINT_CHOICE.has(b.code));
  const candidates = finding?.candidates ?? [];
  if (candidates.length === 0 || !direction.directionDigest) return null;
  const choose = async (stand: string) => {
    setBusy(stand);
    setError(null);
    try {
      const response = await fetch("/api/rc3-direction/orchestrator/viewpoint", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ projectId, runId, directionId: direction.id, baseDigest: direction.directionDigest, shotId, stand }),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        // Review L1: the server's sentence names IDs and is English only; the page says it in its own words.
        setError(body.code === "viewpoint_unknown" ? t("rc4_fact_viewpoint_unknown_title") : t("rc4_fact_viewpoint_failed"));
      } else {
        setSaved(true);
      }
    } catch {
      setError(t("rc4_fact_viewpoint_failed"));
    } finally {
      setBusy(null);
    }
  };
  const option = (key: string, label: string) => (
    <li key={key}>
      <Button type="button" size="sm" variant="outline" className="h-auto min-h-8 whitespace-normal py-1.5 text-left" disabled={busy !== null} onClick={() => void choose(key)} data-testid={`viewpoint-${key}`}>
        {busy === key ? <Loader2 aria-hidden className="size-3.5 animate-spin" /> : <Camera aria-hidden className="size-3.5" />}
        {label}
      </Button>
    </li>
  );
  return (
    <div className="space-y-2 pt-1" data-testid="viewpoint-choice">
      <p className="text-xs font-medium text-ink-muted">{t("rc4_fact_viewpoint_pick")}</p>
      <ul className="flex flex-col gap-1.5">
        {candidates.flatMap((c) => [
          option(c.zone, interpolate(t("rc4_fact_viewpoint_side"), { place: c.label || t("rc4_fact_viewpoint_unnamed"), people: c.people.join(", ") || "-" })),
          // Review M2: each person with their own ID, never paired by position in two sorted lists.
          ...(c.members ?? c.entities.map((entityId) => ({ entityId, name: entityId }))).map((m) =>
            option(m.entityId, interpolate(t("rc4_fact_viewpoint_eyes"), { name: m.name }))),
        ])}
      </ul>
      {saved && <p role="status" className="text-xs text-status-completed">{t("rc4_fact_viewpoint_saved")}</p>}
      {error && <p role="alert" className="text-xs text-status-failed">{error}</p>}
    </div>
  );
}

/** Slice 3: the server's own sentence for a fact check row, one click away (it names what was said and what is approved). */
function factDetail(t: (key: TranslationKey) => string, direction: Rc3Direction, item: CheckItem): ReactNode {
  const [, code, shot] = item.code.split(":");
  const found = (direction.factCheck?.blocking ?? []).find((b) => b.code === code && b.shotId === shot);
  return found ? <TechnicalDetails label={t("rc4_fact_detail_label")}>{found.message}</TechnicalDetails> : null;
}

/** Who or what a one-truth finding is about, and in which shots. */
function agreeDetail(t: (key: TranslationKey) => string, direction: Rc3Direction, item: CheckItem) {
  const found = (direction.shotAgreement?.open ?? []).filter((f) => `${AGREE_KIND}:${f.code}:${f.shotId}` === item.code);
  if (found.length === 0) return null;
  return (
    <ul className="space-y-1 text-[13px] leading-relaxed text-ink-muted">
      {found.map((f) => (
        <li key={`${f.who ?? ""}-${f.what ?? ""}`}>
          {[f.who, f.what].filter(Boolean).join(": ")}
          {f.shots && f.shots.length > 1 ? ` ${interpolate(t("rc4_agree_in_shots"), { n: f.shots.length })}` : ""}
        </li>
      ))}
    </ul>
  );
}

/** What stands in the way, then what to look at by kind. Every row says what, where, why and what to do. */
export function DirectionReview(ctx: ReviewContext & { findings: ReviewItem[] }) {
  const { t } = useLanguage();
  const { direction, run, projectId, editable, scriptCurrent, changedSheets, findings, onOpenShot } = ctx;
  const checks = direction.direction
    ? checkItems(direction).map((item) => {
        const row = checkRow(t, item, editable);
        if (item.kind === AGREE_KIND) return { ...row, body: agreeDetail(t, direction, item) };
        if (item.kind !== FACT_KIND) return row;
        const viewpoint = VIEWPOINT_CHOICE.has(item.code.split(":")[1]) && item.shotId;
        return {
          ...row,
          body: (
            <>
              {viewpoint ? <ViewpointChoice projectId={projectId} runId={run.id} direction={direction} shotId={item.shotId!} /> : null}
              {factDetail(t, direction, item)}
            </>
          ),
        };
      })
    : [];
  const rows = [...checks, ...findings];
  const placeName = (value: string) => (/^[A-Z][A-Z0-9_]*$/.test(value) ? ctx.nameOf(value) : value);
  return (
    <section className="rounded-2xl border border-line bg-surface-raised/30" aria-label={t("rc3_ws_checks")} data-testid="direction-review-groups">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3.5 sm:px-5">
        <h3 className="flex items-center gap-2 text-sm font-semibold text-ink">
          <ShieldCheck aria-hidden className="size-4 text-brand-strong" />
          {t("rc3_ws_checks")}
        </h3>
        <StatusPill tone={STATUS_TONES[direction.status]}>{t(STATUS_KEYS[direction.status])}</StatusPill>
      </header>
      <div className="space-y-6 px-4 py-4 sm:px-5 sm:py-5">
        {(!scriptCurrent || changedSheets.length > 0) && (
          <ul className="space-y-2.5">
            {!scriptCurrent && (
              <li className="space-y-1.5 rounded-xl border border-status-draft/30 bg-status-draft/[0.07] px-3.5 py-3">
                <p className="text-sm font-medium leading-snug text-ink">{t("rc3_script_edit_direction_stale")}</p>
                <p className="text-[13px] leading-relaxed text-ink-muted">{t("rc3_review_stale_script_action")}</p>
              </li>
            )}
            {changedSheets.length > 0 && (
              <li className="space-y-1.5 rounded-xl border border-status-draft/30 bg-status-draft/[0.07] px-3.5 py-3">
                <p role="status" className="text-sm font-medium leading-snug text-ink">
                  {interpolate(t("rc3_direction_sheets_changed"), { labels: changedSheets.join(", ") })}
                </p>
                <p className="text-[13px] leading-relaxed text-ink-muted">{t("rc3_review_sheets_changed_action")}</p>
              </li>
            )}
          </ul>
        )}

        {direction.error && (
          <div className="rounded-xl border border-status-failed/30 bg-status-failed/10 px-3.5 py-3 text-sm text-status-failed">
            <span className="font-semibold" title={[direction.error.stage, direction.error.message].filter(Boolean).join(": ")}>{t("rc3_script_error")}</span>{": "}
              {jobFailureText(direction.error.message)}
          </div>
        )}

        {/* Production overhaul 12-18: the story may need more time than the chosen length; advice only. */}
        {direction.direction && (
          <DurationAdviceNote projectId={projectId} runId={run.id} directionId={direction.id} refreshKey={`${direction.status}:${direction.direction?.shots?.length ?? 0}`} testId="direction-duration-advice" />
        )}
        <IssueList title={t("rc3_direction_issues")} issues={direction.issues} />
        <ReviewContinue
          kind="direction"
          status={direction.status}
          // 12-17: only the errors an approval cannot clear with a reason stop going on past the review.
          checkErrorCount={direction.checkErrors.filter((code) => !canOverride(code)).length}
          hasResult={Boolean(direction.direction)}
          override={direction.reviewOverride}
          projectId={projectId}
          runId={run.id}
          directionId={direction.id}
          testId="direction-review"
        />

        {direction.direction && checks.length === 0 && !findings.some((item) => item.severity === "blocker") && (
          <p className="flex items-center gap-2 text-sm font-medium text-status-completed">
            <CheckCircle className="size-4 shrink-0" aria-hidden />
            {t("rc3_direction_check_clean")}
          </p>
        )}

        {REVIEW_GROUPS.map((group) => {
          const own = rows.filter((row) => row.group === group);
          const plates = group === "sheets";
          if (own.length === 0 && !plates) return null;
          const { label, icon: Icon } = GROUP_WORDS[group];
          const list = (
            <>
              {own.length > 0 && (
                <ul className="space-y-2.5">
                  {own.map((row) => (
                    <ReviewRow key={row.key} item={row} onOpenShot={onOpenShot} />
                  ))}
                </ul>
              )}
              {plates && <PlateNeeds projectId={projectId} run={run} direction={direction} onGoToSheets={ctx.onGoToSheets} labelOf={placeName} />}
            </>
          );
          return own.length > 0 ? (
            <section key={group} className="space-y-2.5" data-testid={`review-group-${group}`}>
              <h4 className={cn("flex items-center gap-2 text-[13px] font-semibold", group === "blockers" ? "text-status-failed" : "text-ink")}>
                <Icon aria-hidden className="size-4 shrink-0" />
                {t(label)}
                <span className="font-normal tabular-nums text-ink-muted">{own.length}</span>
              </h4>
              {list}
            </section>
          ) : (
            <PlateNeeds key={group} projectId={projectId} run={run} direction={direction} onGoToSheets={ctx.onGoToSheets} labelOf={placeName} />
          );
        })}
      </div>
    </section>
  );
}

/** The approve button's waiting look. */
export function ApproveButton({ label, busy, onClick }: { label: string; busy: boolean; onClick: () => void }) {
  return (
    <Button className="h-11 w-full gap-2" onClick={onClick} disabled={busy}>
      {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle className="h-4 w-4" />}
      {label}
    </Button>
  );
}
