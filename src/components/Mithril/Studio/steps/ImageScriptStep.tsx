"use client";

import { useState } from "react";
import { Loader2, Sparkles, AlertTriangle, RefreshCw, XCircle } from "lucide-react";
import type { GuidedStepProps } from "./types";
import { useGuidedImageScript } from "../hooks/useGuidedImageScript";
import { StoryboardTable } from "../../ImageToVideo/ImageToScriptWriter/StoryboardTable";

export default function ImageScriptStep(props: GuidedStepProps) {
  void props; // shell drives Next; read-only review only

  const { phase, error, scenes, voicePrompts, hasEndPrompts, panelCount, run, cancel, reset } =
    useGuidedImageScript();

  const [startOver, setStartOver] = useState(false);

  const hasPanels = panelCount > 0;
  const showResult = phase === "done" && !startOver;
  const showIntro = !showResult && phase !== "running" && phase !== "error";
  const totalClips = scenes.reduce((n, s) => n + s.clips.length, 0);

  const handleGenerate = () => {
    if (!hasPanels || phase === "running") return;
    setStartOver(false);
    void run();
  };

  const handleRetry = () => {
    reset();
    void run();
  };

  const handleStartOver = () => {
    reset();
    setStartOver(true);
  };

  const handleCancel = () => {
    void cancel();
  };

  return (
    <div className="flex flex-col gap-4 p-6">
      {/* ── Intro / generate ── */}
      {showIntro && (
        <div className="flex flex-col gap-4">
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 p-5">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
              Generate Script &amp; Storyboard
            </h3>
            <p className="mt-1.5 text-sm text-gray-500 dark:text-gray-400">
              We&apos;ll analyze your manga panels and generate a scene-by-scene storyboard
              with image, video, and dialogue prompts.
            </p>
          </div>

          {!hasPanels && (
            <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
              <AlertTriangle size={16} className="shrink-0" />
              <span>
                Complete the Panel Review step first &mdash; no panels are available.
              </span>
            </div>
          )}

          <div className="flex justify-end">
            <button
              type="button"
              onClick={handleGenerate}
              disabled={!hasPanels}
              className={`flex items-center gap-2 rounded-md px-6 py-2 font-medium transition-all duration-200 ${
                !hasPanels
                  ? "cursor-not-allowed bg-gray-200 text-gray-400 dark:bg-gray-700 dark:text-gray-500"
                  : "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
              }`}
            >
              <Sparkles size={18} /> Generate storyboard
            </button>
          </div>
        </div>
      )}

      {/* ── Running ── */}
      {phase === "running" && (
        <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 py-16 text-center">
          <Loader2 className="animate-spin text-[#619CD1]" size={32} />
          <p className="text-sm font-medium text-gray-700 dark:text-gray-300">
            Generating script &amp; storyboard&hellip;
          </p>
          <button
            type="button"
            onClick={handleCancel}
            className="mt-2 flex items-center gap-1.5 text-xs text-gray-500 dark:text-gray-400 hover:text-gray-700 dark:hover:text-gray-200"
          >
            <XCircle size={14} /> Cancel
          </button>
        </div>
      )}

      {/* ── Error ── */}
      {phase === "error" && error && (
        <div className="flex items-center justify-between gap-3 rounded-lg border border-red-900/50 bg-red-900/10 p-4 text-red-400">
          <div className="flex items-center gap-2">
            <AlertTriangle size={18} />
            <span className="text-sm">{error}</span>
          </div>
          <button
            type="button"
            onClick={handleRetry}
            disabled={!hasPanels}
            className="flex items-center gap-2 rounded bg-red-900/30 px-3 py-1 text-xs hover:bg-red-900/50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      )}

      {/* ── Result ── */}
      {showResult && scenes.length > 0 && (
        <div className="flex flex-col gap-3">
          <div className="flex items-center justify-between gap-3">
            <span className="text-sm font-semibold text-gray-800 dark:text-gray-200">
              Storyboard ready
              <span className="ml-2 inline-flex items-center rounded-full bg-[#619CD1]/10 px-2.5 py-0.5 text-xs font-medium text-[#619CD1]">
                {totalClips} clip{totalClips !== 1 ? "s" : ""}
              </span>
            </span>
            <button
              type="button"
              onClick={handleStartOver}
              className="flex items-center gap-1.5 rounded border border-gray-300 dark:border-gray-700 px-3 py-1 text-xs text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800"
            >
              <RefreshCw size={12} /> Re-generate
            </button>
          </div>

          <StoryboardTable
            data={scenes}
            voicePrompts={voicePrompts}
            hasEndPrompt={hasEndPrompts}
          />
        </div>
      )}
    </div>
  );
}
