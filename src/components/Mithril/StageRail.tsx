"use client";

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

  const rail = (
    <ol
      className={`flex items-start ${compact ? "min-w-max gap-0 px-2" : "w-full max-w-[960px]"}`}
      aria-label={title}
    >
      {steps.map((step, index) => {
        const skipped = isStageSkipped(step.id);
        const isActive = step.id === currentStage;
        // currentIndex is -1 while a tool-only stage is on screen; nothing reads as passed.
        const isCompleted = currentIndex >= 0 && index < currentIndex;
        const prevSkipped = index > 0 && isStageSkipped(steps[index - 1].id);
        const connectorDashed = skipped || prevSkipped;
        const connectorFilled = currentIndex >= 0 && index <= currentIndex;

        return (
          <li
            key={step.id}
            // min-w drives the rail's width: the centre grid column is auto-sized, so the
            // track length comes from the steps themselves, not from a max-width alone.
            className={`relative flex flex-col items-center ${compact ? "w-[104px] shrink-0" : "flex-1 min-w-0"}`}
          >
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

            <button
              type="button"
              onClick={() => !skipped && onSelect(step.id)}
              disabled={skipped}
              title={skipped ? skippedHint : step.label}
              aria-current={isActive ? "step" : undefined}
              className={`relative z-10 flex flex-col items-center gap-1.5 w-full max-w-full px-2 rounded-lg
                          focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2
                          focus-visible:ring-[#619CD1] focus-visible:ring-offset-white
                          dark:focus-visible:ring-offset-gray-900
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
                className={`text-[11px] leading-tight text-center w-full truncate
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
          </li>
        );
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
    // Equal fixed side zones rather than an auto-sized centre column: the rail then has a
    // definite width to divide between its steps, and stays optically centred regardless
    // of how long the stage title is.
    <div
      className="flex items-center gap-6 h-[84px] shrink-0
                 px-5 bg-white dark:bg-gray-900 rounded-xl
                 border border-gray-200 dark:border-gray-800 shadow-sm"
    >
      <div className="w-[240px] xl:w-[280px] shrink-0 min-w-0">
        <h1 className="text-lg font-bold text-gray-900 dark:text-gray-100 truncate leading-tight">
          {title}
        </h1>
        {description && (
          <p className="text-xs text-gray-500 dark:text-gray-400 truncate mt-0.5">{description}</p>
        )}
      </div>

      <div className="flex-1 min-w-0 flex justify-center">{rail}</div>

      <div className="w-[240px] xl:w-[280px] shrink-0 flex justify-end">{nav}</div>
    </div>
  );
}
