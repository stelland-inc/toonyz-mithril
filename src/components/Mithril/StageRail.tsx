"use client";

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ArrowRight, Check, Lock } from "lucide-react";
import type { Rc3StepState } from "./storySetup/stepStatus";

/**
 * StageRail — the horizontal pipeline stepper that sits directly under MithrilHeader.
 *
 * Replaces the old 2-column tile grid that lived in a 220px right panel. Three zones:
 * stage title + description on the left, the numbered rail centred, prev/next on the right.
 *
 * The connector between two steps is not decoration — it encodes state. Solid accent behind
 * a step you have already passed, flat track ahead of you, dashed across a skipped stage.
 */

export interface StageRailStep {
  id: number;
  stepNumber: number;
  label: string;
}

/** A step's real state, already in words (storySetup/stepStatus.ts). */
export interface StageRailStatus {
  state: Rc3StepState;
  /** The state's name, e.g. "In progress". */
  label: string;
  /** The short reason, e.g. "3 of 12 frames approved". */
  reason: string;
  /** Takes the producer to where this is dealt with. */
  onFix?: () => void;
}

/** States that ask the producer to look at the step again. */
const ATTENTION_STATES: readonly Rc3StepState[] = ["needs_attention", "out_of_date"];

const STATE_TONE: Record<Rc3StepState, string> = {
  complete: "border-status-completed/30 bg-status-completed/10 text-status-completed",
  ready: "border-status-completed/25 bg-status-completed/[0.06] text-status-completed",
  in_progress: "border-brand-strong/30 bg-brand/[0.12] text-brand-strong",
  needs_attention: "border-status-draft/35 bg-status-draft/10 text-status-draft",
  out_of_date: "border-status-draft/35 bg-status-draft/10 text-status-draft",
  not_started: "border-line bg-white/[0.03] text-ink-muted",
};

/** A reason that opens the place where it is dealt with. */
export function FixLink({ onClick, text, className = "" }: { onClick: () => void; text: string; className?: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={text}
      data-testid="fix-link"
      className={`group inline-flex min-w-0 items-center gap-1 rounded text-left underline decoration-current/30 underline-offset-4 outline-none transition-colors hover:decoration-current focus-visible:ring-2 focus-visible:ring-brand-strong/70 ${className}`}
    >
      <span className="min-w-0 [overflow-wrap:anywhere] sm:truncate">{text}</span>
      <ArrowRight aria-hidden className="size-3 shrink-0 transition-transform duration-150 group-hover:translate-x-0.5" />
    </button>
  );
}

/** The state of the step on screen, beside its title: a pill with the state and the reason after it. */
export function StageStatusLine({ status, note, onNoteFix }: { status?: StageRailStatus; note?: string; onNoteFix?: () => void }) {
  if (!status && !note) return null;
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 font-ui text-small" data-testid="stage-status">
      {status && (
        <>
          <span
            className={`shrink-0 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${STATE_TONE[status.state]}`}
            data-state={status.state}
          >
            {status.label}
          </span>
          {status.reason && status.onFix ? (
            <FixLink onClick={status.onFix} text={status.reason} className="text-ink-muted hover:text-ink" />
          ) : status.reason && (
            // Handoff P2 (phone): a phone cannot hover a title, so the reason wraps there and stays one line from sm up.
            <span className="min-w-0 text-ink-muted [overflow-wrap:anywhere] sm:truncate" title={status.reason}>
              {status.reason}
            </span>
          )}
        </>
      )}
      {note && (
        <span className="flex min-w-0 basis-full items-start gap-1.5 text-status-draft sm:items-center" data-testid="stage-preview-note">
          <Lock size={12} strokeWidth={2.5} aria-hidden className="mt-[0.3em] shrink-0 sm:mt-0" />
          {onNoteFix ? (
            <FixLink onClick={onNoteFix} text={note} className="text-status-draft hover:brightness-125" />
          ) : (
            <span className="min-w-0 [overflow-wrap:anywhere] sm:truncate" title={note}>
              {note}
            </span>
          )}
        </span>
      )}
    </div>
  );
}

