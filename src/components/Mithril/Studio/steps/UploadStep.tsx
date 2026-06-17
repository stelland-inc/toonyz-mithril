"use client";

import { useCallback, useRef, useState } from "react";
import {
  UploadCloud,
  Loader2,
  AlertTriangle,
  RefreshCw,
} from "lucide-react";
import type { GuidedStepProps } from "./types";
import { useGuidedPanelSplit } from "../hooks/useGuidedPanelSplit";

/**
 * Guided upload step for webtoon images.
 *
 * Headlessly drives image upload + panel detection via the panel splitter
 * orchestrator.  Does NOT call onNext() — the shell's Next button is the
 * approve gate once detection is done.
 */
export default function UploadStep(props: GuidedStepProps) {
  void props; // shell drives Next
  const {
    phase,
    error,
    progress,
    pages,
    readingDirection,
    setReadingDirection,
    run,
    reset,
  } = useGuidedPanelSplit();

  const fileInputRef = useRef<HTMLInputElement>(null);
  const [isDragging, setIsDragging] = useState(false);

  const handleFiles = useCallback(
    (files: File[]) => {
      if (files.length === 0) return;
      void run(files);
    },
    [run]
  );

  const handleDragOver = useCallback((e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(true);
  }, []);

  const handleDragLeave = useCallback((e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(false);
  }, []);

  const handleDrop = useCallback(
    (e: React.DragEvent<HTMLDivElement>) => {
      e.preventDefault();
      setIsDragging(false);
      const files = Array.from(e.dataTransfer.files).filter(
        (f) =>
          f.type.startsWith("image/") ||
          f.name.endsWith(".zip") ||
          f.name.endsWith(".pdf")
      );
      handleFiles(files);
    },
    [handleFiles]
  );

  const isWorking = phase === "uploading" || phase === "splitting";
  const hasPages = pages.length > 0;

  const totalPanels = pages.reduce((acc, p) => acc + p.panels.length, 0);
  const completedPages = pages.filter((p) => p.status === "completed");

  const statusLabel =
    phase === "uploading" ? "Uploading images..." : "Detecting panels...";

  return (
    <div className="flex flex-col gap-6 p-6">
      {/* ── Hidden file input ── */}
      <input
        ref={fileInputRef}
        type="file"
        accept="image/*,.zip,.pdf"
        multiple
        className="hidden"
        onChange={(e) => handleFiles(Array.from(e.target.files ?? []))}
      />

      {/* ── Idle: drop zone ── */}
      {!hasPages && !isWorking && phase !== "error" && (
        <div className="flex flex-col gap-4">
          {/* Drop zone */}
          <div
            onDragOver={handleDragOver}
            onDragLeave={handleDragLeave}
            onDrop={handleDrop}
            onClick={() => fileInputRef.current?.click()}
            className={`flex cursor-pointer flex-col items-center justify-center gap-4 rounded-xl border-2 border-dashed px-8 py-16 transition-colors duration-200 ${
              isDragging
                ? "border-[#619CD1]/70 bg-[#619CD1]/5"
                : "border-white/[0.08] bg-[#14151a] hover:border-[#619CD1]/40 hover:bg-[#619CD1]/5"
            }`}
          >
            <UploadCloud
              size={40}
              className={isDragging ? "text-[#619CD1]" : "text-gray-500"}
            />
            <div className="text-center">
              <p className="text-sm font-medium text-white">
                Drop your webtoon images here, or click to browse
              </p>
              <p className="mt-1 text-xs text-gray-500">
                Accepts PNG, JPG, WEBP, ZIP, PDF
              </p>
            </div>
          </div>

          {/* Reading direction + browse button */}
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <label
                htmlFor="reading-direction"
                className="text-xs font-medium text-gray-400"
              >
                Reading direction
              </label>
              <select
                id="reading-direction"
                value={readingDirection}
                onChange={(e) =>
                  setReadingDirection(e.target.value as "rtl" | "ltr")
                }
                className="rounded-md border border-white/10 bg-[#1c1d22] px-3 py-1.5 text-xs text-white focus:border-[#619CD1] focus:outline-none"
              >
                <option value="rtl">RTL (Manga)</option>
                <option value="ltr">LTR (Western)</option>
              </select>
            </div>

            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              className="rounded-md bg-[#619CD1] px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-[#4f87be]"
            >
              Browse files
            </button>
          </div>
        </div>
      )}

      {/* ── Working state ── */}
      {isWorking && (
        <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-white/[0.06] bg-[#14151a] py-16">
          <Loader2 className="animate-spin text-[#619CD1]" size={32} />
          <p className="text-sm font-medium text-white">{statusLabel}</p>
          {progress && (
            <p className="font-mono text-xs text-gray-500">
              {progress.completed} / {progress.total} pages complete
            </p>
          )}
        </div>
      )}

      {/* ── Error banner ── */}
      {phase === "error" && error && (
        <div className="flex flex-col gap-4">
          <div className="flex items-center justify-between gap-3 rounded-lg border border-red-900/50 bg-red-900/10 p-4 text-red-400">
            <div className="flex items-center gap-2">
              <AlertTriangle size={18} />
              <span className="text-sm">{error}</span>
            </div>
            <button
              type="button"
              onClick={reset}
              className="flex items-center gap-1.5 rounded bg-red-900/30 px-3 py-1 text-xs hover:bg-red-900/50"
            >
              <RefreshCw size={13} /> Retry
            </button>
          </div>
        </div>
      )}

      {/* ── Done / resume: thumbnail grid ── */}
      {hasPages && !isWorking && phase !== "error" && (
        <div className="flex flex-col gap-4">
          {/* Summary */}
          <div className="flex items-center justify-between gap-3">
            <p className="text-sm text-gray-300">
              <span className="font-semibold text-white">
                {completedPages.length}
              </span>{" "}
              page{completedPages.length === 1 ? "" : "s"} ·{" "}
              <span className="font-semibold text-white">{totalPanels}</span>{" "}
              panel{totalPanels === 1 ? "" : "s"} detected
            </p>
            <button
              type="button"
              onClick={reset}
              className="flex items-center gap-1.5 rounded-md border border-white/10 px-3 py-1 text-xs text-gray-400 hover:bg-white/5"
            >
              <RefreshCw size={13} /> Start over
            </button>
          </div>

          {/* Thumbnail grid */}
          <div className="grid grid-cols-3 gap-3 sm:grid-cols-4">
            {pages.map((page) => (
              <div
                key={page.id}
                className="relative overflow-hidden rounded-xl border border-white/[0.06] bg-[#14151a]"
              >
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={page.previewUrl}
                  alt={page.fileName}
                  className="aspect-[3/4] w-full object-cover"
                />
                {/* Panel count badge */}
                {page.status === "completed" && page.panels.length > 0 && (
                  <div className="absolute bottom-1.5 right-1.5 rounded-full bg-[#619CD1] px-1.5 py-0.5 text-[10px] font-bold text-white">
                    {page.panels.length}
                  </div>
                )}
                {/* Error overlay */}
                {page.status === "error" && (
                  <div className="absolute inset-0 flex items-center justify-center bg-black/60">
                    <AlertTriangle size={20} className="text-red-400" />
                  </div>
                )}
                {/* Processing overlay */}
                {page.status === "processing" && (
                  <div className="absolute inset-0 flex items-center justify-center bg-black/40">
                    <Loader2
                      size={20}
                      className="animate-spin text-[#619CD1]"
                    />
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
