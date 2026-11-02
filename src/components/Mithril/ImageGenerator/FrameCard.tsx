"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslateOnSave } from "../hooks/useTranslateOnSave";
import { ChevronDown, ChevronUp, Loader2, Upload, Wand2 } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { FrameCardProps } from "./types";
import FrameReferenceStrip from "../shared/FrameReferenceStrip";

const ImageIcon = () => (
  <svg
    xmlns="http://www.w3.org/2000/svg"
    className="h-12 w-12 text-slate-700"
    fill="none"
    viewBox="0 0 24 24"
    stroke="currentColor"
    strokeWidth={1}
  >
    <path
      strokeLinecap="round"
      strokeLinejoin="round"
      d="M4 16l4.586-4.586a2 2 0 012.828 0L16 16m-2-2l1.586-1.586a2 2 0 012.828 0L20 14m-6-6h.01M6 20h12a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 00-2 2v12a2 2 0 002 2z"
    />
  </svg>
);

/**
 * Card layout follows the STEP5 mockup (Figma 171:3339):
 *   image (배경 / 장면 chips overlaid) → 프롬프트 bar + 재생성 → 스토리 box.
 * Controls the mockup does not show (Ref#, per-card download) live inside the
 * 프롬프트 수정 panel that opens under the prompt bar, so the collapsed card
 * matches the design without dropping working features.
 */
