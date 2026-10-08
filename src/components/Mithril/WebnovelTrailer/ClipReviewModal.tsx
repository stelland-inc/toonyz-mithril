"use client";

import { useMemo, useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { WebnovelTrailerFrame } from "./types";
import { Dialog, DialogContent, DialogTitle } from "@/components/shadcnUI/Dialog";
import { Button } from "@/components/shadcnUI/Button";

type VariantKey = 'A' | 'B' | 'C' | 'D';
/** 'selected' follows each clip's own selectedVariant; A-D pin every clip to one variant. */
type ReviewVariant = 'selected' | VariantKey;

const VARIANT_KEYS: VariantKey[] = ['A', 'B', 'C', 'D'];
const DEFAULT_CLIP_SECONDS = 5;

interface ClipReviewModalProps {
  frames: WebnovelTrailerFrame[];
  /** Same "16:9" style value the stage uses; drives the tile shape. */
  aspectRatio: string;
  onClose: () => void;
  /** Clicking a clip's tile closes the modal and jumps to that clip's card. */
  onSelectFrame?: (frameId: string) => void;
}

function resolveImage(frame: WebnovelTrailerFrame, variant: ReviewVariant): string | null {
  const key: VariantKey = variant === 'selected' ? (frame.selectedVariant ?? 'A') : variant;
  const perVariant = { A: frame.imageUrlA, B: frame.imageUrlB, C: frame.imageUrlC, D: frame.imageUrlD }[key];
  if (perVariant) return perVariant;
  // Pinned variants must not silently fall back to another variant's image —
  // only the follow-the-selection mode reuses the legacy single-image fields.
  if (variant !== 'selected') return null;
  return frame.imageData ?? frame.imageUrl ?? null;
}

function clipSeconds(frame: WebnovelTrailerFrame): number {
  const parsed = parseFloat(frame.clipLength ?? '');
  return Number.isFinite(parsed) && parsed > 0 ? parsed : DEFAULT_CLIP_SECONDS;
}

export default function ClipReviewModal({ frames, aspectRatio, onClose, onSelectFrame }: ClipReviewModalProps) {
  const { t } = useLanguage();
  const [variant, setVariant] = useState<ReviewVariant>('selected');

  const tileAspect = aspectRatio.replace(':', ' / ');

  const images = useMemo(
    () => frames.map((frame) => resolveImage(frame, variant)),
    [frames, variant],
  );
  const missingCount = images.filter((url) => !url).length;

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent
        showCloseButton
        closeOnOutsideClick
        className="left-0 top-0 max-w-none w-screen h-screen translate-x-0 translate-y-0 p-0 gap-0 flex flex-col bg-black/90 backdrop-blur-sm border-none rounded-none"
      >
      <DialogTitle className="sr-only">{t("trailer_review_title")}</DialogTitle>
      {/* Header */}
      <div className="relative flex items-center justify-between gap-3 flex-wrap pl-6 pr-14 py-4 border-b border-white/10">
        <div className="flex items-baseline gap-3">
          <h2 className="text-lg font-bold text-white">{t("trailer_review_title")}</h2>
          <span className="text-xs text-slate-400">
            {frames.length} {t("trailer_review_clips")}
            {missingCount > 0 && (
              <span className="ml-2 text-yellow-400">{missingCount} {t("trailer_review_missing")}</span>
            )}
          </span>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          {/* Variant selector */}
          <div className="bg-slate-900 rounded-lg p-1 flex text-xs font-bold">
            <Button
              variant="ghost"
              onClick={() => setVariant('selected')}
              className={`h-auto px-3 py-1 rounded ${variant === 'selected' ? 'bg-slate-600 text-white hover:bg-slate-600' : 'text-slate-400 hover:text-white hover:bg-transparent'}`}
            >
              {t("trailer_review_variant_selected")}
            </Button>
            {VARIANT_KEYS.map((v) => (
              <Button
                key={v}
                variant="ghost"
                onClick={() => setVariant(v)}
                className={`h-auto px-3 py-1 rounded ${variant === v ? 'bg-slate-600 text-white hover:bg-slate-600' : 'text-slate-400 hover:text-white hover:bg-transparent'}`}
              >
                {v}
              </Button>
            ))}
          </div>
        </div>
      </div>

      {/* Body */}
      <div className="flex-1 overflow-y-auto p-6">
        <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-4 2xl:grid-cols-5 gap-4">
          {frames.map((frame, index) => {
            const url = images[index];
            return (
              <div
                key={frame.id}
                role={onSelectFrame ? "button" : undefined}
                tabIndex={onSelectFrame ? 0 : undefined}
                onClick={onSelectFrame ? () => { onSelectFrame(frame.id); onClose(); } : undefined}
                className={`rounded-lg overflow-hidden border border-white/10 ${onSelectFrame ? "cursor-pointer hover:border-white/30 transition-colors" : ""}`}
              >
                <div className="relative bg-slate-900" style={{ aspectRatio: tileAspect }}>
                  {url ? (
                    <img src={url} alt={`${t("trailer_clip")} ${frame.frameNumber}`} className="w-full h-full object-cover" />
                  ) : (
                    <div className="w-full h-full flex items-center justify-center text-[11px] text-slate-600 font-bold">
                      {t("trailer_review_no_image")}
                    </div>
                  )}
                  <span className="absolute top-1.5 left-1.5 px-1.5 py-0.5 rounded bg-black/70 text-[10px] font-bold text-white">
                    #{frame.frameNumber}
                  </span>
                  <span className="absolute top-1.5 right-1.5 px-1.5 py-0.5 rounded bg-black/70 text-[10px] font-bold text-slate-300">
                    {variant === 'selected' ? (frame.selectedVariant ?? 'A') : variant} · {clipSeconds(frame)}s
                  </span>
                </div>
                {(frame.dialogueKo || frame.narrationKo || frame.story) && (
                  <p className="px-2 py-1.5 text-[11px] text-slate-400 line-clamp-2 bg-slate-900/60">
                    {frame.dialogueKo || frame.narrationKo || frame.story}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      </div>
      </DialogContent>
    </Dialog>
  );
}
