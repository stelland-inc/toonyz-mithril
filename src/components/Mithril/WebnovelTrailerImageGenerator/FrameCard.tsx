"use client";

import { useState } from "react";
import { ChevronDown, Download, ImageOff, Loader2, Pencil, RefreshCw, Upload, Wand2 } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { FrameCardProps } from "./types";
import FrameReferenceStrip from "../shared/FrameReferenceStrip";

export default function FrameCard({
  frame,
  onPromptChange,
  onRemixPromptChange,
  onGenerate,
  onUpload,
  onRemix,
  onEdit,
  onDownload,
  onOpenModal,
  isBatchRunning,
  globalIdx,
  characterAssets,
  layout = "stacked",
  missingSheets,
}: FrameCardProps) {
  const { t } = useLanguage();
  const [isRemixOpen, setIsRemixOpen] = useState(true);
  const isSplit = layout === "split";

  return (
    <div
      className={`bg-slate-900/60 rounded-xl overflow-hidden border transition-colors ${
        frame.isLoading ? "border-[#619CD1] ring-1 ring-[#619CD1]/40" : "border-slate-800 hover:border-slate-700"
      }`}
    >
      <div className={isSplit ? "flex flex-col sm:flex-row" : ""}>
      {/* Image Preview */}
      <div
        className={`relative group aspect-video bg-black/30 flex items-center justify-center cursor-pointer ${
          isSplit ? "sm:w-2/5 shrink-0" : ""
        }`}
        onClick={() => frame.imageUrl && onOpenModal(frame.imageUrl)}
      >
        {frame.isLoading && !frame.remixImageUrl ? (
          <div className="flex flex-col items-center gap-2">
            <Loader2 className={`w-6 h-6 animate-spin ${frame.status === 'retrying' ? 'text-orange-400' : 'text-[#619CD1]'}`} />
            {frame.status === 'retrying' && (
              <span className="text-[11px] text-orange-400 font-medium">{t("imagegen_retrying")}</span>
            )}
          </div>
        ) : frame.imageUrl ? (
          <img
            src={frame.imageUrl.startsWith("data:") ? frame.imageUrl : `${frame.imageUrl}${frame.imageUpdatedAt ? `?t=${frame.imageUpdatedAt}` : ""}`}
            alt={`Frame ${frame.frameLabel}`}
            className="w-full h-full object-contain"
          />
        ) : (
          <ImageOff className="w-8 h-8 text-slate-700" strokeWidth={1.25} />
        )}
      </div>

      {/* Controls */}
      <div className={`p-3 space-y-2.5 ${isSplit ? "sm:w-3/5 min-w-0" : ""}`}>
        {/* Header Row */}
        <div className="flex justify-between items-center gap-2">
          <div className="flex items-center gap-1.5 text-xs text-slate-400 min-w-0">
            <span className="font-semibold text-slate-200 shrink-0">{frame.frameLabel}</span>
            <span className="text-slate-700 shrink-0">·</span>
            <span className="shrink-0">#{frame.frameNumber}</span>
            {frame.status === 'retrying' && (
              <span className="text-[10px] font-medium text-orange-400 bg-orange-500/10 px-1.5 py-0.5 rounded animate-pulse shrink-0">
                {t("imagegen_retrying_badge")}
              </span>
            )}
          </div>
          <div className="flex items-center gap-1 shrink-0">
            {frame.imageUrl && (
              <button
                onClick={() => onDownload(frame.id)}
                className="p-1.5 text-slate-400 hover:text-white hover:bg-slate-700 rounded-md transition-colors"
                title={t("imagegen_download")}
              >
                <Download className="w-3.5 h-3.5" />
              </button>
            )}
            {onUpload && (
              <label
                className={`p-1.5 text-slate-400 hover:text-white hover:bg-slate-700 rounded-md transition-colors ${
                  isBatchRunning || frame.isLoading ? "opacity-40 cursor-not-allowed pointer-events-none" : "cursor-pointer"
                }`}
                title={t("imagegen_upload_frame")}
              >
                <Upload className="w-3.5 h-3.5" />
                <input
                  type="file"
                  accept="image/*"
                  className="hidden"
                  disabled={isBatchRunning || frame.isLoading}
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) onUpload(frame.id, file);
                    // Reset so the same file can be picked again
                    e.target.value = "";
                  }}
                />
              </label>
            )}
            <button
              onClick={() => onEdit(frame.id)}
              className="p-1.5 text-slate-400 hover:text-white hover:bg-slate-700 rounded-md transition-colors"
              title={t("imagegen_edit")}
            >
              <Pencil className="w-3.5 h-3.5" />
            </button>
            <button
              onClick={() => onGenerate(frame.id)}
              disabled={isBatchRunning || frame.isLoading}
              className="flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-medium bg-[#619CD1] text-white rounded-md hover:bg-[#4A84BA] transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
            >
              {frame.isLoading && !frame.remixImageUrl ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : frame.imageUrl ? (
                <RefreshCw className="w-3.5 h-3.5" />
              ) : (
                <Wand2 className="w-3.5 h-3.5" />
              )}
              {frame.imageUrl ? t("imagegen_regenerate") : t("imagegen_generate")}
            </button>
          </div>
        </div>

        {/* Original Prompt */}
        <div className="space-y-1">
          <label className="text-[10px] font-medium text-slate-500 uppercase tracking-wide">
            {t("imagegen_original_prompt")}
          </label>
          <textarea
            value={frame.prompt}
            onChange={(e) => onPromptChange(frame.id, e.target.value)}
            className="w-full text-xs text-slate-300 bg-slate-950/60 p-2 rounded-md border border-slate-800 focus:border-[#619CD1] outline-none resize-none no-scrollbar"
            rows={2}
          />
        </div>

        {/* 스토리 — narration carried over from the storyboard clip (read-only) */}
        <div className="space-y-1">
          <label className="text-[10px] font-medium text-slate-500 uppercase tracking-wide">
            {t("imagegen_story")}
          </label>
          <p className="w-full min-h-[40px] max-h-24 overflow-y-auto no-scrollbar text-xs text-slate-400 bg-slate-950/60 p-2 rounded-md border border-slate-800 whitespace-pre-wrap">
            {frame.story}
          </p>
        </div>

        {/* #967: the references the backend received for this image (read-only) */}
        <FrameReferenceStrip references={frame.references} missingSheets={missingSheets} onOpenImage={onOpenModal} />

        {/* Inpaint result — legacy data only; nothing in the app writes this
            field anymore, so it only ever shows for frames carried over from
            before that feature was retired. */}
        {frame.inpaintedImageUrl && (
          <div className="space-y-1">
            <label className="text-[10px] font-medium text-blue-300/80 uppercase tracking-wide">
              {t("imagegen_inpaint_result")}
            </label>
            <div
              className="relative aspect-video bg-black/40 rounded-md overflow-hidden cursor-pointer border border-blue-500/30"
              onClick={() => onOpenModal(frame.inpaintedImageUrl!)}
            >
              <img
                src={frame.inpaintedImageUrl}
                alt={`Inpaint ${frame.frameLabel}`}
                className="w-full h-full object-contain"
              />
            </div>
          </div>
        )}

        {/* Remix Section - Only show if image exists */}
        {frame.imageUrl && (
          <div>
            <button
              onClick={() => setIsRemixOpen(!isRemixOpen)}
              className={`w-full flex items-center justify-center gap-1.5 py-1.5 text-xs font-medium rounded-md border transition-colors ${
                isRemixOpen
                  ? "bg-purple-500/15 border-purple-500/40 text-purple-300"
                  : "bg-transparent border-slate-800 text-slate-400 hover:border-slate-700 hover:text-purple-300"
              }`}
            >
              <Wand2 className="w-3.5 h-3.5" />
              {isRemixOpen ? t("imagegen_close_remix") : t("imagegen_open_remix")}
              <ChevronDown className={`w-3.5 h-3.5 transition-transform ${isRemixOpen ? "rotate-180" : ""}`} />
            </button>

            {isRemixOpen && (
              <div className="mt-2 p-2.5 bg-purple-500/5 border border-purple-500/20 rounded-lg space-y-2">
                {/* Remix Image Preview */}
                {frame.remixImageUrl && (
                  <div
                    className="relative group aspect-video bg-black/40 rounded-md overflow-hidden cursor-pointer border border-purple-500/30"
                    onClick={() => onOpenModal(frame.remixImageUrl!)}
                  >
                    {frame.isLoading ? (
                      <div className="absolute inset-0 flex items-center justify-center bg-black/50 z-10">
                        <Loader2 className="w-5 h-5 text-purple-300 animate-spin" />
                      </div>
                    ) : (
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          onDownload(frame.id, true);
                        }}
                        className="absolute top-1.5 right-1.5 z-10 p-1.5 bg-slate-900/80 rounded-md hover:bg-slate-800 transition-colors"
                        title={t("imagegen_download_remix")}
                      >
                        <Download className="w-3.5 h-3.5 text-white" />
                      </button>
                    )}
                    <img
                      src={frame.remixImageUrl}
                      alt={`Remix ${frame.frameLabel}`}
                      className="w-full h-full object-contain"
                    />
                    <div className="absolute bottom-0 left-0 right-0 bg-purple-600/70 py-0.5 text-center">
                      <span className="text-[9px] font-semibold text-white uppercase tracking-wide">
                        {t("imagegen_remix_result")}
                      </span>
                    </div>
                  </div>
                )}

                <label className="text-[10px] font-medium text-purple-300/80 uppercase tracking-wide">
                  {t("imagegen_remix_prompt")}
                </label>
                <textarea
                  value={frame.remixPrompt || ""}
                  onChange={(e) => onRemixPromptChange(frame.id, e.target.value)}
                  placeholder={t("imagegen_remix_placeholder")}
                  className="w-full min-h-[8rem] text-sm text-purple-100 bg-slate-950/60 p-2.5 rounded-md border border-purple-500/20 focus:border-purple-400 outline-none resize-y no-scrollbar"
                  rows={6}
                />
                <button
                  onClick={() => onRemix(frame.id)}
                  disabled={frame.isLoading || !frame.remixPrompt}
                  className="w-full flex items-center justify-center gap-1.5 py-1.5 bg-[#619CD1] hover:bg-[#4A84BA] disabled:opacity-40 disabled:cursor-not-allowed text-white text-xs font-medium rounded-md transition-colors"
                >
                  {frame.isLoading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  {frame.isLoading ? t("imagegen_remixing") : t("imagegen_run_remix")}
                </button>
              </div>
            )}
          </div>
        )}
      </div>
      </div>

      {/* Error Display */}
      {frame.error && (
        <p className="text-[11px] text-rose-400 px-3 pb-2.5">{frame.error}</p>
      )}
    </div>
  );
}