interface StageRailProps {
  steps: StageRailStep[];
  currentStage: number;
  onSelect: (stageId: number) => void;
  isStageSkipped: (stageId: number) => boolean;
  /** Tooltip shown on a skipped step. */
  skippedHint?: string;
  /** A step whose prerequisites are not done yet (MithrilContext.isStageLocked). Not clickable. */
  isStageLocked?: (stageId: number) => boolean;
  /** Why locked steps are locked; shown as their tooltip. */
  lockedHint?: string;
  /**
   * Audit F9: whether a step is done by its own rule (true/false), or undefined to fall back to the position rule
   * (every step before the current one). Omitted, every step uses the position rule, as before.
   */
  isStageComplete?: (stageId: number) => boolean | undefined;
  /**
   * Why a step cannot be used yet (its prerequisite is missing), or undefined when it can. The step still opens, as a
   * preview, but shows a lock with this reason.
   */
  stagePrerequisiteHint?: (stageId: number) => string | undefined;
  /** A step's real state, for its tooltip and a mark on the step when it needs another look. */
  stageStatus?: (stageId: number) => StageRailStatus | undefined;
  /** The state of the step on screen, shown beside its title. */
  currentStatus?: StageRailStatus;
  /** Shown under the title when the step on screen is a preview (its prerequisite is missing). */
  previewNote?: string;
  /** Opens the place where that earlier step is finished. */
  onPreviewFix?: () => void;
  /** Heading for the stage currently on screen. */
  title: string;
  /** One-line description of the stage. Hidden when empty. */
  description?: string;
  /** Prev/next block. Omitted on mobile, which keeps its own bottom nav. */
  nav?: React.ReactNode;
  /** Right end of the title row (the balance chip on RC3 stages, #1053 S13). */
  trailing?: React.ReactNode;
  /** Compact mode: single row, horizontally scrollable, no left/right zones. */
  compact?: boolean;
  /**
   * The step's title row as the top of a page that scrolls with the window: no card, one line for the title and its
   * state. It scrolls away; the header keeps the rail and takes over Previous / Next (`headerNav`).
   */
  page?: boolean;
  /** The smaller Previous / Next for the app header, shown once the title row is out of view. Page mode only. */
  headerNav?: React.ReactNode;
  /** Why Next is held, on its own line under the title row. Page mode only. */
  nextNote?: React.ReactNode;
}

/**
 * Whether a step shows as done. A step's own rule wins, on the step on screen too; without one, every step before the
 * current one is done (the position rule, kept for the old workflow).
 */
function stepDone(rule: boolean | undefined, isActive: boolean, currentIndex: number, index: number): boolean {
  if (rule !== undefined) return rule;
  return !isActive && currentIndex >= 0 && index < currentIndex;
}

type RailProps = Pick<
  StageRailProps,
  "isStageSkipped" | "skippedHint" | "isStageLocked" | "lockedHint" | "isStageComplete" | "stagePrerequisiteHint" | "stageStatus"
>;

/** Everything a step's button shows, the same for the full rail and the header rail. */
function stepView(props: RailProps, step: StageRailStep, isActive: boolean, currentIndex: number, index: number) {
  const skipped = props.isStageSkipped(step.id);
  const locked = !skipped && !isActive && !!props.isStageLocked?.(step.id);
  const isCompleted = !skipped && !locked && stepDone(props.isStageComplete?.(step.id), isActive, currentIndex, index);
  // A missing prerequisite: the step opens as a preview, with a lock and the reason.
  const waitsFor = skipped || locked || isCompleted ? undefined : props.stagePrerequisiteHint?.(step.id);
  const status = skipped ? undefined : props.stageStatus?.(step.id);
  const attention = !locked && !waitsFor && !!status && ATTENTION_STATES.includes(status.state);
  const title = skipped
    ? props.skippedHint
    : locked
      ? props.lockedHint ?? step.label
      : waitsFor
        ? `${step.label}: ${waitsFor}`
        : status
          ? `${step.label} · ${status.label}: ${status.reason}`
          : step.label;
  return { skipped, locked, isCompleted, waitsFor, status, attention, title, showLock: locked || !!waitsFor };
}

