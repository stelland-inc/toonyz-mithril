"use client";

import { useMemo, useState } from "react";
import NextImage from "next/image";
import {
  Loader2,
  Sparkles,
  AlertTriangle,
  RefreshCw,
  Palette,
  Check,
  Image as ImageIcon,
} from "lucide-react";
import type { GuidedStepProps } from "./types";
import { useGuidedDesign, type GuidedDesignItem } from "../hooks/useGuidedDesign";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { GUIDED_STYLES, GUIDED_STYLE_ORDER } from "../styleConfig";

/**
 * Guided step 4 — "Style & Design" (PR6, §4.4). Drives useGuidedDesign:
 * pick a style preset, persist it (so Stage 7 inherits it), then generate
 * character sheets (the only kind enumerable from guided state — see the hook's
 * scope note) with the resolved style merged into each prompt.
 *
 * Does NOT call onNext() — the shell's Next button is the approve gate, same as
 * the other guided steps.
 *
 * Resume: if a style was already chosen AND character sheets already have images
 * in Firestore, the step initializes straight into the review grid without
 * re-running the (paid) generation.
 */
export default function StyleDesignStep(props: GuidedStepProps) {
  void props; // shell drives Next; this step only selects + designs.

  const { phase, error, items, styleId, hydrating, selectStyleAndRun, regenerateItem } =
    useGuidedDesign();
  const { storyAdaptation, isLoading: projectLoading } = useMithril();
  const { currentProject } = useProject();

  // Forces the picker open even when a style is already saved ("change style").
  const [pickerOpen, setPickerOpen] = useState(false);

  const savedStyleId = currentProject?.guidedSettings?.styleId ?? null;
  const summary = storyAdaptation.result?.characterSummary ?? [];
  const hasCharacters =
    summary.map((n) => n.trim()).filter(Boolean).length > 0;

  // Resume: a saved style exists and we haven't started an in-session run.
  const showResumeHint = useMemo(
    () => phase === "idle" && !!savedStyleId && !pickerOpen,
    [phase, savedStyleId, pickerOpen],
  );

  const handleSelect = (id: string) => {
    setPickerOpen(false);
    void selectStyleAndRun(id);
  };

  const handleRetry = () => {
    const id = styleId ?? savedStyleId;
    if (id) void selectStyleAndRun(id);
  };

  const completedCount = items.filter((it) => it.status === "completed").length;
  const totalCount = items.length;

  // ── Loading project data / resuming saved sheets ──
  if (projectLoading || hydrating) {
    return (
      <div className="flex flex-col gap-4 p-6">
        <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 py-16 text-center">
          <Loader2 className="animate-spin text-[#619CD1]" size={28} />
          <p className="text-sm text-gray-500 dark:text-gray-400">Loading…</p>
        </div>
      </div>
    );
  }

  // ── Style picker ──
  // Show it whenever explicitly opened ("Change style", which can fire from the
  // done-phase review grid), or on first entry when no style is saved yet.
  const showPicker = pickerOpen || (phase === "idle" && !savedStyleId);

  return (
    <div className="flex flex-col gap-6 p-6">
      {/* No characters to design yet */}
      {phase === "idle" && !hasCharacters && (
        <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
          <AlertTriangle size={16} className="shrink-0" />
          <span>Complete the Adaptation step first — there are no characters to design.</span>
        </div>
      )}

      {/* ── Resume hint ── */}
      {showResumeHint && hasCharacters && (
        <div className="flex flex-col gap-3 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 p-5">
          <div className="flex items-center gap-2">
            <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-[#619CD1] text-white">
              <Palette size={18} />
            </span>
            <div className="flex flex-col">
              <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
                Style selected:{" "}
                {GUIDED_STYLES[savedStyleId as keyof typeof GUIDED_STYLES]?.label ??
                  savedStyleId}
              </h3>
              <p className="text-xs text-gray-500 dark:text-gray-400">
                Generate character sheets in this style, or pick a different one.
              </p>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => savedStyleId && void selectStyleAndRun(savedStyleId)}
              className="flex items-center gap-2 rounded-md bg-[#619CD1] px-4 py-2 text-sm font-medium text-white hover:bg-[#4A84BA]"
            >
              <Sparkles size={16} /> Generate character sheets
            </button>
            <button
              type="button"
              onClick={() => setPickerOpen(true)}
              className="flex items-center gap-2 rounded-md border border-gray-300 dark:border-gray-700 px-4 py-2 text-sm text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800"
            >
              <Palette size={16} /> Change style
            </button>
          </div>
        </div>
      )}

      {/* ── Style picker ── */}
      {showPicker && hasCharacters && (
        <section className="flex flex-col gap-3">
          <div className="flex items-center justify-between gap-3">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
              Choose a visual style
            </h3>
            {pickerOpen && savedStyleId && (
              <button
                type="button"
                onClick={() => setPickerOpen(false)}
                className="rounded-md border border-gray-300 dark:border-gray-700 px-3 py-1 text-xs text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800"
              >
                Cancel
              </button>
            )}
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {GUIDED_STYLE_ORDER.map((id) => {
              const c = GUIDED_STYLES[id];
              const selected = id === (styleId ?? savedStyleId);
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => handleSelect(id)}
                  className={`flex flex-col items-start gap-2 rounded-xl border p-4 text-left transition-all duration-200 ${
                    selected
                      ? "border-[#619CD1] bg-[#619CD1]/5 ring-1 ring-[#619CD1]"
                      : "border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 hover:border-gray-300 dark:hover:border-gray-700"
                  }`}
                >
                  {c.thumbnail ? (
                    <span className="relative h-14 w-full overflow-hidden rounded-lg">
                      <NextImage src={c.thumbnail} alt="" fill className="object-cover" unoptimized />
                    </span>
                  ) : (
                    <span
                      className={`flex h-9 w-9 items-center justify-center rounded-lg ${
                        selected
                          ? "bg-[#619CD1] text-white"
                          : "bg-gray-100 dark:bg-gray-800 text-gray-500 dark:text-gray-400"
                      }`}
                    >
                      <Palette size={18} />
                    </span>
                  )}
                  <span className="text-sm font-medium text-gray-900 dark:text-gray-100">
                    {c.label}
                  </span>
                  <span className="text-xs text-gray-500 dark:text-gray-400">
                    {c.description}
                  </span>
                </button>
              );
            })}
          </div>
        </section>
      )}

      {/* ── Error banner ── */}
      {phase === "error" && error && (
        <div className="flex items-center justify-between gap-3 rounded-lg border border-red-900/50 bg-red-900/10 p-4 text-red-400">
          <div className="flex items-center gap-2">
            <AlertTriangle size={18} />
            <span className="text-sm">{error}</span>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleRetry}
              disabled={!(styleId ?? savedStyleId)}
              className="flex items-center gap-2 rounded bg-red-900/30 px-3 py-1 text-xs hover:bg-red-900/50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <RefreshCw size={14} /> Retry
            </button>
            <button
              type="button"
              onClick={props.onPrev}
              className="rounded border border-gray-300 dark:border-gray-700 px-3 py-1 text-xs text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800"
            >
              Back
            </button>
          </div>
        </div>
      )}

      {/* ── Progress / review grid (hidden while the picker is open) ── */}
      {!showPicker &&
        (phase === "persisting" || phase === "running" || phase === "done") && (
        <section className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
              Character sheets
            </h3>
            <div className="flex items-center gap-3">
              {totalCount > 0 && (
                <span className="text-xs text-gray-500 dark:text-gray-400">
                  {completedCount}/{totalCount} ready
                </span>
              )}
              {phase === "done" && (
                <button
                  type="button"
                  onClick={() => setPickerOpen(true)}
                  className="flex items-center gap-1.5 rounded-md border border-gray-300 dark:border-gray-700 px-3 py-1 text-xs text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800"
                >
                  <Palette size={13} /> Change style
                </button>
              )}
            </div>
          </div>

          {phase === "persisting" && (
            <div className="flex items-center gap-2 text-sm text-gray-500 dark:text-gray-400">
              <Loader2 className="animate-spin text-[#619CD1]" size={16} />
              Preparing…
            </div>
          )}

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
            {items.map((item) => (
              <DesignTile
                key={item.id}
                item={item}
                onRegenerate={() => regenerateItem(item)}
                canRegenerate={phase === "done"}
              />
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

function DesignTile({
  item,
  onRegenerate,
  canRegenerate,
}: {
  item: GuidedDesignItem;
  onRegenerate: () => void;
  canRegenerate: boolean;
}) {
  const busy = item.status === "pending" || item.status === "generating";
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 p-2">
      <div className="relative flex aspect-video items-center justify-center overflow-hidden rounded-lg bg-gray-100 dark:bg-gray-900">
        {item.imageUrl ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={item.imageUrl}
            alt={item.name}
            className="h-full w-full object-cover"
          />
        ) : busy ? (
          <Loader2 className="animate-spin text-[#619CD1]" size={24} />
        ) : item.status === "failed" ? (
          <AlertTriangle className="text-red-400" size={24} />
        ) : (
          <ImageIcon className="text-gray-400" size={24} />
        )}
        {item.status === "completed" && (
          <span className="absolute right-1.5 top-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-[#619CD1] text-white">
            <Check size={12} />
          </span>
        )}
      </div>
      <div className="flex items-center justify-between gap-1 px-1">
        <span className="truncate text-xs font-medium text-gray-800 dark:text-gray-200">
          {item.name}
        </span>
        {canRegenerate && (
          <button
            type="button"
            onClick={onRegenerate}
            title="Re-generate"
            className="flex shrink-0 items-center gap-1 rounded border border-gray-300 dark:border-gray-700 px-1.5 py-0.5 text-[11px] text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800"
          >
            <RefreshCw size={11} />
          </button>
        )}
      </div>
      {item.status === "failed" && item.error && (
        <p className="px-1 text-[11px] text-red-400">{item.error}</p>
      )}
    </div>
  );
}
