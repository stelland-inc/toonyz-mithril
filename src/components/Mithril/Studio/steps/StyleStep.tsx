"use client";

import type { GuidedStepProps } from "./types";
import { useGuidedStyleConvert } from "../hooks/useGuidedStyleConvert";
import { GUIDED_STYLES, GUIDED_STYLE_ORDER, type GuidedStyleId } from "../styleConfig";
import { ProcessingStatus } from "../../StyleConverter/types";

export default function StyleStep({ onNext, onPrev, isFirst, isLast }: GuidedStepProps) {
  // Suppress unused variable warnings for shell-level props
  void onNext;
  void onPrev;
  void isFirst;
  void isLast;

  const {
    phase,
    error,
    panels,
    styleId,
    doneCount,
    totalCount,
    selectStyle,
    convertAll,
    cancelAll,
    resubmitPanel,
  } = useGuidedStyleConvert();

  if (phase === "loading") {
    return (
      <div className="flex flex-col items-center justify-center gap-3 p-12">
        <svg
          className="animate-spin h-7 w-7 text-[#619CD1]"
          xmlns="http://www.w3.org/2000/svg"
          fill="none"
          viewBox="0 0 24 24"
        >
          <circle
            className="opacity-25"
            cx="12"
            cy="12"
            r="10"
            stroke="currentColor"
            strokeWidth="4"
          />
          <path
            className="opacity-75"
            fill="currentColor"
            d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"
          />
        </svg>
        <p className="text-sm text-gray-500 dark:text-gray-400">Loading panels…</p>
      </div>
    );
  }

  if (panels.length === 0 && phase !== "error") {
    return (
      <div className="flex flex-col items-center justify-center gap-3 p-12">
        <p className="text-sm text-gray-500 dark:text-gray-400">
          No panels found. Complete the Panel Review step first.
        </p>
      </div>
    );
  }

  const isConverting = phase === "converting";

  return (
    <div className="p-6 flex flex-col gap-6">
      {/* Header */}
      <div className="flex flex-col gap-1">
        <h2 className="text-lg font-semibold text-gray-900 dark:text-gray-100">
          Style Convert
        </h2>
        <p className="text-sm text-gray-500 dark:text-gray-400">
          Choose a visual style and convert your manga panels into the selected art style.
        </p>
      </div>

      {/* Error banner */}
      {phase === "error" && error && (
        <div className="flex items-center gap-2 rounded-lg border border-red-900/50 bg-red-900/10 p-4 text-red-400">
          <svg className="h-5 w-5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z" />
          </svg>
          <span className="text-sm">{error}</span>
        </div>
      )}

      {/* Style preset picker */}
      <section className="flex flex-col gap-3">
        <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
          Choose a visual style
        </h3>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {GUIDED_STYLE_ORDER.map((id) => {
            const style = GUIDED_STYLES[id];
            const selected = id === styleId;
            return (
              <button
                key={id}
                type="button"
                onClick={() => selectStyle(id as GuidedStyleId)}
                disabled={isConverting}
                className={`flex flex-col items-start gap-2 rounded-xl border p-4 text-left transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed ${
                  selected
                    ? "border-[#619CD1] bg-[#619CD1]/5 ring-1 ring-[#619CD1]"
                    : "border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 hover:border-gray-300 dark:hover:border-gray-700"
                }`}
              >
                <span
                  className={`flex h-8 w-8 items-center justify-center rounded-lg text-sm font-bold ${
                    selected
                      ? "bg-[#619CD1] text-white"
                      : "bg-gray-100 dark:bg-gray-800 text-gray-500 dark:text-gray-400"
                  }`}
                >
                  {style.label.slice(0, 2)}
                </span>
                <span className="text-sm font-medium text-gray-900 dark:text-gray-100">
                  {style.label}
                </span>
                <span className="text-xs text-gray-500 dark:text-gray-400 line-clamp-2">
                  {style.description}
                </span>
              </button>
            );
          })}
        </div>
      </section>

      {/* Convert All / Cancel button */}
      {panels.length > 0 && (
        <div className="flex items-center gap-3">
          {isConverting ? (
            <button
              type="button"
              onClick={() => void cancelAll()}
              className="flex items-center gap-2 rounded-md border border-gray-300 dark:border-gray-700 px-4 py-2 text-sm font-medium text-gray-700 dark:text-gray-200 hover:bg-gray-100 dark:hover:bg-gray-800"
            >
              <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
              </svg>
              Cancel
            </button>
          ) : (
            <button
              type="button"
              onClick={() => void convertAll()}
              disabled={!styleId}
              className="flex items-center gap-2 rounded-md bg-[#619CD1] px-4 py-2 text-sm font-medium text-white hover:bg-[#4A84BA] disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 3l14 9-14 9V3z" />
              </svg>
              Convert All
            </button>
          )}
          {totalCount > 0 && (
            <span className="text-xs text-gray-500 dark:text-gray-400">
              {doneCount}/{totalCount} done
            </span>
          )}
        </div>
      )}

      {/* Before/After panel grid */}
      {panels.length > 0 && (
        <section className="flex flex-col gap-3">
          <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
            Panels
          </h3>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {panels.map((panel) => {
              const isPending = panel.status === ProcessingStatus.Pending;
              const isError = panel.status === ProcessingStatus.Error;
              const isDone = panel.status === ProcessingStatus.Success;

              return (
                <div
                  key={panel.id}
                  className="flex flex-col gap-2 rounded-xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 p-3"
                >
                  {/* Status badge */}
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs text-gray-500 dark:text-gray-400">
                      Panel {panel.panelIndex + 1}
                    </span>
                    {isPending && (
                      <span className="flex items-center gap-1 text-xs text-[#619CD1]">
                        <svg className="animate-spin h-3 w-3" fill="none" viewBox="0 0 24 24">
                          <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                          <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                        </svg>
                        Converting
                        {panel.progress != null && panel.progress > 0 && ` ${panel.progress}%`}
                      </span>
                    )}
                    {isDone && (
                      <span className="flex items-center gap-1 text-xs text-green-500">
                        <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
                        </svg>
                        Done
                      </span>
                    )}
                    {isError && (
                      <button
                        type="button"
                        onClick={() => void resubmitPanel(panel.id)}
                        className="text-xs text-red-400 hover:text-red-300 underline"
                      >
                        Retry
                      </button>
                    )}
                  </div>

                  {/* Before / After */}
                  <div className="grid grid-cols-2 gap-2">
                    {/* Original */}
                    <div className="flex flex-col gap-1">
                      <span className="text-[10px] text-gray-400 uppercase tracking-wide">Before</span>
                      <div className="relative aspect-[9/16] overflow-hidden rounded-lg bg-gray-100 dark:bg-gray-900">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={panel.previewUrl}
                          alt={`Panel ${panel.panelIndex + 1} original`}
                          className="h-full w-full object-cover"
                        />
                      </div>
                    </div>

                    {/* Result */}
                    <div className="flex flex-col gap-1">
                      <span className="text-[10px] text-gray-400 uppercase tracking-wide">After</span>
                      <div className="relative aspect-[9/16] overflow-hidden rounded-lg bg-gray-100 dark:bg-gray-900 flex items-center justify-center">
                        {panel.resultUrl ? (
                          // eslint-disable-next-line @next/next/no-img-element
                          <img
                            src={panel.resultUrl}
                            alt={`Panel ${panel.panelIndex + 1} result`}
                            className="h-full w-full object-cover"
                          />
                        ) : isPending ? (
                          <svg
                            className="animate-spin h-5 w-5 text-[#619CD1]"
                            xmlns="http://www.w3.org/2000/svg"
                            fill="none"
                            viewBox="0 0 24 24"
                          >
                            <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                            <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                          </svg>
                        ) : isError ? (
                          <svg className="h-5 w-5 text-red-400" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z" />
                          </svg>
                        ) : (
                          <svg className="h-5 w-5 text-gray-400" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 16l4.586-4.586a2 2 0 012.828 0L16 16m-2-2l1.586-1.586a2 2 0 012.828 0L20 14m-6-6h.01M6 20h12a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 00-2 2v12a2 2 0 002 2z" />
                          </svg>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Error message */}
                  {isError && panel.error && (
                    <p className="text-[11px] text-red-400 px-1">{panel.error}</p>
                  )}
                </div>
              );
            })}
          </div>
        </section>
      )}
    </div>
  );
}