/** A small amber mark on a step that needs another look (needs attention, out of date). */
function AttentionDot() {
  return (
    <span
      aria-hidden
      className="absolute -right-0.5 -top-0.5 size-2.5 rounded-full border-2 border-surface bg-status-draft"
      data-testid="stage-attention"
    />
  );
}

/** Filled connector / passed state: the brand gradient (see src/ui/styles/tokens.css). */
const FILLED = "bg-[linear-gradient(90deg,rgb(var(--m-brand-strong)),rgb(var(--m-brand)))]";

/** Id of the slot MithrilHeader renders in its centre; StageRail portals the small rail into it. */
export const HEADER_STAGE_RAIL_SLOT_ID = "mithril-header-stage-rail";
/** Id of the slot for Previous / Next in the same header. */
export const HEADER_STAGE_NAV_SLOT_ID = "mithril-header-stage-nav";

/** Height of the fixed app header (h-16). */
const HEADER_PX = 64;

/**
 * Whether the title row has scrolled behind the app header. The row keeps its place in the page, so nothing below it
 * moves when this changes. Told to the header through `html[data-studio-stuck]`.
 */
function useScrolledAway(enabled: boolean) {
  const ref = useRef<HTMLDivElement>(null);
  const [away, setAway] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!enabled || !el || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(
      ([entry]) => setAway(!entry.isIntersecting && entry.boundingClientRect.top < HEADER_PX),
      { rootMargin: `-${HEADER_PX}px 0px 0px 0px` }
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [enabled]);
  useEffect(() => {
    if (!away) return;
    document.documentElement.dataset.studioStuck = "";
    return () => {
      delete document.documentElement.dataset.studioStuck;
    };
  }, [away]);
  return { ref, away };
}

/** Previous / Next sliding into the app header. Kept mounted after its first use, so it can slide out again. */
function HeaderNav({ shown, children }: { shown: boolean; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    // One frame closed first, so the first appearance slides too.
    const frame = requestAnimationFrame(() => setOpen(shown));
    return () => cancelAnimationFrame(frame);
  }, [shown]);
  return (
    <div
      data-testid="header-stage-nav"
      aria-hidden={!open}
      className={`grid transition-[grid-template-columns,opacity,visibility,transform] duration-300 ease-out-expo motion-reduce:transition-none ${
        open ? "grid-cols-[1fr] opacity-100" : "invisible translate-y-1 grid-cols-[0fr] opacity-0"
      }`}
    >
      <div className="-my-3 min-w-0 overflow-hidden py-3">{children}</div>
    </div>
  );
}

/**
 * Smaller stepper shown in the centre of the (always dark) app header on wide screens. Same
 * state encoding as the full rail — accent for passed steps, flat track ahead, dashed across a
 * skipped stage — but with direct dark-theme colours, since the header ignores the light/dark toggle.
 */
