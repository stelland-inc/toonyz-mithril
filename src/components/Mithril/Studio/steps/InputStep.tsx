"use client";

import { useState } from "react";
import { Loader2, Sparkles, AlertTriangle, RefreshCw } from "lucide-react";
import type { GuidedStepProps } from "./types";
import { useGuidedIngest } from "../hooks/useGuidedIngest";
import { useMithril } from "../../MithrilContext";

/**
 * Guided step 1. Pasting original text + one click chains:
 *   id-converter glossary → batch ID conversion (headless) → story split,
 * then renders the segmented story inline for review.
 *
 * Does NOT call onNext() — the shell's Next button is the approve gate.
 */
export default function InputStep(props: GuidedStepProps) {
  void props; // shell drives Next; inline review only
  const [text, setText] = useState("");
  // Set when the user explicitly chooses to discard a resumed result and
  // start a fresh ingest, so we show the paste box instead of the saved result.
  const [startOver, setStartOver] = useState(false);
  const { phase, error, progress, run, reset } = useGuidedIngest();
  const { storySplitter, isLoading: projectLoading } = useMithril();

  const isWorking =
    phase === "uploading" || phase === "converting" || phase === "splitting";

  // A previously-generated segmented story already lives in Firestore (the
  // context rehydrates it into storySplitter.result on load). Resume into it
  // instead of forcing the user to re-run the slow/paid pipeline.
  const hasSavedResult = (storySplitter.result?.parts?.length ?? 0) > 0;
  // While the project's Firestore data is still loading, hold off on deciding
  // input-vs-resume so we don't flash the paste box before a saved result lands.
  const showLoading = phase === "idle" && projectLoading && !startOver;
  const showResume = phase === "idle" && !projectLoading && hasSavedResult && !startOver;
  const showResult = phase === "done" || showResume;
  const showInput =
    phase === "error" ||
    (phase === "idle" && !projectLoading && (!hasSavedResult || startOver));

  const handleGenerate = () => {
    if (!text.trim() || isWorking) return;
    void run(text, { fileName: "Pasted text" });
  };

  const handleRetry = () => {
    reset();
    if (text.trim()) void run(text, { fileName: "Pasted text" });
  };

  const handleStartOver = () => {
    reset();
    setText("");
    setStartOver(true);
  };

  const statusLabel =
    phase === "uploading"
      ? "Uploading text..."
      : phase === "converting"
        ? "Assigning character IDs..."
        : phase === "splitting"
          ? "Segmenting story..."
          : "";

  return (
    <div className="flex flex-col gap-4 p-6">
      {/* ── Loading saved project data ── */}
      {showLoading && (
        <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 py-16 text-center">
          <Loader2 className="animate-spin text-[#619CD1]" size={28} />
          <p className="text-sm text-gray-500 dark:text-gray-400">Loading…</p>
        </div>
      )}

      {/* ── Input ── */}
      {showInput && (
        <div className="flex flex-col gap-3">
          <label
            htmlFor="guided-input-text"
            className="text-sm font-medium text-gray-700 dark:text-gray-300"
          >
            Paste your original story text
          </label>
          <textarea
            id="guided-input-text"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Paste the full chapter or novel text here..."
            className="min-h-[280px] w-full resize-y rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-950 p-4 font-mono text-sm text-gray-800 dark:text-gray-200 placeholder-gray-400 dark:placeholder-gray-600 focus:border-[#619CD1] focus:outline-none focus:ring-1 focus:ring-[#619CD1]"
          />
          <div className="flex justify-end">
            <button
              type="button"
              onClick={handleGenerate}
              disabled={!text.trim()}
              className={`flex items-center gap-2 rounded-md px-6 py-2 font-medium transition-all duration-200 ${
                !text.trim()
                  ? "cursor-not-allowed bg-gray-200 text-gray-400 dark:bg-gray-700 dark:text-gray-500"
                  : "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
              }`}
            >
              <Sparkles size={18} /> Generate
            </button>
          </div>
        </div>
      )}

      {/* ── Working states ── */}
      {isWorking && (
        <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 py-16 text-center">
          <Loader2 className="animate-spin text-[#619CD1]" size={32} />
          <p className="text-sm font-medium text-gray-700 dark:text-gray-300">
            {statusLabel}
          </p>
          {phase === "converting" && progress && progress.totalChunks > 0 && (
            <p className="font-mono text-xs text-gray-500 dark:text-gray-400">
              {progress.completedChunks} / {progress.totalChunks} chunks
            </p>
          )}
        </div>
      )}

      {/* ── Error banner ── */}
      {phase === "error" && error && (
        <div className="flex items-center justify-between gap-3 rounded-lg border border-red-900/50 bg-red-900/10 p-4 text-red-400">
          <div className="flex items-center gap-2">
            <AlertTriangle size={18} />
            <span className="text-sm">{error}</span>
          </div>
          <button
            type="button"
            onClick={handleRetry}
            disabled={!text.trim()}
            className="flex items-center gap-2 rounded bg-red-900/30 px-3 py-1 text-xs hover:bg-red-900/50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      )}

      {/* ── Segmented result (review / resume) ── */}
      {showResult && (
        <SegmentedResult resumed={showResume} onStartOver={handleStartOver} />
      )}
    </div>
  );
}

/** Inline review of the segmented story — same data the expert StorySplitter shows. */
function SegmentedResult({
  resumed,
  onStartOver,
}: {
  resumed: boolean;
  onStartOver: () => void;
}) {
  const { storySplitter } = useMithril();
  const parts = storySplitter.result?.parts ?? [];

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
            Segmented story
          </h3>
          {resumed && (
            <span className="rounded-full bg-[#619CD1]/10 px-2 py-0.5 text-[11px] font-medium text-[#619CD1]">
              Saved
            </span>
          )}
        </div>
        <div className="flex items-center gap-3">
          <span className="text-xs text-gray-500 dark:text-gray-400">
            {parts.length} part{parts.length === 1 ? "" : "s"}
          </span>
          <button
            type="button"
            onClick={onStartOver}
            className="flex items-center gap-1.5 rounded-md border border-gray-300 dark:border-gray-700 px-3 py-1 text-xs text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800"
          >
            <RefreshCw size={13} /> Start over
          </button>
        </div>
      </div>
      <div className="flex flex-col gap-3">
        {parts.map((part, i) => (
          <div
            key={i}
            className="rounded-lg border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 p-4"
          >
            <div className="mb-2 text-xs font-bold uppercase tracking-widest text-[#619CD1]">
              Part {i + 1}
            </div>
            <p className="whitespace-pre-wrap font-serif text-sm leading-relaxed text-gray-700 dark:text-gray-300">
              {part.text}
            </p>
            {part.cliffhangers.length > 0 && (
              <div className="mt-3 border-t border-gray-200 dark:border-gray-800 pt-3">
                <div className="mb-1 text-xs font-bold uppercase text-gray-500 dark:text-gray-400">
                  Cliffhangers
                </div>
                <ul className="list-disc pl-5 text-xs text-gray-500 dark:text-gray-400">
                  {part.cliffhangers.map((c, ci) => (
                    <li key={ci}>{c.sentence}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