export default function FrameCard({
  frame,
  onPromptChange,
  onBgChange,
  onRefChange,
  onGenerate,
  onUpload,
  onEdit,
  onInpaint,
  onUseInpaint,
  onDownload,
  onOpenModal,
  onOpenEditor,
  isBatchRunning,
  isInpainting,
  globalIdx,
  characterAssets,
  readTranslation,
  onPromptSourceKoChange,
  projectId,
  missingSheets,
}: FrameCardProps) {
  const { t } = useLanguage();
  // #597: the prompt sits collapsed until clicked, then expands downward for editing.
  const [isPromptOpen, setIsPromptOpen] = useState(false);
  // #597: 재생성 is a dropdown — full regeneration vs partial (inpaint region).
  const [isRegenMenuOpen, setIsRegenMenuOpen] = useState(false);
  const regenMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!isRegenMenuOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (!regenMenuRef.current?.contains(e.target as Node)) setIsRegenMenuOpen(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setIsRegenMenuOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [isRegenMenuOpen]);

  // #804. The collapsed bar is always the canonical English, so a director can
  // see at a glance what the provider will actually receive. Korean lives in
  // the editor, which follows the UI language.
  const koEditing = !!readTranslation?.active && !!projectId && !!onPromptSourceKoChange;
  const { save: translateOnSave, isTranslating } = useTranslateOnSave();

  // Only a frame whose editor is open needs a rendering, so registration
  // happens on the panel — not the card. A collapsed grid costs nothing.
  const rendering = koEditing
    ? readTranslation!.getDisplay(frame.prompt, frame.promptSourceKo)
    : { text: frame.prompt, isTranslated: false, isLoading: false };

  const setPanelNode = useCallback(
    (el: HTMLDivElement | null) => {
      readTranslation?.registerNode(el, frame.prompt, "image");
    },
    [readTranslation, frame.prompt]
  );

  // Draft for the Korean editor. `isDirty` keeps a late-arriving rendering
  // from overwriting what the director has already started typing.
  const [koDraft, setKoDraft] = useState<string | null>(null);
  const [isDirty, setIsDirty] = useState(false);

  useEffect(() => {
    if (!isPromptOpen || !koEditing || isDirty) return;
    if (rendering.isTranslated) setKoDraft(rendering.text);
  }, [isPromptOpen, koEditing, isDirty, rendering.isTranslated, rendering.text]);

  // Closing the panel drops an uncommitted draft: the canonical prompt is the
  // source of truth, and a stale draft would silently reappear on reopen.
  useEffect(() => {
    if (isPromptOpen) return;
    setKoDraft(null);
    setIsDirty(false);
  }, [isPromptOpen]);

  // The English-UI editor writes straight to the canonical prompt, so a
  // director typing Korean here would otherwise reach the provider untranslated
  // — there is no Korean draft to save and no reading layer to route through.
  // Blur is the commit: the hook short-circuits non-Korean input before any
  // network call, so an English edit costs nothing.
  const handleEnPromptBlur = async () => {
    if (koEditing || !projectId || !frame.prompt.trim()) return;
    const result = await translateOnSave(frame.prompt, "image", projectId);
    if (!result.translated) return;
    onPromptChange(frame.id, result.finalValue);
    onPromptSourceKoChange?.(frame.id, result.sourceKo);
  };

  const handleKoSave = async () => {
    if (koDraft === null || !projectId) return;
    const result = await translateOnSave(koDraft, "image", projectId);
    onPromptChange(frame.id, result.finalValue);
    onPromptSourceKoChange?.(frame.id, result.sourceKo);
    setIsDirty(false);
    setIsPromptOpen(false);
  };

  // The dropdown only makes sense once there is an image to partially rewrite,
  // and only where an inpaint handler is actually wired up.
  const canRegenerate = !!frame.imageUrl;
  const canPartialRegenerate = canRegenerate && !!onInpaint;
  // `isTranslating` belongs here: until a commit lands, `frame.prompt` is still
  // the pre-edit English, so generating now would silently use the stale prompt.
  const isBusy = isBatchRunning || frame.isLoading || !!isInpainting || isTranslating;

  return (
    <div
      className={`bg-slate-800/80 rounded-lg p-3 flex flex-col gap-2 shadow-lg border border-slate-700/50 ${
        frame.isLoading ? "ring-2 ring-cyan-500 animate-pulse" : isInpainting ? "ring-2 ring-blue-500 animate-pulse" : ""
      }`}
    >
      {/* Image Preview — every card in a sequence is the same size (Figma 171:3339) */}
      <div
        className="relative group aspect-video bg-slate-900 flex items-center justify-center rounded overflow-hidden cursor-pointer"
        onClick={() => {
          if (frame.imageUrl) onOpenModal(frame.imageUrl);
          else if (onOpenEditor && !frame.isLoading) onOpenEditor(frame.id);
        }}
      >
        {frame.isLoading ? (
          <div className="flex flex-col items-center gap-2">
            <Loader2 className={`w-8 h-8 animate-spin ${frame.status === 'retrying' ? 'text-orange-500' : 'text-cyan-500'}`} />
            {frame.status === 'retrying' && (
              <span className="text-[10px] text-orange-400 font-bold">{t("imagegen_retrying")}</span>
            )}
          </div>
        ) : frame.imageUrl ? (
          <img
            src={frame.imageUrl.startsWith("data:") ? frame.imageUrl : `${frame.imageUrl}${frame.imageUpdatedAt ? `?t=${frame.imageUpdatedAt}` : ""}`}
            alt={`Frame ${frame.frameLabel}`}
            className="w-full h-full object-contain"
          />
        ) : (
          <ImageIcon />
        )}

        {/* Empty tile: hover/focus reveals a one-click generate for this frame's current prompt.
            Clicking elsewhere on the tile opens the detail editor. */}
        {!frame.imageUrl && !frame.isLoading && (
          <button
            type="button"
            disabled={isBatchRunning || isBusy}
            onClick={(e) => {
              e.stopPropagation();
              onGenerate(frame.id);
            }}
            className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 z-10 flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-600 text-white text-xs font-bold shadow-lg opacity-0 group-hover:opacity-100 focus:opacity-100 transition-opacity hover:bg-cyan-500 disabled:opacity-40 disabled:cursor-not-allowed"
          >
            <Wand2 className="w-3.5 h-3.5" />
            {t("imagegen_hover_generate")}
          </button>
        )}

        {/* Frame label chip — bottom-left over the image. Uses frameLabel (1A, 2C)
            so it encodes clip + variant and does not collide with the scene
            header's own 장면 N numbering. */}
        <span className="absolute bottom-2 left-2 px-1.5 py-px rounded bg-cyan-300/80 text-slate-900 text-[9px] leading-[14px] font-bold">
          {frame.frameLabel}
        </span>

        {/* 배경 chip — bottom-right over the image. Editable so the BG ID stays reachable. */}
        <div
          className="absolute bottom-2 right-2 flex items-center gap-0.5"
          onClick={(e) => e.stopPropagation()}
        >
          <span className="text-[9px] font-bold text-slate-200">
            {t("imagegen_bg_id")}
          </span>
          <input
            type="text"
            value={frame.backgroundId ?? ""}
            onChange={(e) => onBgChange(frame.id, e.target.value)}
            // Width tracks the value so the chip matches the 장면 chip's proportions
            // instead of reserving a fixed box. box-sizing is border-box (Tailwind
            // preflight), so the horizontal padding has to be added back or the text
            // gets clipped to roughly one character. backgroundId can be undefined
            // for frames that never had one assigned (e.g. mock-pipeline frames).
            style={{ width: `calc(${Math.max(4, (frame.backgroundId ?? "").length)}ch + 1rem)` }}
            // `!text-[9px]` is required: globals.css sets `input[type='text'] { font-size: 1rem }`,
            // whose specificity (0,1,1) outranks a plain utility class (0,1,0).
            className="px-1.5 py-px rounded bg-slate-200 text-slate-900 !text-[9px] leading-[14px] font-bold text-center outline-none focus:ring-1 focus:ring-cyan-400"
            title={t("imagegen_bg_id_tooltip")}
          />
        </div>

        {/* Open the focused editor (remix chat) — only once there is an image to edit */}
        {onOpenEditor && frame.imageUrl && !frame.isLoading && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onOpenEditor(frame.id);
            }}
            title={t("imagegen_open_remix")}
            className="absolute top-2 right-2 p-1.5 rounded bg-slate-900/80 text-slate-200 hover:bg-slate-700 opacity-0 group-hover:opacity-100 transition-opacity"
          >
            <Wand2 className="w-3.5 h-3.5" />
          </button>
        )}

        {frame.status === 'retrying' && (
          <span className="absolute top-2 left-2 text-[10px] font-black text-orange-400 bg-orange-900/70 px-2 py-0.5 rounded animate-pulse">
            {t("imagegen_retrying_badge")}
          </span>
        )}
      </div>

      {/* 프롬프트 bar + 재생성 */}
      <div className="flex items-stretch gap-2">
        <button
          type="button"
          onClick={() => setIsPromptOpen((open) => !open)}
          aria-expanded={isPromptOpen}
          className="flex-1 min-w-0 flex items-center gap-1.5 px-2 py-1.5 rounded bg-slate-900/60 border border-slate-700 hover:border-slate-500 transition-colors"
        >
          {isPromptOpen ? (
            <ChevronUp className="w-3 h-3 text-slate-400 flex-shrink-0" />
          ) : (
            <ChevronDown className="w-3 h-3 text-slate-400 flex-shrink-0" />
          )}
          <span className="text-[11px] font-bold text-slate-200 flex-shrink-0">
            {t("imagegen_prompt")}
          </span>
          {!isPromptOpen && (
            <span className="text-[10px] text-slate-500 truncate min-w-0">{frame.prompt}</span>
          )}
        </button>

        {onUpload && (
          <label
            className={`flex-shrink-0 flex items-center px-2 rounded bg-slate-900/60 border border-slate-700 text-slate-300 transition-colors ${
              isBusy ? "opacity-50 cursor-not-allowed pointer-events-none" : "cursor-pointer hover:border-slate-500 hover:text-white"
            }`}
            title={t("imagegen_upload_frame")}
          >
            <Upload className="w-3 h-3" />
            <input
              type="file"
              accept="image/*"
              className="hidden"
              disabled={isBusy}
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) onUpload(frame.id, file);
                // Reset so the same file can be picked again
                e.target.value = "";
              }}
            />
          </label>
        )}

        {canPartialRegenerate ? (
          <div className="relative flex-shrink-0" ref={regenMenuRef}>
            <button
              onClick={() => setIsRegenMenuOpen((open) => !open)}
              disabled={isBusy}
              aria-haspopup="menu"
              aria-expanded={isRegenMenuOpen}
              className="h-full px-3 text-[11px] bg-[#619CD1] text-white rounded font-bold hover:bg-[#4A84BA] transition-colors disabled:opacity-50 flex items-center justify-center gap-1"
            >
              {frame.isLoading ? "..." : t("imagegen_regenerate")}
              <ChevronDown className="w-2.5 h-2.5" />
            </button>

            {isRegenMenuOpen && (
              <div
                role="menu"
                className="absolute right-0 top-full mt-1 z-20 w-44 bg-slate-800 border border-slate-600 rounded shadow-xl overflow-hidden"
              >
                <button
                  role="menuitem"
                  onClick={() => {
                    setIsRegenMenuOpen(false);
                    onGenerate(frame.id);
                  }}
                  className="w-full px-2 py-1.5 text-left text-[10px] font-bold text-slate-200 hover:bg-slate-700 transition-colors"
                >
                  {t("imagegen_regenerate_full")}
                  <span className="block text-[9px] font-normal text-slate-500">
                    {t("imagegen_regenerate_full_hint")}
                  </span>
                </button>
                <button
                  role="menuitem"
                  onClick={() => {
                    setIsRegenMenuOpen(false);
                    onInpaint?.(frame.id);
                  }}
                  className="w-full px-2 py-1.5 text-left text-[10px] font-bold text-blue-300 hover:bg-slate-700 transition-colors border-t border-slate-700"
                >
                  {t("imagegen_regenerate_partial")}
                  <span className="block text-[9px] font-normal text-slate-500">
                    {t("imagegen_regenerate_partial_hint")}
                  </span>
                </button>
              </div>
            )}
          </div>
        ) : (
          <button
            onClick={() => onGenerate(frame.id)}
            disabled={isBusy}
            className="flex-shrink-0 px-3 text-[11px] bg-[#619CD1] text-white rounded font-bold hover:bg-[#4A84BA] transition-colors disabled:opacity-50"
          >
            {frame.isLoading
              ? "..."
              : canRegenerate
                ? t("imagegen_regenerate")
                : t("imagegen_generate")}
          </button>
        )}
      </div>

      {/* 프롬프트 수정 — expands downward from the prompt bar */}
      {isPromptOpen && (
        <div ref={setPanelNode} className="p-2 bg-slate-900/40 border border-slate-700 rounded space-y-2">
          <span className="text-[9px] font-bold text-slate-500 uppercase">
            {t("imagegen_prompt_edit")}
          </span>
          {koEditing ? (
            // Korean editor. Edits are committed explicitly rather than on
            // every keystroke, because saving has to round-trip KO->EN before
            // the canonical prompt can be replaced.
            <>
              <textarea
                value={koDraft ?? rendering.text}
                onChange={(e) => {
                  setKoDraft(e.target.value);
                  setIsDirty(true);
                }}
                disabled={rendering.isLoading || isTranslating}
                className="w-full text-[11px] text-slate-300 bg-slate-900/60 p-2 rounded border border-slate-700 focus:border-cyan-500 outline-none resize-none no-scrollbar disabled:opacity-60"
                rows={6}
              />
              <div className="flex items-center gap-2">
                <button
                  onClick={handleKoSave}
                  disabled={!isDirty || isTranslating || rendering.isLoading}
                  className="px-2 py-1 text-[10px] font-bold bg-[#619CD1] text-white rounded hover:bg-[#4A84BA] transition-colors disabled:opacity-50"
                >
                  {isTranslating
                    ? t("prompt_translate_translating")
                    : t("storyboard_edit_save")}
                </button>
                {rendering.isLoading && (
                  <span className="text-[9px] text-slate-500">
                    {t("prompt_translate_translating")}
                  </span>
                )}
              </div>
            </>
          ) : (
            <>
              <textarea
                value={frame.prompt}
                onChange={(e) => onPromptChange(frame.id, e.target.value)}
                onBlur={handleEnPromptBlur}
                disabled={isTranslating}
                className="w-full text-[11px] text-slate-300 bg-slate-900/60 p-2 rounded border border-slate-700 focus:border-cyan-500 outline-none resize-none no-scrollbar disabled:opacity-60"
                rows={6}
              />
              {isTranslating && (
                <span className="text-[9px] text-slate-500">
                  {t("prompt_translate_translating")}
                </span>
              )}
            </>
          )}

          <div className="flex items-center gap-2">
            <input
              type="text"
              value={frame.refFrame}
              onChange={(e) => onRefChange(frame.id, e.target.value)}
              className="w-16 text-[10px] bg-slate-900/60 p-1.5 rounded border border-slate-700 text-slate-300 focus:border-cyan-500 outline-none"
              placeholder={t("imagegen_ref")}
              title={t("imagegen_ref_tooltip")}
            />
            {frame.imageUrl && (
              <button
                onClick={() => onDownload(frame.id)}
                className="px-2 py-1.5 text-[10px] bg-slate-700 text-white rounded font-bold hover:bg-slate-600 transition-colors"
                title={t("imagegen_download")}
              >
                ⬇️
              </button>
            )}
          </div>

        </div>
      )}

      {/* Inpaint Result — legacy frames only; new partial regenerations land in the main slot */}
      {frame.inpaintedImageUrl && onUseInpaint && (
        <div className="p-2 bg-blue-900/20 border border-blue-500/30 rounded">
          <div
            className="relative group aspect-video bg-black rounded overflow-hidden cursor-pointer border border-blue-500/50"
            onClick={() => onOpenModal(frame.inpaintedImageUrl!)}
          >
            {isInpainting ? (
              <div className="absolute inset-0 flex items-center justify-center bg-black/60 z-10">
                <div className="w-6 h-6 border-2 border-blue-400 border-t-transparent animate-spin rounded-full"></div>
              </div>
            ) : (
              <div className="absolute top-1 right-1 z-10 flex gap-1">
                <button
                  onClick={(e) => { e.stopPropagation(); onDownload(frame.id, false); }}
                  className="w-6 h-6 bg-slate-800/80 rounded flex items-center justify-center text-[10px] hover:bg-slate-700"
                  title={t("imagegen_download_inpaint")}
                >
                  ⬇️
                </button>
                <button
                  onClick={(e) => { e.stopPropagation(); onUseInpaint(frame.id); }}
                  className="px-1.5 h-6 bg-blue-600/90 rounded flex items-center justify-center text-[9px] font-bold text-white hover:bg-blue-500"
                  title={t("imagegen_use_as_main")}
                >
                  {t("imagegen_use")}
                </button>
              </div>
            )}
            <img
              src={frame.inpaintedImageUrl}
              alt={`Inpaint ${frame.frameLabel}`}
              className="w-full h-full object-contain"
            />
            <div className="absolute bottom-0 left-0 right-0 bg-blue-500/80 py-0.5 text-center">
              <span className="text-[8px] font-black text-white uppercase tracking-widest">
                {t("imagegen_inpaint_result")}
              </span>
            </div>
          </div>
        </div>
      )}

      {/* 스토리 — narration carried from the storyboard clip */}
      <div className="space-y-1">
        <span className="text-[11px] font-bold text-slate-200 block">
          {t("imagegen_story")}
        </span>
        <p className="w-full min-h-[64px] text-[10px] text-slate-400 bg-slate-900/60 p-2 rounded border border-slate-700 whitespace-pre-wrap overflow-y-auto max-h-24 no-scrollbar">
          {frame.story}
        </p>
      </div>

      {/* #967: the references the backend received for this image (read-only) */}
      <FrameReferenceStrip references={frame.references} missingSheets={missingSheets} onOpenImage={onOpenModal} />

      {/* Error Display */}
      {frame.error && (
        <p className="text-[10px] text-rose-400 mt-1">{frame.error}</p>
      )}
    </div>
  );
}