function HeaderRail({
  steps,
  currentStage,
  onSelect,
  isStageSkipped,
  skippedHint,
  title,
  isStageLocked,
  lockedHint,
  isStageComplete,
  stagePrerequisiteHint,
  stageStatus,
}: Pick<
  StageRailProps,
  | "steps"
  | "currentStage"
  | "onSelect"
  | "isStageSkipped"
  | "skippedHint"
  | "title"
  | "isStageLocked"
  | "lockedHint"
  | "isStageComplete"
  | "stagePrerequisiteHint"
  | "stageStatus"
>) {
  const currentIndex = steps.findIndex((step) => step.id === currentStage);
  const railProps = { isStageSkipped, skippedHint, isStageLocked, lockedHint, isStageComplete, stagePrerequisiteHint, stageStatus };
  return (
    <ol className="flex items-center gap-1 pointer-events-auto" aria-label={title}>
      {steps.flatMap((step, index) => {
        const isActive = step.id === currentStage;
        const { skipped, locked, isCompleted, waitsFor, status, attention, title: hint, showLock } = stepView(
          railProps,
          step,
          isActive,
          currentIndex,
          index
        );
        const elements: JSX.Element[] = [];
        if (index > 0) {
          // A short bar between chips: solid accent once passed, dashed across a skipped stage.
          const prevSkipped = isStageSkipped(steps[index - 1].id);
          const dashed = skipped || prevSkipped;
          const filled = currentIndex >= 0 && index <= currentIndex;
          elements.push(
            <li key={`connector-${step.id}`} aria-hidden className="w-4 shrink-0 flex items-center">
              {dashed ? (
                <span className="w-full border-t border-dashed border-white/20" />
              ) : (
                <span
                  className={`w-full h-[2px] rounded-full transition-colors duration-300 motion-reduce:transition-none ${
                    filled ? FILLED : "bg-white/[0.12]"
                  }`}
                />
              )}
            </li>
          );
        }
        elements.push(
          <li key={step.id} className="shrink-0">
            <button
              type="button"
              onClick={() => !skipped && !locked && onSelect(step.id)}
              disabled={skipped || locked}
              title={hint}
              aria-current={isActive ? "step" : undefined}
              aria-disabled={locked || undefined}
              className={`group relative flex items-center gap-2 h-9 pl-1.5 rounded-full border font-ui transition-all duration-200 motion-reduce:transition-none
                          ${isActive ? "pr-3" : "pr-1.5 min-[1700px]:pr-3"}
                          focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/70
                          ${
                            skipped
                              ? "cursor-not-allowed border-dashed border-white/15 text-ink-subtle/70"
                              : locked
                              ? "cursor-not-allowed border-transparent text-ink-subtle/60"
                              : isActive
                              ? "border-brand-strong/40 bg-brand/[0.16] text-ink shadow-[0_0_24px_-8px_rgb(var(--m-brand))]"
                              : waitsFor
                              ? "cursor-pointer border-transparent text-ink-subtle/70 hover:bg-white/[0.04] hover:text-ink-muted"
                              : "cursor-pointer border-transparent text-ink-muted hover:bg-white/[0.06] hover:text-ink"
                          }`}
            >
              <span
                className={`relative w-6 h-6 rounded-full flex items-center justify-center text-[12px] font-semibold tabular-nums shrink-0 transition-colors duration-200 ${
                  skipped
                    ? "border border-dashed border-white/20"
                    : isActive
                    ? "bg-brand-gradient text-white shadow-[0_2px_10px_-2px_rgb(var(--m-brand)/0.9)]"
                    : isCompleted
                    ? "bg-brand/20 text-brand-strong"
                    : "bg-white/[0.07] text-ink-subtle group-hover:bg-white/[0.12]"
                }`}
              >
                {showLock ? <Lock size={11} strokeWidth={2.5} aria-hidden /> : isCompleted ? <Check size={13} strokeWidth={3} aria-hidden /> : step.stepNumber}
                {attention && <AttentionDot />}
              </span>
              {/* Below 1700px only the current step shows its name (the others keep it for
                  screen readers and in the tooltip), so the rail fits beside the project name. */}
              <span
                className={`text-[13px] leading-none whitespace-nowrap ${
                  skipped ? "line-through" : isActive ? "font-semibold" : "font-medium"
                } ${isActive ? "" : "sr-only min-[1700px]:not-sr-only"}`}
              >
                {step.label}
              </span>
              {(waitsFor || status) && <span className="sr-only">{waitsFor ?? `${status!.label}: ${status!.reason}`}</span>}
            </button>
          </li>
        );
        return elements;
      })}
    </ol>
  );
}

