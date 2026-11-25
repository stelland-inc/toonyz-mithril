"use client";

import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Check, Lock } from "lucide-react";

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
}

/**
 * Whether a step shows as done. A step's own rule wins (never on the step on screen); without one, every step
 * before the current one is done (the position rule).
 */
function stepDone(rule: boolean | undefined, isActive: boolean, currentIndex: number, index: number): boolean {
  if (rule !== undefined) return rule && !isActive;
  return currentIndex >= 0 && index < currentIndex;
}

/** Filled connector / passed state: the brand gradient (see src/ui/styles/tokens.css). */
const FILLED = "bg-[linear-gradient(90deg,rgb(var(--m-brand-strong)),rgb(var(--m-brand)))]";

/** Id of the slot MithrilHeader renders in its centre; StageRail portals the small rail into it. */
export const HEADER_STAGE_RAIL_SLOT_ID = "mithril-header-stage-rail";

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
}: Pick<StageRailProps, "steps" | "currentStage" | "onSelect" | "isStageSkipped" | "skippedHint" | "title" | "isStageLocked" | "lockedHint" | "isStageComplete">) {
  const currentIndex = steps.findIndex((step) => step.id === currentStage);
  return (
    <ol className="flex items-center gap-1 pointer-events-auto" aria-label={title}>
      {steps.flatMap((step, index) => {
        const skipped = isStageSkipped(step.id);
        const isActive = step.id === currentStage;
        const locked = !skipped && !isActive && !!isStageLocked?.(step.id);
        const isCompleted = !locked && stepDone(isStageComplete?.(step.id), isActive, currentIndex, index);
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
              title={skipped ? skippedHint : locked ? lockedHint ?? step.label : step.label}
              aria-current={isActive ? "step" : undefined}
              aria-disabled={locked || undefined}
              className={`group flex items-center gap-2 h-9 pl-1.5 rounded-full border font-ui transition-all duration-200 motion-reduce:transition-none
                          ${isActive ? "pr-3" : "pr-1.5 min-[1700px]:pr-3"}
                          focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/70
                          ${
                            skipped
                              ? "cursor-not-allowed border-dashed border-white/15 text-ink-subtle/70"
                              : locked
                              ? "cursor-not-allowed border-transparent text-ink-subtle/60"
                              : isActive
                              ? "border-brand-strong/40 bg-brand/[0.16] text-ink shadow-[0_0_24px_-8px_rgb(var(--m-brand))]"
                              : "cursor-pointer border-transparent text-ink-muted hover:bg-white/[0.06] hover:text-ink"
                          }`}
            >
              <span
                className={`w-6 h-6 rounded-full flex items-center justify-center text-[12px] font-semibold tabular-nums shrink-0 transition-colors duration-200 ${
                  skipped
                    ? "border border-dashed border-white/20"
                    : isActive
                    ? "bg-brand-gradient text-white shadow-[0_2px_10px_-2px_rgb(var(--m-brand)/0.9)]"
                    : isCompleted
                    ? "bg-brand/20 text-brand-strong"
                    : "bg-white/[0.07] text-ink-subtle group-hover:bg-white/[0.12]"
                }`}
              >
                {locked ? <Lock size={11} strokeWidth={2.5} aria-hidden /> : !skipped && isCompleted ? <Check size={13} strokeWidth={3} aria-hidden /> : step.stepNumber}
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
  title,
  description,
  nav,
  trailing,
  compact = false,
}: StageRailProps) {
  const currentIndex = steps.findIndex((step) => step.id === currentStage);

  // Wide screens show a smaller copy of the rail in the app header's centre slot.
  const [headerSlot, setHeaderSlot] = useState<HTMLElement | null>(null);
  useEffect(() => {
    if (compact) return;
    let frame = 0;
    let tries = 0;
    const find = () => {
      const el = document.getElementById(HEADER_STAGE_RAIL_SLOT_ID);
      if (el) setHeaderSlot(el);
      else if (tries++ < 20) frame = requestAnimationFrame(find);
    };
    find();
    return () => cancelAnimationFrame(frame);
  }, [compact]);

  const rail = (
    <ol
      className={`flex items-start ${compact ? "w-full" : "flex-1 min-w-0 max-w-[960px]"}`}
      aria-label={title}
    >
      {steps.flatMap((step, index) => {
        const skipped = isStageSkipped(step.id);
        const isActive = step.id === currentStage;
        const locked = !skipped && !isActive && !!isStageLocked?.(step.id);
        // currentIndex is -1 while a tool-only stage is on screen; nothing reads as passed.
        const isCompleted = !locked && stepDone(isStageComplete?.(step.id), isActive, currentIndex, index);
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
            title={skipped ? skippedHint : locked ? lockedHint ?? step.label : step.label}
            aria-current={isActive ? "step" : undefined}
            aria-disabled={locked || undefined}
            className={`relative z-10 flex flex-col gap-1.5 w-full max-w-full rounded-lg font-ui
                        focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2
                        focus-visible:ring-brand-strong/70 focus-visible:ring-offset-surface
                        ${flushLeft ? "items-start pl-0 pr-2" : "items-center px-2"}
                        ${skipped || locked ? "cursor-not-allowed" : "cursor-pointer group"}`}
          >
            <span
              className={`w-7 h-7 rounded-full flex items-center justify-center
                          text-[11px] font-semibold tabular-nums shrink-0
                          transition-all duration-200 motion-reduce:transition-none
                          ${
                            skipped
                              ? "bg-surface border border-dashed border-white/20 text-ink-subtle"
                              : locked
                              ? "bg-white/[0.02] border border-line text-ink-subtle/60"
                              : isActive
                              ? "bg-brand-gradient text-white scale-110 shadow-[0_0_0_4px_rgb(var(--m-brand)/0.2),0_6px_16px_-4px_rgb(var(--m-brand)/0.75)]"
                              : isCompleted
                              ? "border border-brand-strong/40 bg-brand/[0.14] text-brand-strong group-hover:bg-brand/25"
                              : "bg-white/[0.04] border border-line-strong text-ink-subtle group-hover:border-white/30 group-hover:text-ink-muted"
                          }`}
            >
              {locked ? <Lock size={12} strokeWidth={2.5} aria-hidden /> : !skipped && isCompleted ? <Check size={14} strokeWidth={3} aria-hidden /> : step.stepNumber}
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
                              : locked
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
            <li key={`connector-${step.id}`} aria-hidden className="w-10 shrink-0 flex items-start pt-[13px]">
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
          </div>
          {currentIndex >= 0 && (
            <span aria-hidden className="mt-0.5 shrink-0 rounded-full border border-line bg-white/[0.04] px-2 py-0.5 font-label text-[11px] tabular-nums text-ink-muted">
              {currentIndex + 1} / {steps.length}
            </span>
          )}
          {trailing && <div className="shrink-0">{trailing}</div>}
        </div>
        <div className="px-3 pb-3 pt-3.5">{rail}</div>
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
      {headerSlot &&
        createPortal(
          <div className="hidden xl:block">
            <HeaderRail
              steps={steps}
              currentStage={currentStage}
              onSelect={onSelect}
              isStageSkipped={isStageSkipped}
              skippedHint={skippedHint}
              isStageLocked={isStageLocked}
              lockedHint={lockedHint}
              isStageComplete={isStageComplete}
              title={title}
            />
          </div>,
          headerSlot
        )}

      <div className={`relative flex items-center justify-between gap-4 ${headerSlot ? "xl:hidden" : ""}`}>
        {rail}
        {nav && <div className="shrink-0 flex justify-end">{nav}</div>}
      </div>

      <div className="relative flex items-center gap-6">
        <div className="flex-1 min-w-0">
          <h1 className="font-display text-[1.375rem] font-medium text-ink truncate leading-tight">
            {title}
          </h1>
          {description && (
            <p className="text-small text-ink-muted truncate mt-0.5">{description}</p>
          )}
        </div>
        {trailing && <div className="shrink-0">{trailing}</div>}
        {headerSlot && nav && <div className="hidden xl:flex shrink-0 justify-end">{nav}</div>}
      </div>
    </div>
  );
}
