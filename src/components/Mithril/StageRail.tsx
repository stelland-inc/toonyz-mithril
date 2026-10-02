"use client";

import { useEffect, useState } from "react";
import { createPortal } from "react-dom";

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
  /** Heading for the stage currently on screen. */
  title: string;
  /** One-line description of the stage. Hidden when empty. */
  description?: string;
  /** Prev/next block. Omitted on mobile, which keeps its own bottom nav. */
  nav?: React.ReactNode;
  /** Compact mode: single row, horizontally scrollable, no left/right zones. */
  compact?: boolean;
}

const ACCENT = "#619CD1";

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
}: Pick<StageRailProps, "steps" | "currentStage" | "onSelect" | "isStageSkipped" | "skippedHint" | "title">) {
  const currentIndex = steps.findIndex((step) => step.id === currentStage);
  return (
    <ol className="flex items-start pointer-events-auto" aria-label={title}>
      {steps.flatMap((step, index) => {
        const skipped = isStageSkipped(step.id);
        const isActive = step.id === currentStage;
        const isCompleted = currentIndex >= 0 && index < currentIndex;
        const prevSkipped = index > 0 && isStageSkipped(steps[index - 1].id);
        const connectorDashed = skipped || prevSkipped;
        const connectorFilled = currentIndex >= 0 && index <= currentIndex;
        const elements: JSX.Element[] = [];
        if (index > 0) {
          elements.push(
            <li key={`connector-${step.id}`} aria-hidden className="w-5 shrink-0 flex items-start pt-[9px]">
              {connectorDashed ? (
                <span className="w-full border-t border-dashed border-white/25" />
              ) : (
                <span
                  className={`w-full h-[2px] rounded-full transition-colors duration-300 motion-reduce:transition-none ${
                    connectorFilled ? "" : "bg-white/15"
                  }`}
                  style={connectorFilled ? { backgroundColor: ACCENT } : undefined}
                />
              )}
            </li>
          );
        }
        elements.push(
          <li key={step.id} className="relative flex flex-col items-center shrink-0 w-[68px]">
            <button
              type="button"
              onClick={() => !skipped && onSelect(step.id)}
              disabled={skipped}
              title={skipped ? skippedHint : step.label}
              aria-current={isActive ? "step" : undefined}
              className={`flex flex-col items-center gap-1 w-full rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#619CD1] ${
                skipped ? "cursor-not-allowed" : "cursor-pointer group"
              }`}
            >
              <span
                className={`w-5 h-5 rounded-full flex items-center justify-center text-[10px] font-semibold tabular-nums shrink-0 transition-all duration-200 motion-reduce:transition-none ${
                  skipped
                    ? "border border-dashed border-white/25 text-white/30"
                    : isActive || isCompleted
                    ? "text-white"
                    : "border border-white/20 text-white/45 group-hover:border-white/40"
                }`}
                style={
                  !skipped && (isActive || isCompleted)
                    ? {
                        backgroundColor: ACCENT,
                        boxShadow: isActive ? `0 0 0 3px ${ACCENT}40` : undefined,
                      }
                    : undefined
                }
              >
                {step.stepNumber}
              </span>
              <span
                className={`text-[10px] leading-none w-full truncate text-center transition-colors duration-200 motion-reduce:transition-none ${
                  skipped
                    ? "text-white/30 line-through"
                    : isActive
                    ? "font-semibold text-white"
                    : isCompleted
                    ? "text-white/65"
                    : "text-white/45"
                }`}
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
  title,
  description,
  nav,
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
      className={`flex items-start ${compact ? "min-w-max gap-0 px-2" : "flex-1 min-w-0 max-w-[960px]"}`}
      aria-label={title}
    >
      {steps.flatMap((step, index) => {
        const skipped = isStageSkipped(step.id);
        const isActive = step.id === currentStage;
        // currentIndex is -1 while a tool-only stage is on screen; nothing reads as passed.
        const isCompleted = currentIndex >= 0 && index < currentIndex;
        const prevSkipped = index > 0 && isStageSkipped(steps[index - 1].id);
        const connectorDashed = skipped || prevSkipped;
        const connectorFilled = currentIndex >= 0 && index <= currentIndex;

        // Only the first step, only outside compact mode, hugs the rail's left
        // edge (matching the title below it) instead of centring in its column.
        const flushLeft = index === 0 && !compact;

        const stepButton = (
          <button
            type="button"
            onClick={() => !skipped && onSelect(step.id)}
            disabled={skipped}
            title={skipped ? skippedHint : step.label}
            aria-current={isActive ? "step" : undefined}
            className={`relative z-10 flex flex-col gap-1.5 w-full max-w-full rounded-lg
                        focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2
                        focus-visible:ring-[#619CD1] focus-visible:ring-offset-white
                        dark:focus-visible:ring-offset-gray-900
                        ${flushLeft ? "items-start pl-0 pr-2" : "items-center px-2"}
                        ${skipped ? "cursor-not-allowed" : "cursor-pointer group"}`}
          >
            <span
              className={`w-7 h-7 rounded-full flex items-center justify-center
                          text-[11px] font-semibold tabular-nums shrink-0
                          transition-all duration-200 motion-reduce:transition-none
                          ${
                            skipped
                              ? "bg-white dark:bg-gray-900 border border-dashed border-gray-300 dark:border-gray-600 text-gray-400 dark:text-gray-600"
                              : isActive
                              ? "text-white scale-110"
                              : isCompleted
                              ? "text-white group-hover:scale-105"
                              : "bg-white dark:bg-gray-900 border-2 border-gray-200 dark:border-gray-700 text-gray-400 dark:text-gray-500 group-hover:border-gray-300 dark:group-hover:border-gray-600"
                          }`}
              style={
                !skipped && (isActive || isCompleted)
                  ? {
                      backgroundColor: ACCENT,
                      boxShadow: isActive ? `0 0 0 4px ${ACCENT}33` : undefined,
                    }
                  : undefined
              }
            >
              {step.stepNumber}
            </span>
            <span
              // Bound by the step, never by a fixed max — a label wider than its own
              // step would otherwise bleed into the neighbouring one.
              className={`text-[11px] leading-tight w-full truncate
                          ${flushLeft ? "text-left" : "text-center"}
                          transition-colors duration-200 motion-reduce:transition-none
                          ${
                            skipped
                              ? "text-gray-400 dark:text-gray-600 line-through"
                              : isActive
                              ? "font-semibold text-gray-900 dark:text-gray-100"
                              : isCompleted
                              ? "text-gray-600 dark:text-gray-400"
                              : "text-gray-400 dark:text-gray-500"
                          }`}
            >
              {step.label}
            </span>
          </button>
        );

        // Compact mode keeps its original fixed-width-column layout: the connector
        // is an absolutely-positioned span inside the SAME li, spanning from this
        // step's centre back to the previous step's centre (equal-width columns
        // make that centre-to-centre math line up).
        if (compact) {
          return (
            <li key={step.id} className="relative flex flex-col items-center w-[104px] shrink-0">
              {index > 0 && (
                connectorDashed ? (
                  <span
                    aria-hidden
                    className="absolute top-[14px] right-1/2 w-full -translate-y-1/2 border-t-2 border-dashed border-gray-300 dark:border-gray-700"
                  />
                ) : (
                  <span
                    aria-hidden
                    className={`absolute top-[14px] right-1/2 w-full h-[3px] -translate-y-1/2 rounded-full transition-colors duration-300 motion-reduce:transition-none ${
                      connectorFilled ? "" : "bg-gray-200 dark:bg-gray-700"
                    }`}
                    style={connectorFilled ? { backgroundColor: ACCENT } : undefined}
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
                <span className="w-full border-t-2 border-dashed border-gray-300 dark:border-gray-700" />
              ) : (
                <span
                  className={`w-full h-[3px] rounded-full transition-colors duration-300 motion-reduce:transition-none ${
                    connectorFilled ? "" : "bg-gray-200 dark:bg-gray-700"
                  }`}
                  style={connectorFilled ? { backgroundColor: ACCENT } : undefined}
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
      <div className="w-full bg-white dark:bg-gray-900 border-b border-gray-200 dark:border-gray-800">
        <div className="px-4 pt-3">
          <h1 className="text-base font-bold text-gray-900 dark:text-gray-100 truncate">{title}</h1>
          {description && (
            <p className="text-xs text-gray-500 dark:text-gray-400 truncate">{description}</p>
          )}
        </div>
        <div className="overflow-x-auto px-2 py-3">{rail}</div>
      </div>
    );
  }

  return (
    // Step rail on its own row up top, title/description + prev-next below it.
    <div
      className="flex flex-col gap-2 shrink-0
                 px-5 py-3 bg-white dark:bg-gray-900 rounded-xl
                 border border-gray-200 dark:border-gray-800 shadow-sm"
    >
      {headerSlot &&
        createPortal(
          <div className="hidden xl:block">
            <HeaderRail
              steps={steps}
              currentStage={currentStage}
              onSelect={onSelect}
              isStageSkipped={isStageSkipped}
              skippedHint={skippedHint}
              title={title}
            />
          </div>,
          headerSlot
        )}

      <div className={`flex items-center justify-between gap-4 ${headerSlot ? "xl:hidden" : ""}`}>
        {rail}
        {nav && <div className="shrink-0 flex justify-end">{nav}</div>}
      </div>

      <div className="flex items-center gap-6">
        <div className="flex-1 min-w-0">
          <h1 className="text-lg font-bold text-gray-900 dark:text-gray-100 truncate leading-tight">
            {title}
          </h1>
          {description && (
            <p className="text-xs text-gray-500 dark:text-gray-400 truncate mt-0.5">{description}</p>
          )}
        </div>
        {headerSlot && nav && <div className="hidden xl:flex shrink-0 justify-end">{nav}</div>}
      </div>
    </div>
  );
}