export default function StageRail({
  steps,
  currentStage,
  onSelect,
  isStageSkipped,
  skippedHint,
  isStageLocked,
  lockedHint,
  isStageComplete,
  stagePrerequisiteHint,
  stageStatus,
  currentStatus,
  previewNote,
  onPreviewFix,
  title,
  description,
  nav,
  trailing,
  compact = false,
  page = false,
  headerNav,
  nextNote,
}: StageRailProps) {
  const currentIndex = steps.findIndex((step) => step.id === currentStage);
  const railProps = { isStageSkipped, skippedHint, isStageLocked, lockedHint, isStageComplete, stagePrerequisiteHint, stageStatus };

  // Wide screens show a smaller copy of the rail in the app header's centre slot.
  const [headerSlot, setHeaderSlot] = useState<HTMLElement | null>(null);
  const [navSlot, setNavSlot] = useState<HTMLElement | null>(null);
  const { ref: titleRow, away } = useScrolledAway(page && !compact);
  const [wasAway, setWasAway] = useState(false);
  useEffect(() => {
    if (away) setWasAway(true);
  }, [away]);
  useEffect(() => {
    if (compact) return;
    let frame = 0;
    let tries = 0;
    const find = () => {
      const el = document.getElementById(HEADER_STAGE_RAIL_SLOT_ID);
      if (el) {
        setHeaderSlot(el);
        setNavSlot(document.getElementById(HEADER_STAGE_NAV_SLOT_ID));
      }
      else if (tries++ < 20) frame = requestAnimationFrame(find);
    };
    find();
    return () => cancelAnimationFrame(frame);
  }, [compact]);

  const rail = (
    <ol
      className={`flex items-start ${compact ? "w-full" : "flex-1 min-w-0 max-w-[960px]"}`}
      // The full rail never shrinks below its steps (80px each, 12px between them); when the step buttons do not fit
      // beside it, they wrap onto the next row instead of drawing over the rail (seen at 1024px on Final cut).
      style={compact ? undefined : { minWidth: `${steps.length * 80 + Math.max(steps.length - 1, 0) * 12}px` }}
      aria-label={title}
    >
      {steps.flatMap((step, index) => {
        const isActive = step.id === currentStage;
        // currentIndex is -1 while a tool-only stage is on screen; nothing reads as passed.
        const { skipped, locked, isCompleted, waitsFor, status, attention, title: hint, showLock } = stepView(
          railProps,
          step,
          isActive,
          currentIndex,
          index
        );
        const prevSkipped = index > 0 && isStageSkipped(steps[index - 1].id);
        const connectorDashed = skipped || prevSkipped;
        const connectorFilled = currentIndex >= 0 && index <= currentIndex;

        // Only the first step, only outside compact mode, hugs the rail's left
        // edge (matching the title below it) instead of centring in its column.
        const flushLeft = index === 0 && !compact;

        const stepButton = (
          <button
            type="button"
            onClick={() => !skipped && !locked && onSelect(step.id)}
            disabled={skipped || locked}
            title={hint}
            aria-current={isActive ? "step" : undefined}
            aria-disabled={locked || undefined}
            className={`relative z-10 flex flex-col gap-1.5 w-full max-w-full rounded-lg font-ui
                        focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2
                        focus-visible:ring-brand-strong/70 focus-visible:ring-offset-surface
                        ${flushLeft ? "items-start pl-0 pr-2" : "items-center px-2"}
                        ${skipped || locked ? "cursor-not-allowed" : "cursor-pointer group"}`}
          >
            <span
              className={`relative w-7 h-7 rounded-full flex items-center justify-center
                          text-[11px] font-semibold tabular-nums shrink-0
                          transition-all duration-200 motion-reduce:transition-none
                          ${
                            skipped
                              ? "bg-surface border border-dashed border-white/20 text-ink-subtle"
                              : locked
                              ? "bg-white/[0.02] border border-line text-ink-subtle/60"
                              : isActive
                              ? "bg-brand-gradient text-white scale-110 shadow-[0_0_0_4px_rgb(var(--m-brand)/0.2),0_6px_16px_-4px_rgb(var(--m-brand)/0.75)]"
                              : waitsFor
                              ? "bg-white/[0.02] border border-dashed border-line-strong text-ink-subtle/70 group-hover:text-ink-muted"
                              : isCompleted
                              ? "border border-brand-strong/40 bg-brand/[0.14] text-brand-strong group-hover:bg-brand/25"
                              : "bg-white/[0.04] border border-line-strong text-ink-subtle group-hover:border-white/30 group-hover:text-ink-muted"
                          }`}
            >
              {showLock ? <Lock size={12} strokeWidth={2.5} aria-hidden /> : isCompleted ? <Check size={14} strokeWidth={3} aria-hidden /> : step.stepNumber}
              {attention && <AttentionDot />}
            </span>
            <span
              // Bound by the step, never by a fixed max — a label wider than its own
              // step would otherwise bleed into the neighbouring one.
              className={`text-[11px] leading-tight w-full truncate
                          ${compact ? "sr-only" : ""}
                          ${flushLeft ? "text-left" : "text-center"}
                          transition-colors duration-200 motion-reduce:transition-none
                          ${
                            skipped
                              ? "text-ink-subtle/70 line-through"
                              : locked || waitsFor
                              ? "text-ink-subtle/60"
                              : isActive
                              ? "font-semibold text-ink"
                              : isCompleted
                              ? "text-ink-muted"
                              : "text-ink-subtle group-hover:text-ink-muted"
                          }`}
            >
              {step.label}
            </span>
            {(waitsFor || status) && <span className="sr-only">{waitsFor ?? `${status!.label}: ${status!.reason}`}</span>}
          </button>
        );

        // Compact mode (phones): every step gets an equal share of the width, so all of
        // them fit without scrolling. The connector is an absolutely-positioned span inside
        // the SAME li, running between this step's circle and the previous one (equal-width
        // columns make the centre-to-centre math line up), stopping 4px short of each 28px
        // circle so it never crosses a number or check. Names stay for screen readers; the
        // title above names the current stage.
        if (compact) {
          return (
            <li key={step.id} className="relative flex min-w-0 flex-1 flex-col items-center">
              {index > 0 && (
                connectorDashed ? (
                  <span
                    aria-hidden
                    className="absolute top-[14px] right-[calc(50%+18px)] w-[calc(100%-36px)] -translate-y-1/2 border-t-2 border-dashed border-white/15"
                  />
                ) : (
                  <span
                    aria-hidden
                    className={`absolute top-[14px] right-[calc(50%+18px)] w-[calc(100%-36px)] h-[3px] -translate-y-1/2 rounded-full transition-colors duration-300 motion-reduce:transition-none ${
                      connectorFilled ? FILLED : "bg-white/[0.08]"
                    }`}
                  />
                )
              )}
              {stepButton}
            </li>
          );
        }

        // Non-compact: the connector is its own flexible sibling <li> living BETWEEN
        // two step circles, instead of being computed from equal-column centres.
        // That's what lets the first circle sit flush at the rail's left edge
        // (aligned with the title below) while the line into step 2 still reaches
        // it exactly — a per-step centre-based line would leave a gap once step 1
        // is no longer centred in its own column, and everything after it would
        // stay put instead of following along.
        const elements: JSX.Element[] = [];
        if (index > 0) {
          elements.push(
            <li key={`connector-${step.id}`} aria-hidden className="flex min-w-3 max-w-10 flex-1 items-start pt-[13px]">
              {connectorDashed ? (
                <span className="w-full border-t-2 border-dashed border-white/15" />
              ) : (
                <span
                  className={`w-full h-[3px] rounded-full transition-colors duration-300 motion-reduce:transition-none ${
                    connectorFilled ? FILLED : "bg-white/[0.08]"
                  }`}
                />
              )}
            </li>
          );
        }
        elements.push(
          <li
            key={step.id}
            className={`relative flex flex-col shrink-0 w-20 ${flushLeft ? "items-start" : "items-center"}`}
          >
            {stepButton}
          </li>
        );
        return elements;
      })}
    </ol>
  );

  if (compact) {
    return (
      <div className="w-full border-b border-line bg-canvas/90 font-ui backdrop-blur-xl">
        <div className="flex items-start gap-3 px-4 pt-3">
          <div className="min-w-0 flex-1">
            <h1 className="font-display text-[1.125rem] font-medium leading-tight text-ink truncate">{title}</h1>
            {description && (
              <p className="mt-0.5 text-xs text-ink-muted truncate">{description}</p>
            )}
            {(currentStatus || previewNote) && (
              <div className="mt-1.5">
                <StageStatusLine status={currentStatus} note={previewNote} onNoteFix={onPreviewFix} />
              </div>
            )}
          </div>
          {currentIndex >= 0 && (
            <span aria-hidden className="mt-0.5 shrink-0 rounded-full border border-line bg-white/[0.04] px-2 py-0.5 font-label text-[11px] tabular-nums text-ink-muted">
              {currentIndex + 1} / {steps.length}
            </span>
          )}
        </div>
        {/* Its own row on a phone: beside the title it squeezed the title, state and preview note to nothing. */}
        {trailing && <div className="m-scroll flex justify-end overflow-x-auto px-4 pt-2.5">{trailing}</div>}
        <div className="px-3 pb-3 pt-3.5">{rail}</div>
      </div>
    );
  }

  const headerRail =
    headerSlot &&
    createPortal(
      <div className="hidden xl:block">
        <HeaderRail steps={steps} currentStage={currentStage} onSelect={onSelect} title={title} {...railProps} />
      </div>,
      headerSlot
    );

  if (page) {
    return (
      <div className="relative font-ui" data-testid="stage-title-row">
        {headerRail}
        {navSlot && wasAway && headerNav && createPortal(<HeaderNav shown={away}>{headerNav}</HeaderNav>, navSlot)}
        <div className={`pb-1 pt-4 ${headerSlot ? "xl:hidden" : ""}`}>{rail}</div>
        <div ref={titleRow} className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 pb-4 pt-5">
          <div className="min-w-0 max-w-full flex-1 basis-[24rem]">
            <div className="flex min-w-0 flex-wrap items-center gap-x-4 gap-y-1.5">
              <h1 className="shrink-0 font-display text-[1.75rem] font-medium leading-none tracking-[-0.01em] text-ink">{title}</h1>
              <StageStatusLine status={currentStatus} note={previewNote} onNoteFix={onPreviewFix} />
            </div>
            {description && <p className="mt-2 text-small text-ink-subtle">{description}</p>}
          </div>
          {(trailing || nav) && (
            <div className="flex max-w-full flex-wrap items-center justify-end gap-x-4 gap-y-2">
              {trailing}
              {nav}
              {nextNote && <div className="flex basis-full justify-end">{nextNote}</div>}
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    // Step rail on its own row up top, title/description + prev-next below it.
    <div
      className="relative flex flex-col gap-2 shrink-0 overflow-hidden
                 px-5 py-3.5 rounded-2xl font-ui
                 border border-line bg-surface/80 shadow-card backdrop-blur-xl"
    >
      {/* Soft violet light from the top-left, behind the title */}
      <span aria-hidden className="pointer-events-none absolute -left-24 -top-24 size-64 rounded-full bg-[radial-gradient(closest-side,rgb(var(--m-brand)/0.16),transparent)]" />
      {headerRail}

      <div className={`relative flex flex-wrap items-center justify-between gap-x-4 gap-y-2 ${headerSlot ? "xl:hidden" : ""}`}>
        {rail}
        {nav && <div className="ml-auto flex min-w-0 max-w-full shrink-0 justify-end">{nav}</div>}
      </div>

      <div className="relative flex items-center gap-6">
        <div className="flex-1 min-w-0">
          <h1 className="font-display text-[1.375rem] font-medium text-ink truncate leading-tight">
            {title}
          </h1>
          {description && (
            <p className="text-small text-ink-muted truncate mt-0.5">{description}</p>
          )}
          {(currentStatus || previewNote) && (
            <div className="mt-1.5">
              <StageStatusLine status={currentStatus} note={previewNote} onNoteFix={onPreviewFix} />
            </div>
          )}
        </div>
        {trailing && <div className="shrink-0">{trailing}</div>}
        {headerSlot && nav && <div className="hidden xl:flex shrink-0 justify-end">{nav}</div>}
      </div>
    </div>
  );
}
