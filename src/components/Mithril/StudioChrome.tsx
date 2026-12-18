"use client";

import { FixLink } from "./StageRail";
import { ChevronLeft, ChevronRight } from "lucide-react";

/**
 * Presentational pieces of the studio frame (Mithril.tsx): the Back / Next / Finish
 * buttons, the note that says why Next is disabled, and the panel card. No state.
 */

interface PrevNextButtonsProps {
  currentStage: number;
  /** First visible step: simple mode starts at Story Adaptation (35), not stage 1. */
  firstStageId?: number;
  lastStageId: number;
  onPrev: () => void;
  onNext: () => void;
  onFinish: () => void;
  prevLabel: string;
  nextLabel: string;
  finishLabel: string;
  stacked?: boolean;
  /** Set when the current stage isn't ready to advance; doubles as the tooltip. */
  nextBlockedReason?: string | null;
  /** The smaller pair shown in the app header once the step's own row has scrolled away. */
  compact?: boolean;
}

export function PrevNextButtons({ currentStage, firstStageId = 1, lastStageId, onPrev, onNext, onFinish, prevLabel, nextLabel, finishLabel, stacked = false, nextBlockedReason = null, compact = false }: PrevNextButtonsProps) {
  const isLastStage = currentStage === lastStageId;
  const isFirstStage = currentStage === firstStageId;
  const isNextBlocked = !!nextBlockedReason;
  const size = compact ? "h-9 text-[13px]" : "h-10 text-sm";
  return (
    <div className={stacked ? "flex flex-col gap-2 w-full" : "flex items-center gap-2"}>
      <button
        onClick={onPrev}
        disabled={isFirstStage}
        className={`flex ${size} items-center gap-1 ${compact ? "px-3" : "px-4"} rounded-full whitespace-nowrap font-ui font-medium border outline-none transition-colors duration-150 focus-visible:ring-2 focus-visible:ring-brand-strong/70 ${stacked ? "w-full justify-center" : ""} ${
          isFirstStage
            ? "text-ink-subtle/60 border-transparent cursor-not-allowed"
            : "text-ink border-line-strong bg-white/[0.03] hover:border-brand-strong/50 hover:bg-brand-soft"
        }`}
      >
        <ChevronLeft className="w-4 h-4" />
        {prevLabel}
      </button>
      <button
        onClick={isLastStage ? onFinish : onNext}
        disabled={isNextBlocked}
        title={nextBlockedReason ?? undefined}
        className={`group flex ${size} items-center gap-1 ${compact ? "px-4" : "px-5"} rounded-full whitespace-nowrap font-ui font-semibold outline-none transition-[filter,box-shadow] duration-150 focus-visible:ring-2 focus-visible:ring-brand-strong/70 focus-visible:ring-offset-2 focus-visible:ring-offset-surface ${stacked ? "w-full justify-center" : ""} ${
          isNextBlocked
            ? "bg-white/[0.06] text-ink-subtle cursor-not-allowed"
            : "bg-brand-gradient text-white shadow-glow hover:brightness-110"
        }`}
      >
        {isLastStage ? finishLabel : nextLabel}
        <ChevronRight className={`w-4 h-4 transition-transform duration-200 ${isNextBlocked ? "" : "group-hover:translate-x-0.5"}`} />
      </button>
    </div>
  );
}

/** Why Next is disabled, as text next to the buttons (it used to be a tooltip only). */
export function NextBlockedNote({ reason, className = "", onFix }: { reason?: string | null; className?: string; /** Opens the place where it is dealt with. */ onFix?: () => void }) {
  if (!reason) return null;
  return (
    <p role="status" className={`flex min-w-0 items-center gap-2 font-ui text-small text-ink-muted ${className}`}>
      <span aria-hidden className="size-1.5 shrink-0 rounded-full bg-status-draft" />
      {onFix ? <FixLink onClick={onFix} text={reason} className="hover:text-ink" /> : <span className="truncate" title={reason}>{reason}</span>}
    </p>
  );
}

// Reusable panel card wrapper. The header is omitted when `title` is unset — the centre
// panel no longer repeats the stage name now that StageRail carries it.
export function PanelCard({ title, headerAction, children, className = "", tone = "light" }: { title?: string; headerAction?: React.ReactNode; children: React.ReactNode; className?: string; tone?: "light" | "dark" }) {
  // Both tones sit on the design-system surfaces; `dark` is the slightly deeper side panel.
  const toneClasses = tone === "dark"
    ? "bg-surface/70 border-line backdrop-blur-xl"
    : "bg-surface border-line";
  const headerBorderClasses = "border-line";
  const titleClasses = "font-label text-[11px] uppercase tracking-[0.18em] text-ink-muted";
  return (
    <div className={`${toneClasses} rounded-2xl border shadow-card flex flex-col overflow-hidden ${className}`}>
      {(title || headerAction) && (
        <div className={`flex items-center justify-between px-4 h-12 border-b ${headerBorderClasses} shrink-0`}>
          <span className={titleClasses}>{title}</span>
          {headerAction}
        </div>
      )}
      {children}
    </div>
  );
}
