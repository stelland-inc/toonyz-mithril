"use client";

import { useState, useEffect, useCallback, useRef, useMemo } from "react";
import { useMithril } from "../MithrilContext";
import { useToast } from "@/hooks/use-toast";
import { useLanguage } from "@/contexts/LanguageContext";
import { phrase } from "@/utils/phrases";
import { Sparkles, StopCircle, Save, Trash2, Download, Upload, FileDown, Plus } from "lucide-react";
import { getProviderConstraints, getDefaultProviderId, getProviderOptions } from "../VideoGenerator/providers";
import { compressBase64Image } from "../ImageToVideo/ImageToScriptWriter/utils/imageCompression";
import { ASPECT_RATIOS } from "../VideoGenerator/types";
import type { AspectRatio } from "../VideoGenerator/providers/types";
import {
  getWebnovelTrailerMeta,
  getWebnovelTrailerClipsByPart,
  saveWebnovelTrailerMeta,
  saveWebnovelTrailerClip,
  saveWebnovelTrailerClipsBatch,
  updateWebnovelTrailerClipStatus,
  deleteWebnovelTrailerClip,
  clearWebnovelTrailerPart,
  mapJobToClipUpdate,
  getActiveProjectJobs,
  getImageGenFrames,
  resolvePredecessorFinalClip,
} from "../services/firestore";
import { useVideoOrchestrator, type ClipUpdate } from "../VideoGenerator/useVideoOrchestrator";
import { assembleSeedancePrompt } from "../VideoGenerator/utils/assembleSeedancePrompt";
import { getClips } from "../services/firestore/storyboard";
import { useProject } from "@/contexts/ProjectContext";
import { resolveStyle, getStyleEntry, ALL_STYLE_IDS } from "@/lib/ai/directing-style";
import { updateProject } from "../services/firestore/projects";
import type { WebnovelTrailerFrame, WebnovelTrailerColumnMapping } from "./types";
import { DEFAULT_WEBNOVEL_MAPPING } from "./types";
import { parseCSV, autoDetectMapping, applyMapping } from "./utils/csvHelpers";
import { detectSeedanceAlert, requiresBgmStripping, stripBgmFromPrompt } from "./utils/apiSelector";
import VideoInpaintEditor from "@/components/Mithril/VideoInpaint/VideoInpaintEditor";

// ============================================================
// Loader
// ============================================================

function Loader({ message }: { message: string }) {
  return (
    <div className="flex flex-col items-center justify-center space-y-4 py-8">
      <div className="animate-spin rounded-full h-12 w-12 border-t-4 border-b-4 border-[#619CD1]"></div>
      <p className="text-sm text-gray-400">{message}</p>
    </div>
  );
}

// ============================================================
// Shot group color utility
// ============================================================

const getShotColor = (index: number) => {
  const colors = [
    "border-l-cyan-500/50 bg-cyan-500/5",
    "border-l-purple-500/50 bg-purple-500/5",
    "border-l-amber-500/50 bg-amber-500/5",
    "border-l-emerald-500/50 bg-emerald-500/5",
    "border-l-indigo-500/50 bg-indigo-500/5",
  ];
  return colors[index % colors.length];
};

// ============================================================
// TrailerClipCard
// ============================================================

interface TrailerClipCardProps {
  frame: WebnovelTrailerFrame;
  globalProvider: string;
  onGenerate: (id: string, variant: 'A' | 'B' | 'C' | 'D') => void;
  onRegenerate: (id: string, variant: 'A' | 'B' | 'C' | 'D') => void;
  onCancel: (id: string, variant: 'A' | 'B' | 'C' | 'D') => void;
  onGenerateAllVariants: (id: string) => void;
  onDelete: (id: string) => void;
  onUpdatePrompt: (id: string, field: PromptField, value: string) => void;
  onUpdateStartImage: (id: string, data: string | null) => void;
  onUpdateVariantImage: (id: string, variant: 'A' | 'B' | 'C' | 'D', data: string | null) => void;
  onUpdateDuration: (id: string, duration: string) => void;
  onUpdateVideoApi: (id: string, videoApi: string) => void;
  onRefinePrompt: (id: string) => Promise<void>;
  onSelectVariant: (id: string, variant: 'A' | 'B' | 'C' | 'D') => void;
  onEdit: (frameId: string, variant: 'A' | 'B' | 'C' | 'D', videoUrl: string) => void;
}

const VARIANT_DEFS = [
  { key: 'A' as const, label: 'Device',     imageKey: 'imageUrlA' as const, attentionKey: 'attentionDevice' as const },
  { key: 'B' as const, label: 'Action',     imageKey: 'imageUrlB' as const, attentionKey: 'attentionAction' as const },
  { key: 'C' as const, label: 'Expression', imageKey: 'imageUrlC' as const, attentionKey: 'attentionExpression' as const },
  { key: 'D' as const, label: 'Mood',       imageKey: 'imageUrlD' as const, attentionKey: 'attentionMood' as const },
];

type VariantKey = 'A' | 'B' | 'C' | 'D';
type ProviderPromptField = 'soraPrompt' | 'veoPromptOverride' | 'pixaiPrompt' | 'veoPrompt';
type VariantPromptField = 'videoPromptA' | 'videoPromptB' | 'videoPromptC' | 'videoPromptD';
type PromptField = ProviderPromptField | VariantPromptField;

function getEffectivePromptField(provider: string): ProviderPromptField {
  if (provider === 'sora') return 'soraPrompt';
  if (provider === 'veo3' || provider === 'veo') return 'veoPromptOverride';
  if (provider === 'pixai') return 'pixaiPrompt';
  return 'veoPrompt';
}

function getVariantPromptField(variant: VariantKey): VariantPromptField {
  return `videoPrompt${variant}` as VariantPromptField;
}

function getEffectivePromptValue(frame: WebnovelTrailerFrame, provider: string, variant: VariantKey): string {
  const variantPrompt = frame[getVariantPromptField(variant)]?.trim();
  if (variantPrompt) return variantPrompt;
  const field = getEffectivePromptField(provider);
  if (field !== 'veoPrompt' && frame[field]?.trim()) return frame[field]!;
  // Seedance assembled prompt from DirectionAnalysis (when available)
  if (frame.directionAnalysis) {
    return assembleSeedancePrompt(frame.directionAnalysis)[0].prompt;
  }
  return frame.veoPrompt;
}

function getSelectedImageUrl(frame: WebnovelTrailerFrame): string | null {
  const v = frame.selectedVariant ?? 'A';
  return { A: frame.imageUrlA, B: frame.imageUrlB, C: frame.imageUrlC, D: frame.imageUrlD }[v]
    ?? frame.imageUrl ?? null;
}

function usesPerVariantVideoState(frame: WebnovelTrailerFrame): boolean {
  return Boolean(
    frame.imageUrlA || frame.imageUrlB || frame.imageUrlC || frame.imageUrlD ||
    frame.videoPromptA || frame.videoPromptB || frame.videoPromptC || frame.videoPromptD ||
    frame.videoUrlA || frame.videoUrlB || frame.videoUrlC || frame.videoUrlD ||
    frame.statusA || frame.statusB || frame.statusC || frame.statusD ||
    frame.jobIdA || frame.jobIdB || frame.jobIdC || frame.jobIdD
  );
}

function getVariantVideoUrl(frame: WebnovelTrailerFrame, v: VariantKey): string | null | undefined {
  const variantVideoUrl = { A: frame.videoUrlA, B: frame.videoUrlB, C: frame.videoUrlC, D: frame.videoUrlD }[v];
  if (usesPerVariantVideoState(frame)) return variantVideoUrl;
  return variantVideoUrl ?? frame.videoUrl;
}
function getVariantStatus(frame: WebnovelTrailerFrame, v: VariantKey): string | undefined {
  const variantStatus = { A: frame.statusA, B: frame.statusB, C: frame.statusC, D: frame.statusD }[v];
  if (usesPerVariantVideoState(frame)) return variantStatus;
  return variantStatus ?? frame.status;
}

function normalizeSequenceNumber(value: string | number | null | undefined): string | null {
  const raw = String(value ?? '').trim();
  if (!raw) return null;
  const digits = raw.match(/\d+/)?.[0];
  if (!digits) return raw.toLowerCase();
  return String(parseInt(digits, 10));
}

function parseBulkVariantFilename(fileName: string): { sequenceNumber: string; variant: VariantKey } | null {
  const baseName = fileName.replace(/\.[^.]+$/, '').trim();
  const match = baseName.match(/^(?:frame|clip)?[_\-\s]*0*(\d+)[_\-\s]*([ABCD])$/i);
  if (!match) return null;

  return {
    sequenceNumber: String(parseInt(match[1], 10)),
    variant: match[2].toUpperCase() as VariantKey,
  };
}

function TrailerClipCard({
  frame,
  globalProvider,
  onGenerate,
  onRegenerate,
  onCancel,
  onGenerateAllVariants,
  onDelete,
  onUpdatePrompt,
  onUpdateStartImage,
  onUpdateVariantImage,
  onUpdateDuration,
  onUpdateVideoApi,
  onRefinePrompt,
  onSelectVariant,
  onEdit,
}: TrailerClipCardProps) {
  const { language, dictionary } = useLanguage();
  const [isRefiningClip, setIsRefiningClip] = useState(false);
  const [showContext, setShowContext] = useState(false);
  const [uploadingVariant, setUploadingVariant] = useState<'A' | 'B' | 'C' | 'D' | null>(null);

  const effectiveProvider = frame.videoApi || globalProvider;
  const selectedVariant = frame.selectedVariant ?? 'A';
  const promptField = getVariantPromptField(selectedVariant);
  const promptValue = getEffectivePromptValue(frame, effectiveProvider, selectedVariant);
  const selectedImageUrl = getSelectedImageUrl(frame);
  const startImageSrc = frame.imageData || selectedImageUrl;

  const selectedVideoUrl = getVariantVideoUrl(frame, selectedVariant);
  const selectedStatus = getVariantStatus(frame, selectedVariant);
  const canGenerate = !!((frame[`imageUrl${selectedVariant}` as keyof WebnovelTrailerFrame] as string | null) || frame.imageData) && !!promptValue.trim();
  const isProcessing = selectedStatus === 'pending' || selectedStatus === 'generating' || selectedStatus === 'retrying';
  const isDone = selectedStatus === 'completed' && !!selectedVideoUrl;
  const isError = selectedStatus === 'failed';
  const currentDuration = frame.clipLength ? frame.clipLength.replace(/[^0-9.]/g, '') : '5';

  const handleStartImageUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (evt) => onUpdateStartImage(frame.id, evt.target?.result as string);
    reader.readAsDataURL(file);
    e.target.value = '';
  };

  const handleVariantImageUpload = (variant: 'A' | 'B' | 'C' | 'D') => (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingVariant(variant);
    const reader = new FileReader();
    reader.onload = (evt) => {
      onUpdateVariantImage(frame.id, variant, evt.target?.result as string);
      setUploadingVariant(null);
    };
    reader.readAsDataURL(file);
    e.target.value = '';
  };

  const promptFieldLabel = `Video Prompt (${selectedVariant})`;

  return (
    <div className="bg-gray-900 rounded-lg border border-gray-700 overflow-hidden flex flex-col shadow-md hover:shadow-xl transition-all duration-300">
      {/* Header */}
      <div className="bg-gray-950 px-4 py-2 border-b border-gray-800 flex justify-between items-center">
        <span className="font-mono text-sm text-[#619CD1] font-bold">#{frame.frameNumber}</span>
        <div className="flex items-center gap-2">
          <button onClick={() => onDelete(frame.id)} className="p-1 text-gray-600 hover:text-red-500 transition-colors" title="Delete clip">
            <Trash2 className="h-3.5 w-3.5" />
          </button>
          <div className="flex items-center gap-1">
            <span className="text-[10px] text-gray-500 uppercase font-bold">API:</span>
            <select
              className="bg-gray-800 text-xs text-gray-300 border border-gray-700 rounded px-1 py-0.5 focus:outline-none focus:ring-0"
              value={frame.videoApi || ''}
              onChange={(e) => onUpdateVideoApi(frame.id, e.target.value)}
            >
              <option value="">Default ({getProviderOptions().find(p => p.id === globalProvider)?.name || globalProvider})</option>
              {getProviderOptions().map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </div>
          <div className="flex items-center gap-1">
            <span className="text-[10px] text-gray-500 uppercase font-bold">Dur:</span>
            <select
              className="bg-gray-800 text-xs text-gray-300 border border-gray-700 rounded px-1 py-0.5 focus:outline-none focus:ring-0"
              value={currentDuration}
              onChange={(e) => onUpdateDuration(frame.id, e.target.value)}
            >
              <option value="5">5s</option>
              <option value="8">8s</option>
              <option value="10">10s</option>
            </select>
          </div>
        </div>
      </div>

      <div className="flex flex-col flex-1 p-3 gap-3">
        {/* Section 1: Variant Image Strip — each slot has its own upload */}
        <div className="grid grid-cols-4 gap-1.5">
          {VARIANT_DEFS.map((v) => {
            const url = frame[v.imageKey];
            const isSelected = (frame.selectedVariant ?? 'A') === v.key;
            const attentionLabel = frame[v.attentionKey];
            const isUploading = uploadingVariant === v.key;
            const vStatus = getVariantStatus(frame, v.key);
            const vVideoUrl = getVariantVideoUrl(frame, v.key);
            const vGenerating = vStatus === 'generating' || vStatus === 'pending' || vStatus === 'retrying';
            const vDone = vStatus === 'completed' && !!vVideoUrl;
            const vFailed = vStatus === 'failed';
            return (
              <button
                key={v.key}
                onClick={() => onSelectVariant(frame.id, v.key)}
                className={`relative rounded overflow-hidden border-2 transition-all group ${isSelected ? 'border-blue-500' : 'border-gray-700 hover:border-gray-500'}`}
                style={{ aspectRatio: '1/1' }}
              >
                {isUploading ? (
                  <div className="w-full h-full bg-gray-800 flex items-center justify-center">
                    <span className="text-gray-500 text-[10px]">...</span>
                  </div>
                ) : url ? (
                  <img src={url} alt={`Variant ${v.key}`} className="w-full h-full object-cover" />
                ) : (
                  <div className="w-full h-full bg-gray-800 flex items-center justify-center">
                    <span className="text-gray-600 text-xs font-bold">{v.key}</span>
                  </div>
                )}

                {/* Per-variant video status indicator — always visible */}
                {(vGenerating || vDone || vFailed) && (
                  <div className="absolute top-0.5 left-0.5 z-10 pointer-events-none">
                    {vGenerating && <div className="w-3 h-3 rounded-full border border-[#619CD1] border-t-transparent animate-spin" />}
                    {vDone && <div className="w-3 h-3 rounded-full bg-green-500 flex items-center justify-center"><svg className="w-2 h-2 text-white" viewBox="0 0 12 12" fill="currentColor"><path d="M2 6l3 3 5-5" stroke="currentColor" strokeWidth={1.5} fill="none" strokeLinecap="round" strokeLinejoin="round"/></svg></div>}
                    {vFailed && <div className="w-3 h-3 rounded-full bg-red-500 flex items-center justify-center"><span className="text-white text-[8px] font-bold">!</span></div>}
                  </div>
                )}

                {/* Corner icons: upload + generate/cancel — visible on hover */}
                <div className="absolute top-0.5 right-0.5 flex gap-0.5 opacity-0 group-hover:opacity-100 transition-opacity z-10">
                  {/* Upload */}
                  <label
                    className="cursor-pointer flex items-center justify-center w-4 h-4 bg-black/70 hover:bg-[#619CD1] rounded text-white"
                    onClick={(e) => e.stopPropagation()}
                    title={url ? 'Replace image' : 'Upload image'}
                  >
                    <input type="file" accept="image/*" className="hidden" onChange={handleVariantImageUpload(v.key)} />
                    <svg xmlns="http://www.w3.org/2000/svg" className="w-2.5 h-2.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.5}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M4 16v2a2 2 0 002 2h12a2 2 0 002-2v-2M16 8l-4-4-4 4M12 4v12" />
                    </svg>
                  </label>
                  {/* Generate / Cancel */}
                  {url && (
                    vGenerating ? (
                      <button
                        onClick={(e) => { e.stopPropagation(); onCancel(frame.id, v.key); }}
                        className="flex items-center justify-center w-4 h-4 bg-red-700/80 hover:bg-red-600 rounded text-white"
                        title="Cancel generation"
                      >
                        <svg xmlns="http://www.w3.org/2000/svg" className="w-2.5 h-2.5" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="1"/></svg>
                      </button>
                    ) : (
                      <button
                        onClick={(e) => { e.stopPropagation(); vDone ? onRegenerate(frame.id, v.key) : onGenerate(frame.id, v.key); }}
                        className="flex items-center justify-center w-4 h-4 bg-black/70 hover:bg-[#619CD1] rounded text-white"
                        title={vDone ? 'Regenerate video' : 'Generate video'}
                      >
                        <svg xmlns="http://www.w3.org/2000/svg" className="w-2.5 h-2.5" viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>
                      </button>
                    )
                  )}
                  {/* Remove image */}
                  {url && (
                    <button
                      onClick={(e) => { e.stopPropagation(); onUpdateVariantImage(frame.id, v.key, null); }}
                      className="flex items-center justify-center w-4 h-4 bg-black/70 hover:bg-red-600 rounded text-white"
                      title="Remove image"
                    >
                      <svg xmlns="http://www.w3.org/2000/svg" className="w-2.5 h-2.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.5}>
                        <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
                      </svg>
                    </button>
                  )}
                </div>

                <div className={`absolute bottom-0 left-0 right-0 px-1 py-0.5 text-center text-[9px] font-bold truncate pointer-events-none ${isSelected ? 'bg-blue-500/80 text-white' : 'bg-black/60 text-gray-300'}`}>
                  {attentionLabel || v.label}
                </div>
              </button>
            );
          })}
        </div>

        {/* Upload fallback shown only when all 4 slots are empty (legacy single-image path) */}
        {!frame.imageUrlA && !frame.imageUrlB && !frame.imageUrlC && !frame.imageUrlD && (
          <div className="h-24 bg-gray-950 rounded-md overflow-hidden relative group border border-gray-800 flex items-center justify-center shrink-0">
            {startImageSrc ? (
              <>
                <img src={startImageSrc} alt="Start frame" className="w-full h-full object-contain" />
                <div className="absolute inset-0 bg-black/60 opacity-0 group-hover:opacity-100 transition-opacity flex flex-col items-center justify-center gap-2 z-10">
                  <label className="cursor-pointer flex items-center gap-1 bg-gray-800/90 hover:bg-[#619CD1] text-white text-xs font-bold px-3 py-1.5 rounded-lg transition-colors">
                    <input type="file" accept="image/*" className="hidden" onChange={handleStartImageUpload} />
                    Replace
                  </label>
                  <button onClick={() => onUpdateStartImage(frame.id, null)} className="flex items-center gap-1 bg-gray-800/90 hover:bg-red-600 text-white text-xs font-bold px-3 py-1.5 rounded-lg transition-colors">
                    Remove
                  </button>
                </div>
              </>
            ) : (
              <label className="flex flex-col items-center justify-center text-gray-600 cursor-pointer hover:text-gray-400 transition-colors w-full h-full">
                <input type="file" accept="image/*" className="hidden" onChange={handleStartImageUpload} />
                <svg xmlns="http://www.w3.org/2000/svg" className="h-6 w-6 mb-1" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M4 16l4.586-4.586a2 2 0 012.828 0L16 16m-2-2l1.586-1.586a2 2 0 012.828 0L20 14m-6-6h.01M6 20h12a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 00-2 2v12a2 2 0 002 2z" />
                </svg>
                <span className="text-xs">Upload image</span>
              </label>
            )}
          </div>
        )}

        {/* Section 2: Provider-specific prompt */}
        <div className="flex flex-col flex-1 min-h-[80px]">
          <div className="flex items-center justify-between mb-1">
            <label className="text-[10px] text-gray-500 uppercase font-bold">{promptFieldLabel}</label>
            <div className="flex items-center gap-2">
              {(frame.imageData || selectedImageUrl) && frame.veoPrompt.trim() && (
                <button
                  onClick={async () => { setIsRefiningClip(true); await onRefinePrompt(frame.id); setIsRefiningClip(false); }}
                  disabled={isRefiningClip}
                  className="flex items-center gap-1 text-[10px] text-gray-500 hover:text-[#619CD1] transition-colors disabled:opacity-50"
                >
                  <Sparkles className="h-3 w-3" />
                  {isRefiningClip ? 'Refining...' : 'Refine'}
                </button>
              )}
              {(frame.dialogue || frame.sfx || frame.story) && (
                <button
                  onClick={() => setShowContext((v) => !v)}
                  className="text-[10px] text-gray-500 hover:text-gray-300 transition-colors"
                >
                  {showContext ? 'Hide context' : 'Context'}
                </button>
              )}
            </div>
          </div>
          <textarea
            className="w-full flex-1 min-h-[100px] bg-gray-950 border border-gray-700 rounded p-2 text-xs text-gray-300 focus:outline-none focus:ring-0 resize-vertical"
            value={promptValue}
            onChange={(e) => onUpdatePrompt(frame.id, promptField, e.target.value)}
            placeholder={`${promptFieldLabel}...`}
          />
          {frame.veoPrompt && (
            <p className="text-[9px] text-gray-600 mt-0.5 truncate">Fallback: {frame.veoPrompt.slice(0, 80)}{frame.veoPrompt.length > 80 ? '…' : ''}</p>
          )}
          {showContext && (
            <div className="mt-1.5 bg-gray-950 rounded p-2 border border-gray-700 text-[10px] text-gray-500 space-y-0.5">
              {frame.story && <p><span className="text-gray-400 font-bold">Story:</span> {frame.story}</p>}
              {frame.dialogue && <p><span className="text-gray-400 font-bold">Dialogue:</span> {frame.dialogue}</p>}
              {frame.sfx && <p><span className="text-gray-400 font-bold">SFX:</span> {frame.sfx}</p>}
            </div>
          )}
          {(() => {
            const seedance = detectSeedanceAlert(promptValue);
            if (!seedance) return null;
            const seedanceLabel = seedance === 'ACTION' ? 'ACTION SCENE' : seedance === 'DANCE' ? 'DANCE SCENE' : 'TRANSFORMATION SCENE';
            return (
              <a
                href="https://higgsfield.ai/ai/video"
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center gap-1 mt-1 text-[10px] text-yellow-400 hover:text-yellow-300 font-mono transition-colors"
              >
                ⚔ {seedanceLabel} 감지 — 플랫폼에서 생성 ↗
              </a>
            );
          })()}
        </div>

        {/* Section 3: Video output — shows selected variant */}
        <div className="h-52 bg-black/20 rounded-md flex items-center justify-center relative">
          {isDone ? (
            <div className="relative w-full h-full group">
              <video src={selectedVideoUrl!} controls className="w-full h-full object-contain rounded" poster={startImageSrc || undefined} />
              <div className="absolute top-1 right-1 opacity-0 group-hover:opacity-100 transition-opacity flex gap-1">
                <button
                  onClick={() => onEdit(frame.id, selectedVariant, selectedVideoUrl!)}
                  className="bg-gray-900/80 p-1.5 rounded-full text-white hover:bg-indigo-600"
                  title="Edit with video inpaint"
                >
                  <svg xmlns="http://www.w3.org/2000/svg" className="h-3.5 w-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round">
                    <path d="M11 4H4a2 2 0 00-2 2v14a2 2 0 002 2h14a2 2 0 002-2v-7"/>
                    <path d="M18.5 2.5a2.121 2.121 0 013 3L12 15l-4 1 1-4 9.5-9.5z"/>
                  </svg>
                </button>
                <a
                  href={frame[`s3FileName${selectedVariant}` as keyof WebnovelTrailerFrame] as string
                    ? `/api/video/download?s3FileName=${encodeURIComponent(frame[`s3FileName${selectedVariant}` as keyof WebnovelTrailerFrame] as string)}&downloadFileName=${encodeURIComponent(`clip_${frame.frameNumber}_${selectedVariant}.mp4`)}`
                    : selectedVideoUrl!}
                  download
                  className="bg-gray-900/80 p-1.5 rounded-full text-white hover:bg-[#619CD1] block"
                >
                  <Download className="h-3.5 w-3.5" />
                </a>
              </div>
            </div>
          ) : isProcessing ? (
            <div className="flex flex-col items-center">
              <div className="animate-spin rounded-full h-6 w-6 border-t-2 border-b-2 border-[#619CD1] mb-1"></div>
              <span className="text-xs text-[#619CD1] animate-pulse">{selectedStatus === 'retrying' ? 'Retrying...' : 'Generating...'}</span>
            </div>
          ) : isError ? (
            <div className="text-center px-2">
              <p className="text-red-400 text-xs">{(frame as unknown as Record<string, string>)[`error${selectedVariant}`] || 'Failed'}</p>
              <button onClick={() => onRegenerate(frame.id, selectedVariant)} className="mt-1 text-xs underline text-gray-400 hover:text-white">Retry</button>
            </div>
          ) : (
            <div className="text-center opacity-30">
              <svg xmlns="http://www.w3.org/2000/svg" className="h-8 w-8 mx-auto mb-1 text-gray-400" viewBox="0 0 20 20" fill="currentColor">
                <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zM9.555 7.168A1 1 0 008 8v4a1 1 0 001.555.832l3-2a1 1 0 000-1.664l-3-2z" clipRule="evenodd" />
              </svg>
              <p className="text-xs">Ready ({selectedVariant})</p>
            </div>
          )}
        </div>

        {/* Action */}
        <div className="flex gap-1.5">
          {isProcessing ? (
            <button onClick={() => onCancel(frame.id, selectedVariant)} className="flex-1 text-xs font-bold py-1.5 px-4 rounded bg-red-700 hover:bg-red-600 text-white">Cancel</button>
          ) : (
            <>
              <button
                onClick={() => isDone ? onRegenerate(frame.id, selectedVariant) : onGenerate(frame.id, selectedVariant)}
                disabled={!canGenerate}
                className={`flex-1 text-xs font-bold py-1.5 px-4 rounded transition-colors ${canGenerate ? 'bg-[#619CD1] hover:bg-[#4A84BA] text-white' : 'bg-gray-800 text-gray-500 cursor-not-allowed'}`}
              >
                {isDone ? `Regen ${selectedVariant}` : `Generate ${selectedVariant}`}
              </button>
              <button
                onClick={() => onGenerateAllVariants(frame.id)}
                disabled={!promptValue.trim()}
                title="Generate all 4 variants"
                className={`text-xs font-bold py-1.5 px-2 rounded transition-colors ${promptValue.trim() ? 'bg-gray-700 hover:bg-gray-600 text-white' : 'bg-gray-800 text-gray-600 cursor-not-allowed'}`}
              >
                All
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

// ============================================================
// Main Component
// ============================================================

export default function WebnovelTrailer() {
  const {
    currentProjectId,
    videoApiKey,
    isLoading: isContextLoading,
    getGeneratedPartIndices,
    getStoryPartIndices,
  } = useMithril();
  const { currentProject } = useProject();
  const { toast } = useToast();

  // ── Directing style ──────────────────────────────────────
  const [selectedStyleId, setSelectedStyleId] = useState<string | undefined>(currentProject?.styleId ?? undefined);
  useEffect(() => { setSelectedStyleId(currentProject?.styleId ?? undefined); }, [currentProject?.styleId]);

  const handlePresetSelect = useCallback((styleId: string) => {
    setSelectedStyleId(styleId);
    if (currentProjectId) void updateProject(currentProjectId, { styleId });
  }, [currentProjectId]);

  const handleClearPreset = useCallback(() => {
    setSelectedStyleId(undefined);
    if (currentProjectId) void updateProject(currentProjectId, { styleId: null });
  }, [currentProjectId]);
  const { language, dictionary } = useLanguage();

  // ── Loading ──────────────────────────────────────────────
  const [isLoadingData, setIsLoadingData] = useState(true);
  const [hasLoaded, setHasLoaded] = useState(false);

  // ── Frame state ──────────────────────────────────────────
  const [frames, setFrames] = useState<WebnovelTrailerFrame[]>([]);
  const [selectedPartIndex, setSelectedPartIndex] = useState(0);
  const [showImageUploader, setShowImageUploader] = useState(true);
  const storyboardPartIndices = getGeneratedPartIndices();
  const availablePartIndices = useMemo(() => {
    const storyPartIndices = getStoryPartIndices();
    if (storyPartIndices.length > 0) return storyPartIndices;
    if (storyboardPartIndices.length > 0) return storyboardPartIndices;
    return [0];
  }, [getStoryPartIndices, storyboardPartIndices]);
  const filteredFrames = frames;
  const buildClipId = (frame: WebnovelTrailerFrame) => `${frame.partIndex ?? 0}_${frame.rowIndex}`;

  // ── CSV import state ─────────────────────────────────────
  const [csvStep, setCsvStep] = useState<1 | 2>(1);
  const [headers, setHeaders] = useState<string[]>([]);
  const [csvData, setCsvData] = useState<string[][]>([]);
  const [mapping, setMapping] = useState<WebnovelTrailerColumnMapping>(DEFAULT_WEBNOVEL_MAPPING);

  // ── Inpaint modal ────────────────────────────────────────
  const [inpaintModal, setInpaintModal] = useState<{ frameId: string; variant: 'A' | 'B' | 'C' | 'D'; videoUrl: string } | null>(null);

  // ── Video generation state ───────────────────────────────
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>('16:9');
  const [selectedProvider, setSelectedProvider] = useState(getDefaultProviderId());
  const [isGeneratingAll, setIsGeneratingAll] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [isRefining, setIsRefining] = useState(false);
  const [isLoadingFromStage7, setIsLoadingFromStage7] = useState(false);
  const [refineProgress, setRefineProgress] = useState({ done: 0, total: 0 });

  const shouldStopRef             = useRef(false);
  const isMountedRef              = useRef(true);
  const activeJobsRef             = useRef<Set<string>>(new Set());
  const pendingCancellationsRef   = useRef<Set<string>>(new Set()); // frame IDs cancelled before jobId was known
  const editDebounceRef           = useRef<Map<string, ReturnType<typeof setTimeout>>>(new Map());
  const framesRef                 = useRef<WebnovelTrailerFrame[]>([]); // mirrors `frames` for sync reads inside callbacks
  // Maps jobId → { frameId, variant } so handleClipUpdate can route per-variant jobs
  const variantJobMapRef          = useRef<Map<string, { frameId: string; variant: 'A' | 'B' | 'C' | 'D' }>>(new Map());
  // Keep framesRef current on every render so handleClipUpdate can read the latest
  // frames synchronously without relying on setState updater side-effects.
  framesRef.current = frames;

  useEffect(() => {
    isMountedRef.current = true;
    return () => { isMountedRef.current = false; };
  }, []);

  useEffect(() => {
    setHasLoaded(false);
    setIsLoadingData(true);
    setFrames([]);
    activeJobsRef.current.clear();
    variantJobMapRef.current.clear();
  }, [currentProjectId]);

  useEffect(() => {
    if (availablePartIndices.length === 0) return;
    if (!availablePartIndices.includes(selectedPartIndex)) {
      setSelectedPartIndex(availablePartIndices[availablePartIndices.length - 1]);
    }
  }, [availablePartIndices, selectedPartIndex]);

  // ── Orchestrator hook ────────────────────────────────────
  const handleClipUpdate = useCallback((update: ClipUpdate) => {
    if (!isMountedRef.current) return;
    if (update.sceneIndex !== 0) return;

    // Check if this job belongs to a specific variant
    const variantEntry = variantJobMapRef.current.get(update.jobId);
    const isTerminal = update.status === 'completed' || update.status === 'failed';

    if (variantEntry) {
      // Per-variant job path
      const { frameId, variant } = variantEntry;

      const statusKey = `status${variant}` as keyof WebnovelTrailerFrame;
      const videoUrlKey = `videoUrl${variant}` as keyof WebnovelTrailerFrame;
      const s3FileNameKey = `s3FileName${variant}` as keyof WebnovelTrailerFrame;
      const jobIdKey = `jobId${variant}` as keyof WebnovelTrailerFrame;

      const currentFrames = framesRef.current;
      const syncTarget = currentFrames.find((f) => f.id === frameId) ?? null;

      // Check activeJobsRef BEFORE deleting (terminal jobs are removed below).
      // A job is "active" only if the user explicitly triggered it this session.
      // Historical completed jobs restored from Firestore on load populate
      // variantJobMapRef but are never added to activeJobsRef — so if the
      // orchestrator snapshot replays them, wasActiveJob=false and we skip.
      const wasActiveJob = activeJobsRef.current.has(update.jobId);

      if (isTerminal) {
        activeJobsRef.current.delete(update.jobId);
        variantJobMapRef.current.delete(update.jobId);
      }

      // Guard: if this variant already has a completed video and the job firing
      // this update was never actively tracked, it's a snapshot replay (e.g. the
      // orchestrator re-delivering the original video job after an inpaint edit).
      // Block both the in-memory update and the Firestore write.
      if (syncTarget) {
        const persistedVideoUrl = syncTarget[videoUrlKey] as string | null;
        const isAlreadyCompleted = (syncTarget[statusKey] === 'completed') && !!persistedVideoUrl;
        if (isAlreadyCompleted && !wasActiveJob) {
          return;
        }
      }

      setFrames((prev) => {
        const targetIndex = prev.findIndex((f) => f.id === frameId);
        if (targetIndex === -1) return prev;
        const next = [...prev];
        const target = next[targetIndex];

        next[targetIndex] = {
          ...target,
          [jobIdKey]: update.jobId,
          [statusKey]: update.status === 'completed' ? 'completed'
            : update.status === 'failed' ? 'failed'
              : update.status === 'retrying' ? 'retrying'
                : 'generating',
          [videoUrlKey]: update.videoUrl ?? (target[videoUrlKey] as string | null),
          [s3FileNameKey]: update.s3FileName ?? (target[s3FileNameKey] as string | null),
        } as WebnovelTrailerFrame;
        return next;
      });

      if (update.status === 'completed' && update.videoUrl && currentProjectId && syncTarget) {
        updateWebnovelTrailerClipStatus(currentProjectId, buildClipId(syncTarget), {
          [`videoRef${variant}`]: update.videoUrl,
          [`s3FileName${variant}`]: update.s3FileName ?? undefined,
          [`jobId${variant}`]: update.jobId,
          [`status${variant}`]: 'completed',
        } as Parameters<typeof updateWebnovelTrailerClipStatus>[2]).catch(console.error);
      }
      return;
    }

    // Legacy single-video path (backward compat for jobs not in variantJobMapRef)
    const currentFrames = framesRef.current;
    const byJobIdIndex = currentFrames.findIndex((f) => f.jobId === update.jobId);
    const trackedJob = activeJobsRef.current.has(update.jobId);
    const fallbackIndex = trackedJob
      ? currentFrames.findIndex((f) => f.rowIndex === update.clipIndex)
      : -1;
    const terminalFallbackIndex = isTerminal
      ? currentFrames.findIndex((f) => f.rowIndex === update.clipIndex)
      : -1;
    const syncTargetIndex = byJobIdIndex !== -1
      ? byJobIdIndex
      : (fallbackIndex !== -1 ? fallbackIndex : terminalFallbackIndex);
    const syncTarget = syncTargetIndex !== -1 ? currentFrames[syncTargetIndex] : null;

    setFrames((prev) => {
      const prevByJobId = prev.findIndex((f) => f.jobId === update.jobId);
      const prevTracked = activeJobsRef.current.has(update.jobId);
      const prevFallback = prevTracked
        ? prev.findIndex((f) => f.rowIndex === update.clipIndex)
        : -1;
      const prevTerminalFallback = isTerminal
        ? prev.findIndex((f) => f.rowIndex === update.clipIndex)
        : -1;
      const targetIndex = prevByJobId !== -1
        ? prevByJobId
        : (prevFallback !== -1 ? prevFallback : prevTerminalFallback);

      if (targetIndex === -1) return prev;

      if (isTerminal) activeJobsRef.current.delete(update.jobId);

      const next = [...prev];
      const target = next[targetIndex];
      next[targetIndex] = {
        ...target,
        jobId: update.jobId,
        status: update.status === 'completed' ? 'completed'
          : update.status === 'failed' ? 'failed'
            : update.status === 'retrying' ? 'retrying'
              : 'generating',
        videoUrl: update.videoUrl ?? target.videoUrl,
        s3FileName: update.s3FileName ?? target.s3FileName,
        error: update.error,
        providerId: update.providerId,
      } as WebnovelTrailerFrame;
      return next;
    });

    if (update.status === 'completed' && update.videoUrl && currentProjectId && syncTarget) {
      const savedFrame = {
        ...syncTarget,
        videoUrl: update.videoUrl,
        s3FileName: update.s3FileName ?? syncTarget.s3FileName,
        providerId: update.providerId,
      } as WebnovelTrailerFrame;
      updateWebnovelTrailerClipStatus(currentProjectId, buildClipId(savedFrame), {
        videoRef: update.videoUrl,
        s3FileName: update.s3FileName ?? undefined,
        jobId: update.jobId,
        status: 'completed',
        providerId: update.providerId,
      }).catch(console.error);
    }
  }, [currentProjectId]);

  const { submitJob, cancelJob, pendingUpdates, clearPendingUpdates } =
    useVideoOrchestrator({
      projectId:    currentProjectId,
      enabled:      !!currentProjectId,
      onClipUpdate: handleClipUpdate,
    });

  // ── Apply pending updates once data is loaded ────────────
  useEffect(() => {
    if (isLoadingData || !hasLoaded || pendingUpdates.length === 0) return;
    pendingUpdates.forEach((update) => {
      handleClipUpdate(update);
    });
    clearPendingUpdates();
  }, [isLoadingData, hasLoaded, pendingUpdates, handleClipUpdate, clearPendingUpdates]);

  // ── Load persisted state on mount ────────────────────────
  useEffect(() => {
    if (isContextLoading || !currentProjectId) return;

    let cancelled = false;
    (async () => {
      try {
        const meta = await getWebnovelTrailerMeta(currentProjectId);

        if (cancelled) return;

        if (meta?.aspectRatio) setAspectRatio(meta.aspectRatio);
        if (meta?.providerId) setSelectedProvider(meta.providerId);
      } catch (err) {
        console.error('WebnovelTrailer: failed to load persisted state', err);
      } finally {
        if (!cancelled) {
          setHasLoaded(true);
        }
      }
    })();

    return () => { cancelled = true; };
  }, [currentProjectId, isContextLoading]);

  useEffect(() => {
    if (isContextLoading || !currentProjectId || !hasLoaded) return;

    let cancelled = false;
    setIsLoadingData(true);

    (async () => {
      try {
        activeJobsRef.current.clear();
        const savedClips = await getWebnovelTrailerClipsByPart(currentProjectId, selectedPartIndex);
        if (cancelled) return;

        const restoredFrames: WebnovelTrailerFrame[] = savedClips.map((clip, idx) => ({
          id: `frame-${selectedPartIndex}-${clip.clipIndex}-restored`,
          rowIndex: clip.clipIndex,
          partIndex: selectedPartIndex,
          frameNumber: clip.sceneTitle?.replace('Clip ', '') || String(clip.clipIndex + 1),
          veoPrompt: stripBgmFromPrompt(clip.videoPrompt || ''),
          referenceFilename: '',
          clipLength: clip.length?.replace(/[^0-9]/g, '') || '5',
          videoApi: clip.videoApi ?? undefined,
          imageData: null,
          endFrameData: null,
          imageUrl: clip.imageUrlA ?? clip.imageUrl ?? null,
          videoUrl: clip.videoRef ?? null,
          jobId: clip.jobId ?? null,
          s3FileName: clip.s3FileName ?? null,
          status: (clip.status as WebnovelTrailerFrame['status']) || 'idle',
          error: clip.error,
          providerId: clip.providerId,
          shotGroup: clip.shotGroup ?? (idx + 1),
          sceneIndex: clip.sceneIndex ?? 0,
          clipIndex: clip.clipIndex ?? idx,
          selectedVariant: clip.selectedVariant ?? 'A',
          imageUrlA: clip.imageUrlA ?? clip.imageUrl ?? null,
          imageUrlB: clip.imageUrlB ?? null,
          imageUrlC: clip.imageUrlC ?? null,
          imageUrlD: clip.imageUrlD ?? null,
          videoUrlA: clip.videoRefA ?? null,
          videoUrlB: clip.videoRefB ?? null,
          videoUrlC: clip.videoRefC ?? null,
          videoUrlD: clip.videoRefD ?? null,
          jobIdA: clip.jobIdA ?? null,
          jobIdB: clip.jobIdB ?? null,
          jobIdC: clip.jobIdC ?? null,
          jobIdD: clip.jobIdD ?? null,
          statusA: (clip.statusA as WebnovelTrailerFrame['statusA']) ?? undefined,
          statusB: (clip.statusB as WebnovelTrailerFrame['statusB']) ?? undefined,
          statusC: (clip.statusC as WebnovelTrailerFrame['statusC']) ?? undefined,
          statusD: (clip.statusD as WebnovelTrailerFrame['statusD']) ?? undefined,
          s3FileNameA: clip.s3FileNameA ?? null,
          s3FileNameB: clip.s3FileNameB ?? null,
          s3FileNameC: clip.s3FileNameC ?? null,
          s3FileNameD: clip.s3FileNameD ?? null,
          imagePromptA: clip.imagePromptA ?? undefined,
          imagePromptB: clip.imagePromptB ?? undefined,
          imagePromptC: clip.imagePromptC ?? undefined,
          imagePromptD: clip.imagePromptD ?? undefined,
          videoPromptA: clip.videoPromptA ?? undefined,
          videoPromptB: clip.videoPromptB ?? undefined,
          videoPromptC: clip.videoPromptC ?? undefined,
          videoPromptD: clip.videoPromptD ?? undefined,
          backgroundIdA: clip.backgroundIdA ?? undefined,
          backgroundIdB: clip.backgroundIdB ?? undefined,
          backgroundIdC: clip.backgroundIdC ?? undefined,
          backgroundIdD: clip.backgroundIdD ?? undefined,
          attentionDevice: clip.attentionDevice ?? undefined,
          attentionAction: clip.attentionAction ?? undefined,
          attentionExpression: clip.attentionExpression ?? undefined,
          attentionMood: clip.attentionMood ?? undefined,
          soraPrompt: clip.soraPrompt ?? undefined,
          veoPromptOverride: clip.veoPromptOverride ?? undefined,
          pixaiPrompt: clip.pixaiPrompt ?? undefined,
        }));

        // Attach directionAnalysis from storyboard clips (for on-demand Seedance prompt assembly)
        try {
          const uniqueSceneIndices = [...new Set(savedClips.map((c) => c.sceneIndex ?? 0))];
          const clipsByScene = new Map<number, import('../services/firestore/types').ClipDocument[]>();
          await Promise.all(
            uniqueSceneIndices.map(async (sceneIdx) => {
              const storyboardClips = await getClips(currentProjectId, sceneIdx);
              clipsByScene.set(sceneIdx, storyboardClips);
            })
          );
          restoredFrames.forEach((frame) => {
            const sceneClips = clipsByScene.get(frame.sceneIndex) ?? [];
            const storyboardClip = sceneClips.find((c) => c.clipIndex === frame.clipIndex);
            if (storyboardClip?.directionAnalysis) {
              frame.directionAnalysis = storyboardClip.directionAnalysis;
            }
          });
        } catch {
          // Non-critical: direction analysis enrichment failed; frames still load without it
        }

        // Restore variantJobMapRef from persisted jobIdX fields so stale in-flight
        // variant jobs are correctly routed through the variant path (not the legacy
        // path which only updates the base status field).
        variantJobMapRef.current.clear();
        restoredFrames.forEach((frame) => {
          (['A', 'B', 'C', 'D'] as const).forEach((v) => {
            const jobId = frame[`jobId${v}` as keyof WebnovelTrailerFrame] as string | null;
            if (jobId) {
              variantJobMapRef.current.set(jobId, { frameId: frame.id, variant: v });
            }
          });
        });

        const activeJobs = await getActiveProjectJobs(currentProjectId);
        const frameIndexByRowIndex = new Map<number, number>();
        restoredFrames.forEach((f, idx) => frameIndexByRowIndex.set(f.rowIndex, idx));
        activeJobs.forEach((job) => {
          if (job.type && job.type !== 'video') return;
          if (job.scene_index !== 0) return;
          const frameIdx = frameIndexByRowIndex.get(job.clip_index) ?? -1;
          if (frameIdx === -1) return;
          const existingFrame = restoredFrames[frameIdx];
          const update = mapJobToClipUpdate(job);

          // Guard against stale/colliding active jobs on refresh.
          // Check both the base status and variant-specific statuses.
          const hasPersistedVideo = !!existingFrame.videoUrl;
          const isCompletedClip = existingFrame.status === 'completed' && hasPersistedVideo;
          const isSameJob = !!existingFrame.jobId && existingFrame.jobId === update.jobId;
          if (isCompletedClip && !isSameJob) {
            return;
          }

          // Also skip if the job matches a variant that's already completed
          const matchedVariantEntry = variantJobMapRef.current.get(update.jobId);
          if (matchedVariantEntry) {
            const variantStatusKey = `status${matchedVariantEntry.variant}` as keyof WebnovelTrailerFrame;
            const variantVideoKey = `videoUrl${matchedVariantEntry.variant}` as keyof WebnovelTrailerFrame;
            const isVariantCompleted =
              existingFrame[variantStatusKey] === 'completed' &&
              !!(existingFrame[variantVideoKey] as string | null);
            if (isVariantCompleted) {
              return;
            }
          }

          activeJobsRef.current.add(update.jobId);
          restoredFrames[frameIdx] = {
            ...restoredFrames[frameIdx],
            jobId: update.jobId,
            status: update.status === 'completed' ? 'completed'
              : update.status === 'failed' ? 'failed'
                : 'generating',
          };
        });

        // Cross-episode continuity (#562): 'recap' inserts the predecessor's
        // final clip verbatim as this trailer's opening clip (part 0, row 0),
        // no regeneration. Only applies once — skip if it already has a video.
        if (selectedPartIndex === 0 && currentProject?.continuity === "recap") {
          const openingIdx = restoredFrames.findIndex((f) => f.rowIndex === 0);
          if (openingIdx !== -1 && !restoredFrames[openingIdx].videoUrl) {
            try {
              const finalClip = await resolvePredecessorFinalClip(currentProject);
              if (finalClip?.videoRef) {
                restoredFrames[openingIdx] = {
                  ...restoredFrames[openingIdx],
                  videoUrl: finalClip.videoRef,
                  videoUrlA: finalClip.videoRef,
                  s3FileName: finalClip.s3FileName,
                  s3FileNameA: finalClip.s3FileName,
                  status: "completed",
                  statusA: "completed",
                  providerId: finalClip.providerId,
                };
                await updateWebnovelTrailerClipStatus(currentProjectId, buildClipId(restoredFrames[openingIdx]), {
                  videoRef: finalClip.videoRef,
                  videoRefA: finalClip.videoRef,
                  s3FileName: finalClip.s3FileName,
                  s3FileNameA: finalClip.s3FileName,
                  status: "completed",
                  statusA: "completed",
                  providerId: finalClip.providerId,
                  error: null,
                });
              }
            } catch (err) {
              console.warn("Failed to insert predecessor final clip for recap opening:", err);
            }
          }
        }

        if (!cancelled) {
          setFrames(restoredFrames);
          setShowImageUploader(restoredFrames.length === 0);
        }
      } catch (err) {
        console.error('WebnovelTrailer: failed to load selected part clips', err);
      } finally {
        if (!cancelled) {
          setIsLoadingData(false);
        }
      }
    })();

    return () => { cancelled = true; };
  }, [currentProjectId, isContextLoading, hasLoaded, selectedPartIndex, currentProject]);

  // ── CSV Import handlers ──────────────────────────────────

  // Read a File to text
  const readFileText = (file: File): Promise<string> =>
    new Promise((resolve) => {
      const reader = new FileReader();
      reader.onload = (evt) => resolve(evt.target?.result as string);
      reader.readAsText(file);
    });

  // Initial CSV upload — accepts multiple files, concatenates their data rows
  const handleCsvFileUpload = useCallback(async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || []);
    if (files.length === 0) return;

    const parsed = await Promise.all(files.map(readFileText).map(async (p) => parseCSV(await p)));

    // Use the first file's header row; concatenate data rows from all files
    const firstParsed = parsed[0];
    if (!firstParsed || firstParsed.length < 2) return;

    const headerRow = firstParsed[0];
    const allData = parsed.flatMap((p) => p.slice(1));

    setHeaders(headerRow);
    setCsvData(allData);
    setMapping(autoDetectMapping(headerRow));
    setCsvStep(2);
    e.target.value = '';
  }, []);

  // Append additional CSV(s) to existing frames using the stored mapping
  const handleAppendCsvUpload = useCallback(async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || []);
    if (files.length === 0 || !mapping.veoPrompt) {
      if (!mapping.veoPrompt) {
        toast({ title: 'Import a CSV first', description: 'Set up the column mapping before appending more files.', variant: 'destructive' });
      }
      return;
    }

    const parsed = await Promise.all(files.map(readFileText).map(async (p) => parseCSV(await p)));

    // Concatenate data rows from all files (skip each file's header row)
    const allData = parsed.flatMap((p) => p.slice(1));
    // Use headers from the stored first CSV (mapping is already set)
    const appendedFrames = applyMapping(headers, allData, mapping);

    if (appendedFrames.length === 0) {
      toast({ title: 'No clips found', description: 'The selected CSV(s) produced no valid clips.', variant: 'destructive' });
      e.target.value = '';
      return;
    }

    // Offset row indices so they continue after existing frames
    const offset = frames.length;
    const now = Date.now();
    const offsetFrames = appendedFrames.map((f, i) => ({
      ...f,
      id:       `frame-${offset + i}-${now}`,
      rowIndex: offset + i,
      partIndex: selectedPartIndex,
    }));

    setFrames((prev) => [...prev, ...offsetFrames]);

    // Persist appended clips to Firestore
    if (currentProjectId) {
      try {
        await saveWebnovelTrailerClipsBatch(
          currentProjectId,
          offsetFrames.map((frame) => ({
            clipId: buildClipId(frame),
            input: {
              clipIndex:           frame.rowIndex,
              sceneIndex:          0,
              sceneTitle:          `Clip ${frame.frameNumber}`,
              videoPrompt:         frame.veoPrompt,
              soraPrompt:          frame.soraPrompt ?? null,
              veoPromptOverride:   frame.veoPromptOverride ?? null,
              pixaiPrompt:         frame.pixaiPrompt ?? null,
              length:              `${frame.clipLength || '5'}초`,
              videoApi:            frame.videoApi ?? null,
              partIndex:           frame.partIndex ?? 0,
              shotGroup:           frame.shotGroup,
              imagePromptA:        frame.imagePromptA,
              imagePromptB:        frame.imagePromptB,
              imagePromptC:        frame.imagePromptC,
              imagePromptD:        frame.imagePromptD,
              videoPromptA:        frame.videoPromptA,
              videoPromptB:        frame.videoPromptB,
              videoPromptC:        frame.videoPromptC,
              videoPromptD:        frame.videoPromptD,
              backgroundIdA:       frame.backgroundIdA,
              backgroundIdB:       frame.backgroundIdB,
              backgroundIdC:       frame.backgroundIdC,
              backgroundIdD:       frame.backgroundIdD,
              attentionDevice:     frame.attentionDevice,
              attentionAction:     frame.attentionAction,
              attentionExpression: frame.attentionExpression,
              attentionMood:       frame.attentionMood,
              imageUrl:            null,
            },
          }))
        );
      } catch (err) {
        console.error('WebnovelTrailer: failed to persist appended frames', err);
      }
    }

    toast({
      title: 'Clips appended',
      description: `Added ${offsetFrames.length} clip${offsetFrames.length !== 1 ? 's' : ''} from ${files.length} file${files.length !== 1 ? 's' : ''}.`,
    });
    e.target.value = '';
  }, [frames, headers, mapping, currentProjectId, toast, selectedPartIndex]);

  const handleConfirmMapping = useCallback(async () => {
    const hasPrompt =
      mapping.veoPrompt ||
      mapping.videoPromptA ||
      mapping.videoPromptB ||
      mapping.videoPromptC ||
      mapping.videoPromptD ||
      mapping.imagePromptA ||
      mapping.imagePromptB ||
      mapping.imagePromptC ||
      mapping.imagePromptD;
    if (!hasPrompt) {
      toast({
        title: 'Missing required column',
        description: 'Please map at least a Video Prompt (generic or variant) or one of the Image Prompt columns.',
        variant: 'destructive',
      });
      return;
    }

    const newFrames = applyMapping(headers, csvData, mapping).map((f) => ({
      ...f,
      partIndex: selectedPartIndex,
    }));
    if (newFrames.length === 0) {
      toast({
        title: 'No clips found',
        description: 'CSV produced no valid clips. Check that your prompt column has content.',
        variant: 'destructive',
      });
      return;
    }

    setFrames(newFrames);
    setShowImageUploader(true);

    // Persist all frames to Firestore
    if (currentProjectId) {
      try {
        await saveWebnovelTrailerMeta(currentProjectId, aspectRatio, selectedProvider);
        await saveWebnovelTrailerClipsBatch(
          currentProjectId,
          newFrames.map((frame) => ({
            clipId: buildClipId(frame),
            input: {
              clipIndex:           frame.rowIndex,
              sceneIndex:          0,
              sceneTitle:          `Clip ${frame.frameNumber}`,
              videoPrompt:         frame.veoPrompt,
              soraPrompt:          frame.soraPrompt ?? null,
              veoPromptOverride:   frame.veoPromptOverride ?? null,
              pixaiPrompt:         frame.pixaiPrompt ?? null,
              length:              `${frame.clipLength || '5'}초`,
              videoApi:            frame.videoApi ?? null,
              partIndex:           frame.partIndex ?? 0,
              shotGroup:           frame.shotGroup,
              imagePromptA:        frame.imagePromptA,
              imagePromptB:        frame.imagePromptB,
              imagePromptC:        frame.imagePromptC,
              imagePromptD:        frame.imagePromptD,
              videoPromptA:        frame.videoPromptA,
              videoPromptB:        frame.videoPromptB,
              videoPromptC:        frame.videoPromptC,
              videoPromptD:        frame.videoPromptD,
              backgroundIdA:       frame.backgroundIdA,
              backgroundIdB:       frame.backgroundIdB,
              backgroundIdC:       frame.backgroundIdC,
              backgroundIdD:       frame.backgroundIdD,
              attentionDevice:     frame.attentionDevice,
              attentionAction:     frame.attentionAction,
              attentionExpression: frame.attentionExpression,
              attentionMood:       frame.attentionMood,
              imageUrl:            null,
            },
          }))
        );
      } catch (err) {
        console.error('WebnovelTrailer: failed to persist frames', err);
      }
    }
  }, [mapping, headers, csvData, toast, currentProjectId, aspectRatio, selectedProvider, selectedPartIndex]);

  // ── Bulk image upload — sequential assignment ────────────
  const handleBulkImagesUploaded = useCallback(
    async (e: React.ChangeEvent<HTMLInputElement>) => {
      if (!e.target.files || e.target.files.length === 0) return;

      const sorted = Array.from(e.target.files).sort((a, b) =>
        a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' })
      );

      // Read all files to base64
      const dataUrls = await Promise.all(
        sorted.map(
          (file) =>
            new Promise<string>((resolve) => {
              const reader = new FileReader();
              reader.onload = (evt) => resolve(evt.target?.result as string);
              reader.readAsDataURL(file);
            })
        )
      );

      // Assign sequentially: dataUrls[i] → frames[i]
      setFrames((prev) =>
        prev.map((f, i) => ({
          ...f,
          imageData: dataUrls[i] ?? null,
          imageUrl:  dataUrls[i] ? null : f.imageUrl,  // clear old S3 url if replacing
        }))
      );

      e.target.value = '';

      if (!currentProjectId) return;

      // Upload each image to S3 in background and swap base64 for CDN URL
      const uploadable = sorted.slice(0, frames.length);
      await Promise.all(
        uploadable.map(async (_, i) => {
          const frame = frames[i];
          if (!frame) return;
          const data = dataUrls[i];
          if (!data) return;

          const clipId = buildClipId(frame);
          try {
            const rawBase64 = data.split(',')[1];
            const base64 = await compressBase64Image(rawBase64, 1500, 0.8);
            const response = await fetch('/api/mithril/s3/image', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                projectId:      currentProjectId,
                imageType:      'csv-frame',
                csvFrameIndex:  frame.rowIndex,
                base64,
                mimeType:       'image/jpeg',
              }),
            });
            const result: { success: boolean; url?: string } = await response.json();
            if (result.success && result.url) {
              const displayUrl = `${result.url}?t=${Date.now()}`;
              setFrames((prev) =>
                prev.map((f) => (f.id === frame.id ? { ...f, imageData: null, imageUrl: displayUrl } : f))
              );
              await updateWebnovelTrailerClipStatus(currentProjectId, clipId, { imageUrl: displayUrl });
            }
          } catch (err) {
            console.error(`WebnovelTrailer: failed to upload image for clip ${frame.rowIndex}`, err);
          }
        })
      );
    },
    [frames, currentProjectId]
  );

  const handleBulkImagesUploadedByFilename = useCallback(
    async (e: React.ChangeEvent<HTMLInputElement>) => {
      if (!e.target.files || e.target.files.length === 0) return;

      const sorted = Array.from(e.target.files).sort((a, b) =>
        a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' })
      );

      const frameBySequence = new Map<string, WebnovelTrailerFrame>();
      frames.forEach((frame) => {
        const normalized = normalizeSequenceNumber(frame.shotGroup || (frame.rowIndex + 1));
        if (normalized) frameBySequence.set(normalized, frame);
      });

      const matchedUploads = new Map<string, { frame: WebnovelTrailerFrame; variant: VariantKey; file: File }>();
      let invalidNameCount = 0;
      let unmatchedFrameCount = 0;
      let duplicateCount = 0;

      sorted.forEach((file) => {
        const parsed = parseBulkVariantFilename(file.name);
        if (!parsed) {
          invalidNameCount += 1;
          return;
        }

        const frame = frameBySequence.get(parsed.sequenceNumber);
        if (!frame) {
          unmatchedFrameCount += 1;
          return;
        }

        const uploadKey = `${frame.id}_${parsed.variant}`;
        if (matchedUploads.has(uploadKey)) duplicateCount += 1;
        matchedUploads.set(uploadKey, { frame, variant: parsed.variant, file });
      });

      const uploads = Array.from(matchedUploads.values());
      if (uploads.length === 0) {
        e.target.value = '';
        toast({
          title: 'No matching images found',
          description: 'Use filenames like frame1_A, frame1_B, frame2_C to map images to clip variants.',
          variant: 'destructive',
        });
        return;
      }

      const dataUrls = await Promise.all(
        uploads.map(
          ({ file }) =>
            new Promise<string>((resolve) => {
              const reader = new FileReader();
              reader.onload = (evt) => resolve(evt.target?.result as string);
              reader.readAsDataURL(file);
            })
        )
      );

      setFrames((prev) =>
        prev.map((frame) => {
          let nextFrame = frame;

          uploads.forEach((upload, index) => {
            if (upload.frame.id !== frame.id) return;
            const imageUrlKey = `imageUrl${upload.variant}` as 'imageUrlA' | 'imageUrlB' | 'imageUrlC' | 'imageUrlD';
            nextFrame = {
              ...nextFrame,
              [imageUrlKey]: dataUrls[index],
              imageUrl: (nextFrame.selectedVariant ?? 'A') === upload.variant ? dataUrls[index] : nextFrame.imageUrl,
              imageData: null,
            };
          });

          return nextFrame;
        })
      );

      e.target.value = '';

      if (!currentProjectId) {
        toast({
          title: 'Images assigned locally',
          description: `Matched ${uploads.length} file${uploads.length !== 1 ? 's' : ''} by filename.`,
        });
        return;
      }

      await Promise.all(
        uploads.map(async ({ frame, variant }, index) => {
          const data = dataUrls[index];
          const clipId = buildClipId(frame);
          const imageUrlKey = `imageUrl${variant}` as 'imageUrlA' | 'imageUrlB' | 'imageUrlC' | 'imageUrlD';

          try {
            const rawBase64 = data.split(',')[1];
            const base64 = await compressBase64Image(rawBase64, 1500, 0.8);
            const response = await fetch('/api/mithril/s3/image', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                projectId: currentProjectId,
                imageType: 'csv-frame',
                csvFrameIndex: frame.rowIndex,
                csvVariant: variant,
                base64,
                mimeType: 'image/jpeg',
              }),
            });
            const result: { success: boolean; url?: string } = await response.json();
            if (result.success && result.url) {
              const displayUrl = `${result.url}?t=${Date.now()}`;
              setFrames((prev) =>
                prev.map((f) => {
                  if (f.id !== frame.id) return f;
                  return {
                    ...f,
                    [imageUrlKey]: displayUrl,
                    imageUrl: (f.selectedVariant ?? 'A') === variant ? displayUrl : f.imageUrl,
                  };
                })
              );
              await updateWebnovelTrailerClipStatus(currentProjectId, clipId, { [imageUrlKey]: displayUrl });
            }
          } catch (err) {
            console.error(`WebnovelTrailer: failed to upload variant ${variant} image for clip ${frame.rowIndex}`, err);
          }
        })
      );

      const summaryParts = [`Matched ${uploads.length} file${uploads.length !== 1 ? 's' : ''}`];
      if (invalidNameCount > 0) summaryParts.push(`${invalidNameCount} invalid name${invalidNameCount !== 1 ? 's' : ''}`);
      if (unmatchedFrameCount > 0) summaryParts.push(`${unmatchedFrameCount} unmatched frame${unmatchedFrameCount !== 1 ? 's' : ''}`);
      if (duplicateCount > 0) summaryParts.push(`${duplicateCount} duplicate${duplicateCount !== 1 ? 's were' : ' was'} overwritten`);

      toast({
        title: 'Images uploaded',
        description: summaryParts.join(' • '),
      });
    },
    [frames, currentProjectId, toast]
  );

  // ── Frame updaters ───────────────────────────────────────
  const debounceSaveClip = useCallback((frame: WebnovelTrailerFrame, updates: Parameters<typeof updateWebnovelTrailerClipStatus>[2]) => {
    if (!currentProjectId) return;
    const key = frame.id;
    const existing = editDebounceRef.current.get(key);
    if (existing) clearTimeout(existing);
    const timer = setTimeout(() => {
      editDebounceRef.current.delete(key);
      updateWebnovelTrailerClipStatus(currentProjectId, buildClipId(frame), updates).catch(console.error);
    }, 800);
    editDebounceRef.current.set(key, timer);
  }, [currentProjectId]);

  const updatePrompt = useCallback((id: string, field: PromptField, value: string) => {
    setFrames((prev) => {
      const updated = prev.map((f) => (f.id === id ? { ...f, [field]: value } : f));
      const frame = updated.find((f) => f.id === id);
      if (frame) {
        const firestoreField =
          field === 'soraPrompt' ? { soraPrompt: value } :
          field === 'veoPromptOverride' ? { veoPromptOverride: value } :
          field === 'pixaiPrompt' ? { pixaiPrompt: value } :
          field === 'videoPromptA' ? { videoPromptA: value } :
          field === 'videoPromptB' ? { videoPromptB: value } :
          field === 'videoPromptC' ? { videoPromptC: value } :
          field === 'videoPromptD' ? { videoPromptD: value } :
          { videoPrompt: value };
        debounceSaveClip(frame, firestoreField);
      }
      return updated;
    });
  }, [debounceSaveClip]);

  const handleInpaintComplete = useCallback(async (editedVideoUrl: string, editedS3FileName?: string | null) => {
    if (!inpaintModal) return;
    const { frameId, variant } = inpaintModal;
    const videoUrlKey = `videoUrl${variant}` as keyof WebnovelTrailerFrame;
    const s3FileNameKey = `s3FileName${variant}` as keyof WebnovelTrailerFrame;
    const statusKey = `status${variant}` as keyof WebnovelTrailerFrame;
    const nextS3FileName = editedS3FileName ?? null;

    const frame = framesRef.current.find((f) => f.id === frameId);

    setFrames((prev) => prev.map((f) => f.id === frameId ? {
      ...f,
      videoUrl: editedVideoUrl,
      s3FileName: nextS3FileName,
      status: 'completed',
      selectedVariant: variant,
      [videoUrlKey]: editedVideoUrl,
      [s3FileNameKey]: nextS3FileName,
      [statusKey]: 'completed',
    } as WebnovelTrailerFrame : f));

    if (frame && currentProjectId) {
      await updateWebnovelTrailerClipStatus(currentProjectId, buildClipId(frame), {
        videoRef: editedVideoUrl,
        s3FileName: nextS3FileName,
        status: 'completed',
        selectedVariant: variant,
        [`videoRef${variant}`]: editedVideoUrl,
        [`s3FileName${variant}`]: nextS3FileName,
        [`status${variant}`]: 'completed',
      } as Parameters<typeof updateWebnovelTrailerClipStatus>[2]);
    }
    setInpaintModal(null);
    toast({
      title: 'Edit applied',
      description: 'The edited video was saved to this clip.',
    });
  }, [currentProjectId, inpaintModal, toast]);

  const selectVariant = useCallback((id: string, variant: 'A' | 'B' | 'C' | 'D') => {
    setFrames((prev) => prev.map((f) => {
      if (f.id !== id) return f;
      const url = { A: f.imageUrlA, B: f.imageUrlB, C: f.imageUrlC, D: f.imageUrlD }[variant] ?? f.imageUrl;
      return { ...f, selectedVariant: variant, imageUrl: url };
    }));
    const frame = framesRef.current.find((f) => f.id === id);
    if (frame && currentProjectId) {
      updateWebnovelTrailerClipStatus(currentProjectId, buildClipId(frame), { selectedVariant: variant }).catch(console.error);
    }
  }, [currentProjectId]);

  const groupedFrames = useMemo(() => {
    const groups: Record<number, WebnovelTrailerFrame[]> = {};
    filteredFrames.forEach((f) => {
      const g = f.shotGroup || 0;
      if (!groups[g]) groups[g] = [];
      groups[g].push(f);
    });
    return Object.entries(groups).sort((a, b) => Number(a[0]) - Number(b[0]));
  }, [filteredFrames]);

  // ── Refine prompts (vision-based) ──────────────────────
  const handleRefinePrompts = useCallback(async () => {
    const eligible = filteredFrames.filter((f) => (f.imageData || getSelectedImageUrl(f)) && f.veoPrompt.trim());
    if (eligible.length === 0) {
      toast({ title: "No clips with both image and prompt to refine", variant: "destructive" });
      return;
    }

    setIsRefining(true);
    setRefineProgress({ done: 0, total: eligible.length });

    let refinedCount = 0;
    const BATCH_SIZE = 10;

    try {
      for (let i = 0; i < eligible.length; i += BATCH_SIZE) {
        const batch = eligible.slice(i, i + BATCH_SIZE);
        const payload = batch.map((f) => ({
          clipId: f.id,
          imageUrl: (getSelectedImageUrl(f) || f.imageUrl)!,
          currentPrompt: f.veoPrompt,
        }));

        const res = await fetch("/api/webnovel-trailer/refine-prompts", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ clips: payload }),
        });

        if (!res.ok) {
          const err = await res.json().catch(() => ({ error: "Unknown error" }));
          throw new Error(err.error || `HTTP ${res.status}`);
        }

        const { results } = await res.json();

        for (const result of results) {
          if (result.action === "refined") {
            updatePrompt(result.clipId, 'veoPrompt', result.refinedPrompt);
            refinedCount++;
          }
        }

        setRefineProgress({ done: Math.min(i + BATCH_SIZE, eligible.length), total: eligible.length });
      }

      toast({ title: `Refined ${refinedCount} of ${eligible.length} prompts` });
    } catch (err: any) {
      console.error("[refine-prompts]", err);
      toast({ title: `Refinement error: ${err.message}`, variant: "destructive" });
    } finally {
      setIsRefining(false);
    }
  }, [filteredFrames, updatePrompt, toast]);

  const handleRefineClip = useCallback(async (id: string) => {
    const frame = frames.find((f) => f.id === id);
    if (!frame || (!getSelectedImageUrl(frame) && !frame.imageData) || !frame.veoPrompt.trim()) return;

    try {
      const clipPayload: Record<string, string> = {
        clipId: id,
        currentPrompt: frame.veoPrompt,
      };
      const effectiveImageUrl = getSelectedImageUrl(frame) || frame.imageUrl;
      if (effectiveImageUrl) {
        clipPayload.imageUrl = effectiveImageUrl;
      } else {
        clipPayload.imageBase64 = frame.imageData!;
      }

      const res = await fetch("/api/webnovel-trailer/refine-prompts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ clips: [clipPayload] }),
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({ error: "Unknown error" }));
        throw new Error(err.error || `HTTP ${res.status}`);
      }

      const { results } = await res.json();
      const result = results?.[0];
      if (result?.action === "refined") {
        updatePrompt(id, 'veoPrompt', result.refinedPrompt);
        toast({ title: "Prompt refined" });
      } else {
        toast({ title: "Prompt already matches image — no change needed" });
      }
    } catch (err: any) {
      console.error("[refine-clip]", err);
      toast({ title: `Refinement error: ${err.message}`, variant: "destructive" });
    }
  }, [frames, updatePrompt, toast]);

  const updateStartImage = useCallback(async (id: string, data: string | null) => {
    const frame = frames.find((f) => f.id === id);
    if (!frame) return;

    const clipId = buildClipId(frame);

    if (data === null) {
      setFrames((prev) =>
        prev.map((f) => (f.id === id ? { ...f, imageData: null, imageUrl: null } : f))
      );
      if (currentProjectId) {
        await updateWebnovelTrailerClipStatus(currentProjectId, clipId, { imageUrl: null }).catch(console.error);
      }
      return;
    }

    setFrames((prev) =>
      prev.map((f) => (f.id === id ? { ...f, imageData: data, imageUrl: null } : f))
    );

    if (!currentProjectId) return;

    try {
      const rawBase64 = data.split(',')[1];
      const base64 = await compressBase64Image(rawBase64, 1500, 0.8);

      const response = await fetch('/api/mithril/s3/image', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId:     currentProjectId,
          imageType:     'csv-frame',
          csvFrameIndex: frame.rowIndex,
          base64,
          mimeType:      'image/jpeg',
        }),
      });
      const result: { success: boolean; url?: string } = await response.json();

      if (result.success && result.url) {
        const displayUrl = `${result.url}?t=${Date.now()}`;
        setFrames((prev) =>
          prev.map((f) =>
            f.id === id ? { ...f, imageData: null, imageUrl: displayUrl } : f
          )
        );
        await updateWebnovelTrailerClipStatus(currentProjectId, clipId, { imageUrl: displayUrl });
      }
    } catch (err) {
      console.error('WebnovelTrailer: failed to upload start image', err);
      toast({
        title: 'Upload failed',
        description: 'Could not save the start image.',
        variant: 'destructive',
      });
    }
  }, [frames, currentProjectId, toast]);

  const updateVariantImage = useCallback(async (id: string, variant: 'A' | 'B' | 'C' | 'D', data: string | null) => {
    const frame = frames.find((f) => f.id === id);
    if (!frame) return;

    const clipId = buildClipId(frame);
    const imageUrlKey = `imageUrl${variant}` as 'imageUrlA' | 'imageUrlB' | 'imageUrlC' | 'imageUrlD';

    if (data === null) {
      setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, [imageUrlKey]: null } : f)));
      if (currentProjectId) {
        await updateWebnovelTrailerClipStatus(currentProjectId, clipId, { [imageUrlKey]: null }).catch(console.error);
      }
      return;
    }

    if (!currentProjectId) return;

    try {
      const rawBase64 = data.split(',')[1];
      const base64 = await compressBase64Image(rawBase64, 1500, 0.8);

      const response = await fetch('/api/mithril/s3/image', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId:     currentProjectId,
          imageType:     'csv-frame',
          csvFrameIndex: frame.rowIndex,
          csvVariant:    variant,
          base64,
          mimeType:      'image/jpeg',
        }),
      });
      const result: { success: boolean; url?: string } = await response.json();

      if (result.success && result.url) {
        const displayUrl = `${result.url}?t=${Date.now()}`;
        setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, [imageUrlKey]: displayUrl } : f)));
        await updateWebnovelTrailerClipStatus(currentProjectId, clipId, { [imageUrlKey]: displayUrl });
      }
    } catch (err) {
      console.error(`WebnovelTrailer: failed to upload variant ${variant} image`, err);
      toast({
        title: 'Upload failed',
        description: `Could not save variant ${variant} image.`,
        variant: 'destructive',
      });
    }
  }, [frames, currentProjectId, toast]);

  const updateDuration = useCallback((id: string, duration: string) => {
    setFrames((prev) => {
      const updated = prev.map((f) => (f.id === id ? { ...f, clipLength: duration } : f));
      const frame = updated.find((f) => f.id === id);
      if (frame) debounceSaveClip(frame, { length: `${duration}초` });
      return updated;
    });
  }, [debounceSaveClip]);

  const updateVideoApi = useCallback((id: string, videoApi: string) => {
    setFrames((prev) => {
      const updated = prev.map((f) => (f.id === id ? { ...f, videoApi: videoApi || undefined } : f));
      const frame = updated.find((f) => f.id === id);
      if (frame) debounceSaveClip(frame, { videoApi: videoApi || null });
      return updated;
    });
  }, [debounceSaveClip]);

  // ── Video generation ─────────────────────────────────────
  const generateFrame = useCallback(
    async (frameId: string, variant: 'A' | 'B' | 'C' | 'D') => {
      if (!currentProjectId) return;

      const frame = frames.find((f) => f.id === frameId);
      if (!frame) return;

      const statusKey = `status${variant}` as keyof WebnovelTrailerFrame;
      const jobIdKey = `jobId${variant}` as keyof WebnovelTrailerFrame;

      setFrames((prev) =>
        prev.map((f) =>
          f.id === frameId ? { ...f, [statusKey]: 'generating', [jobIdKey]: null } : f
        )
      );

      try {
        const effectiveProvider = frame.videoApi || selectedProvider;
        const constraints = getProviderConstraints(effectiveProvider);
        const validDurations = constraints?.durations || [4, 8];
        const parsed = parseInt(frame.clipLength || '5', 10);
        const duration = validDurations.reduce((prev, curr) =>
          Math.abs(curr - parsed) < Math.abs(prev - parsed) ? curr : prev
        );

        // Use the specific variant's image URL
        const variantImageUrl = frame[`imageUrl${variant}` as keyof WebnovelTrailerFrame] as string | null;
        let resolvedStartImageUrl: string | undefined = variantImageUrl || undefined;

        // Fallback to imageData (legacy path) if this is variant A and no specific URL
        if (!resolvedStartImageUrl && variant === 'A' && frame.imageData) {
          const rawBase64 = frame.imageData.split(',')[1];
          const base64 = await compressBase64Image(rawBase64, 1500, 0.8);
          const res = await fetch('/api/mithril/s3/image', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              projectId:     currentProjectId,
              imageType:     'csv-frame',
              csvFrameIndex: frame.rowIndex,
              csvVariant:    variant,
              base64,
              mimeType:      'image/jpeg',
            }),
          });
          const result: { success: boolean; url?: string } = await res.json();
          if (result.success && result.url) {
            resolvedStartImageUrl = result.url;
            setFrames((prev) => prev.map((f) => (f.id === frameId ? { ...f, imageData: null, imageUrlA: result.url! } : f)));
          } else {
            throw new Error('Failed to upload start image to storage');
          }
        }

        if (!resolvedStartImageUrl) {
          throw new Error(`No image for variant ${variant}. Please upload an image before generating.`);
        }

        const basePrompt = getEffectivePromptValue(frame, effectiveProvider, variant);
        const movementTokens = selectedStyleId
          ? resolveStyle(selectedStyleId, { projectFormat: aspectRatio === '9:16' ? 'portrait' : 'landscape' }).movementTokens
          : [];
        const prompt = movementTokens.length > 0
          ? `${movementTokens.join("; ")}. ${basePrompt}`
          : basePrompt;

        const response = await submitJob({
          projectId:   currentProjectId,
          sceneIndex:  0,
          clipIndex:   frame.rowIndex,
          providerId:  effectiveProvider as 'sora' | 'veo3' | 'seedance' | 'grok_i2v' | 'grok_imagine_i2v' | 'wan_i2v' | 'wan22_i2v',
          prompt,
          imageUrl:    resolvedStartImageUrl,
          duration,
          aspectRatio,
          apiKey:      videoApiKey || undefined,
        });

        // If the user cancelled while submitJob was in-flight, cancel immediately and bail out
        const cancelKey = `${frameId}_${variant}`;
        if (pendingCancellationsRef.current.has(cancelKey)) {
          pendingCancellationsRef.current.delete(cancelKey);
          cancelJob({ jobId: response.jobId }).catch(console.error);
          return;
        }

        activeJobsRef.current.add(response.jobId);
        variantJobMapRef.current.set(response.jobId, { frameId, variant });

        setFrames((prev) =>
          prev.map((f) => (f.id === frameId ? { ...f, [jobIdKey]: response.jobId } : f))
        );

        const clipId = buildClipId(frame);
        await updateWebnovelTrailerClipStatus(currentProjectId, clipId, {
          [`jobId${variant}`]: response.jobId,
          [`status${variant}`]: 'generating',
        } as Parameters<typeof updateWebnovelTrailerClipStatus>[2]);
      } catch (err) {
        if (!isMountedRef.current) return;
        const errorMessage = err instanceof Error ? err.message : 'Unknown error';
        setFrames((prev) =>
          prev.map((f) => (f.id === frameId ? { ...f, [statusKey]: 'failed' } : f))
        );
        if (!shouldStopRef.current) {
          toast({
            title: phrase(dictionary, 'sora_toast_error', language) || 'Error',
            description: errorMessage,
            variant: 'destructive',
          });
        }
      }
    },
    [frames, currentProjectId, selectedProvider, aspectRatio, videoApiKey, submitJob, cancelJob, toast, dictionary, language, selectedStyleId]
  );

  const regenerateFrame = useCallback(
    async (frameId: string, variant: 'A' | 'B' | 'C' | 'D') => {
      const statusKey = `status${variant}` as keyof WebnovelTrailerFrame;
      const videoUrlKey = `videoUrl${variant}` as keyof WebnovelTrailerFrame;
      const jobIdKey = `jobId${variant}` as keyof WebnovelTrailerFrame;
      const s3FileNameKey = `s3FileName${variant}` as keyof WebnovelTrailerFrame;
      setFrames((prev) =>
        prev.map((f) =>
          f.id === frameId
            ? { ...f, [statusKey]: 'idle', [videoUrlKey]: null, [jobIdKey]: null, [s3FileNameKey]: null }
            : f
        )
      );
      await generateFrame(frameId, variant);
    },
    [generateFrame]
  );

  const handleGenerateAll = useCallback(async () => {
    shouldStopRef.current = false;
    setIsGeneratingAll(true);

    for (const frame of filteredFrames) {
      if (shouldStopRef.current || !isMountedRef.current) break;
      const selectedVariant = frame.selectedVariant ?? 'A';
      const vStatus = getVariantStatus(frame, selectedVariant);
      if (vStatus === 'completed') continue;
      if (!frame[`imageUrl${selectedVariant}` as keyof WebnovelTrailerFrame] && !frame.imageData) continue;

      await generateFrame(frame.id, selectedVariant);
      await new Promise((res) => setTimeout(res, 200));
    }

    if (isMountedRef.current) setIsGeneratingAll(false);
  }, [filteredFrames, generateFrame]);

  const handleCancelClip = useCallback(async (id: string, variant: 'A' | 'B' | 'C' | 'D') => {
    const frame = frames.find((f) => f.id === id);
    const jobIdKey = `jobId${variant}` as keyof WebnovelTrailerFrame;
    const statusKey = `status${variant}` as keyof WebnovelTrailerFrame;
    const existingJobId = frame?.[jobIdKey] as string | null | undefined;

    setFrames((prev) =>
      prev.map((f) => (f.id === id ? { ...f, [statusKey]: 'idle', [jobIdKey]: null } : f))
    );

    if (existingJobId) {
      cancelJob({ jobId: existingJobId }).catch(console.error);
      activeJobsRef.current.delete(existingJobId);
      variantJobMapRef.current.delete(existingJobId);
    } else {
      pendingCancellationsRef.current.add(`${id}_${variant}`);
    }
  }, [frames, cancelJob]);

  const generateAllVariants = useCallback(async (frameId: string) => {
    for (const variant of ['A', 'B', 'C', 'D'] as const) {
      if (shouldStopRef.current || !isMountedRef.current) break;
      const frame = framesRef.current.find((f) => f.id === frameId);
      if (!frame) break;
      const variantImageUrl = frame[`imageUrl${variant}` as keyof WebnovelTrailerFrame] as string | null;
      if (!variantImageUrl) continue; // skip variants with no image
      const vStatus = getVariantStatus(frame, variant);
      if (vStatus === 'completed') continue; // skip already done
      await generateFrame(frameId, variant);
      await new Promise((res) => setTimeout(res, 200));
    }
  }, [generateFrame]);

  const deleteFrame = useCallback((id: string) => {
    setFrames((prev) => {
      const frame = prev.find((f) => f.id === id);
      if (frame?.jobId) {
        activeJobsRef.current.delete(frame.jobId);
        cancelJob({ jobId: frame.jobId }).catch(console.error);
      }
      if (currentProjectId && frame) {
        deleteWebnovelTrailerClip(currentProjectId, buildClipId(frame)).catch(console.error);
      }
      return prev.filter((f) => f.id !== id);
    });
  }, [cancelJob, currentProjectId]);

  const handleAddFrame = useCallback(async () => {
    if (!currentProjectId) return;
    const newRowIndex = frames.length;
    const newFrame: WebnovelTrailerFrame = {
      id: `frame-${newRowIndex}-${Date.now()}`,
      rowIndex: newRowIndex,
      partIndex: selectedPartIndex,
      frameNumber: String(newRowIndex + 1),
      veoPrompt: '',
      referenceFilename: '',
      dialogue: undefined,
      sfx: undefined,
      clipLength: '5',
      videoApi: undefined,
      imageData: null,
      endFrameData: null,
      imageUrl: null,
      videoUrl: null,
      jobId: null,
      s3FileName: null,
      status: 'idle',
      shotGroup: newRowIndex + 1,
      sceneIndex: 0,
      clipIndex: newRowIndex,
      selectedVariant: 'A',
      imageUrlA: null,
      imageUrlB: null,
      imageUrlC: null,
      imageUrlD: null,
      videoPromptA: '',
      videoPromptB: '',
      videoPromptC: '',
      videoPromptD: '',
    };
    setFrames((prev) => [...prev, newFrame]);
    toast({ title: `Clip #${newFrame.frameNumber} added`, variant: 'success' });
    try {
      await saveWebnovelTrailerClip(currentProjectId, `${selectedPartIndex}_${newRowIndex}`, {
        clipIndex: newRowIndex,
        sceneIndex: 0,
        sceneTitle: `Clip ${newFrame.frameNumber}`,
        videoPrompt: '',
        length: '5초',
        videoApi: null,
        partIndex: selectedPartIndex,
        imageUrl: null,
      });
    } catch (err) {
      console.error('WebnovelTrailer: failed to persist new frame', err);
    }
  }, [currentProjectId, frames.length, toast, selectedPartIndex]);

  const handleStop = useCallback(() => {
    shouldStopRef.current = true;
    setIsGeneratingAll(false);

    activeJobsRef.current.forEach((jobId) => {
      cancelJob({ jobId }).catch(console.error);
    });
    activeJobsRef.current.clear();

    setFrames((prev) =>
      prev.map((f) =>
        f.status === 'pending' || f.status === 'generating'
          ? { ...f, status: 'idle', jobId: null }
          : f
      )
    );
  }, [cancelJob]);

  const handleSave = useCallback(async () => {
    if (!currentProjectId) return;
    setIsSaving(true);
    try {
      await saveWebnovelTrailerMeta(currentProjectId, aspectRatio, selectedProvider);
      toast({
        title: phrase(dictionary, 'sora_saved', language) || 'Saved',
        variant: 'default',
      });
    } catch (err) {
      toast({
        title: 'Save failed',
        description: err instanceof Error ? err.message : 'Unknown error',
        variant: 'destructive',
      });
    } finally {
      setIsSaving(false);
    }
  }, [currentProjectId, aspectRatio, selectedProvider, toast, dictionary, language]);

  const handleClear = useCallback(async () => {
    if (!currentProjectId) return;
    if (!confirm(`Clear clips and video data for Part ${selectedPartIndex + 1}?`)) return;
    try {
      await clearWebnovelTrailerPart(currentProjectId, selectedPartIndex);
    } catch {
      // ignore
    }
    setFrames([]);
    setCsvStep(1);
    setHeaders([]);
    setCsvData([]);
    setMapping(DEFAULT_WEBNOVEL_MAPPING);
    setShowImageUploader(true);
    activeJobsRef.current.clear();
  }, [currentProjectId, selectedPartIndex]);

  // ── ZIP download ────────────────────────────────────────
  const [isDownloadingZip, setIsDownloadingZip] = useState(false);

  const handleDownloadAll = useCallback(async () => {
    const completedFrames = filteredFrames.filter((f) => f.status === 'completed' && f.s3FileName);

    if (completedFrames.length === 0) {
      toast({
        title: phrase(dictionary, 'sora_toast_error', language) || 'Error',
        description: phrase(dictionary, 'sora_toast_no_videos', language) || 'No completed videos to download.',
        variant: 'destructive',
      });
      return;
    }

    setIsDownloadingZip(true);

    try {
      const response = await fetch('/api/video/zip', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          clips: completedFrames.map((f) => ({
            s3FileName:       f.s3FileName,
            sceneIndex:       0,
            clipIndex:        f.rowIndex,
            downloadFileName: `clip_${f.frameNumber}.mp4`,
          })),
          zipFileName: `webnovel_trailer_${Date.now()}.zip`,
        }),
      });

      if (!response.ok) throw new Error('Failed to create ZIP');

      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `webnovel_trailer_${Date.now()}.zip`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);

      toast({
        title: phrase(dictionary, 'sora_toast_success', language) || 'Success',
        description: phrase(dictionary, 'sora_toast_zip_downloaded', language) || 'ZIP downloaded successfully.',
      });
    } catch (error) {
      console.error('ZIP download error:', error);
      toast({
        title: phrase(dictionary, 'sora_toast_error', language) || 'Error',
        description: phrase(dictionary, 'sora_toast_zip_failed', language) || 'Failed to download ZIP.',
        variant: 'destructive',
      });
    } finally {
      setIsDownloadingZip(false);
    }
  }, [filteredFrames, toast, dictionary, language]);

  // ── Project export/import ───────────────────────────────
  const handleExportProject = useCallback(() => {
    if (frames.length === 0) return;

    const projectData = {
      name:       `webnovel_trailer_${Date.now()}`,
      aspectRatio,
      providerId: selectedProvider,
      frames: frames.map((f) => ({
        partIndex:  f.partIndex ?? 0,
        frameNumber: f.frameNumber,
        veoPrompt:   f.veoPrompt,
        videoPromptA: f.videoPromptA,
        videoPromptB: f.videoPromptB,
        videoPromptC: f.videoPromptC,
        videoPromptD: f.videoPromptD,
        dialogue:    f.dialogue,
        sfx:         f.sfx,
        clipLength:  f.clipLength,
        videoApi:    f.videoApi,
        imageUrl:    f.imageUrl,
        videoUrl:    f.videoUrl,
        s3FileName:  f.s3FileName,
        status:      f.status,
        providerId:  f.providerId,
      })),
    };

    const blob = new Blob([JSON.stringify(projectData, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `webnovel_trailer_project_${Date.now()}.json`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);

    toast({
      title: phrase(dictionary, 'sora_toast_success', language) || 'Success',
      description: 'Project exported successfully.',
    });
  }, [frames, aspectRatio, selectedProvider, toast, dictionary, language]);

  const handleImportProject = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (evt) => {
      try {
        const data = JSON.parse(evt.target?.result as string);
        if (!data.frames || !Array.isArray(data.frames)) {
          toast({
            title: 'Invalid project file',
            description: 'The file does not contain valid frame data.',
            variant: 'destructive',
          });
          return;
        }

        if (data.aspectRatio) setAspectRatio(data.aspectRatio);
        if (data.providerId)  setSelectedProvider(data.providerId);

        const now = Date.now();
        const importedFrames: WebnovelTrailerFrame[] = data.frames.map((f: Record<string, string | undefined>, i: number) => ({
          id:                `frame-${i}-${now}`,
          rowIndex:          i,
          partIndex:         selectedPartIndex,
          frameNumber:       f.frameNumber || String(i + 1),
          veoPrompt:         f.veoPrompt || '',
          videoPromptA:      f.videoPromptA,
          videoPromptB:      f.videoPromptB,
          videoPromptC:      f.videoPromptC,
          videoPromptD:      f.videoPromptD,
          referenceFilename: '',
          dialogue:          f.dialogue,
          sfx:               f.sfx,
          clipLength:        f.clipLength,
          videoApi:          f.videoApi,
          imageData:         null,
          endFrameData:      null,
          imageUrl:          f.imageUrl || null,
          videoUrl:          f.videoUrl || null,
          jobId:             null,
          s3FileName:        f.s3FileName || null,
          status:            (f.status as WebnovelTrailerFrame['status']) || 'idle',
          providerId:        f.providerId,
          shotGroup:         i + 1,
          sceneIndex:        0,
          clipIndex:         i,
          selectedVariant:   'A',
          imageUrlA:         f.imageUrl || null,
          imageUrlB:         null,
          imageUrlC:         null,
          imageUrlD:         null,
        }));

        setFrames(importedFrames);
        setShowImageUploader(true);

        toast({
          title: phrase(dictionary, 'sora_toast_success', language) || 'Success',
          description: `Imported ${importedFrames.length} clips.`,
        });
      } catch {
        toast({
          title: 'Import failed',
          description: 'Could not parse the project file.',
          variant: 'destructive',
        });
      }
    };
    reader.readAsText(file);
    e.target.value = '';
  }, [toast, dictionary, language, selectedPartIndex]);

  // ── Load images from Stage 7 (ImageGenerator) ───────────
  const handleLoadFromStage7 = useCallback(async () => {
    if (!currentProjectId || frames.length === 0) return;
    setIsLoadingFromStage7(true);
    try {
      const imageGenFrames = await getImageGenFrames(currentProjectId);

      // Keep only frames that have an image
      const withImage = imageGenFrames.filter((f) => f.imageRef && (f.partIndex ?? 0) === selectedPartIndex);

      if (withImage.length === 0) {
        toast({ title: 'No images found', description: 'Stage 7 has no generated images yet.', variant: 'destructive' });
        return;
      }

      // Build map: sceneIndex_clipIndex → { A?: url, B?: url, C?: url, D?: url }
      const variantMap = new Map<string, { A?: string; B?: string; C?: string; D?: string }>();
      for (const igFrame of withImage) {
        const key = `${igFrame.sceneIndex}_${igFrame.clipIndex}`;
        const variant = igFrame.frameLabel?.slice(-1).toUpperCase() as 'A' | 'B' | 'C' | 'D' | undefined;
        if (!variant || !['A', 'B', 'C', 'D'].includes(variant)) continue;
        const url = igFrame.editedImageRef || igFrame.imageRef;
        if (!url) continue;
        const existing = variantMap.get(key) ?? {};
        existing[variant] = url;
        variantMap.set(key, existing);
      }

      const updates: Array<{ id: string; rowIndex: number; variants: { A?: string; B?: string; C?: string; D?: string } }> = [];
      for (const frame of filteredFrames) {
        const key = `${frame.sceneIndex}_${frame.clipIndex}`;
        const variants = variantMap.get(key);
        if (variants && (variants.A || variants.B || variants.C || variants.D)) {
          updates.push({ id: frame.id, rowIndex: frame.rowIndex, variants });
        }
      }

      if (updates.length === 0) {
        toast({ title: 'No matching images', description: 'Stage 7 images did not match any clip by scene/clip index.', variant: 'destructive' });
        return;
      }

      setFrames((prev) =>
        prev.map((f) => {
          const update = updates.find((u) => u.id === f.id);
          if (!update) return f;
          const { A, B, C, D } = update.variants;
          const selectedUrl = { A, B, C, D }[f.selectedVariant ?? 'A'] ?? A ?? null;
          return {
            ...f,
            imageUrlA: A ?? f.imageUrlA,
            imageUrlB: B ?? f.imageUrlB,
            imageUrlC: C ?? f.imageUrlC,
            imageUrlD: D ?? f.imageUrlD,
            imageUrl: selectedUrl,
            imageData: null,
          };
        })
      );

      await Promise.all(
        updates.map(({ rowIndex, variants }) =>
          updateWebnovelTrailerClipStatus(currentProjectId, `${selectedPartIndex}_${rowIndex}`, {
            imageUrlA: variants.A ?? undefined,
            imageUrlB: variants.B ?? undefined,
            imageUrlC: variants.C ?? undefined,
            imageUrlD: variants.D ?? undefined,
          })
        )
      );

      toast({
        title: 'Images loaded',
        description: `Loaded ${updates.length} clip${updates.length !== 1 ? 's' : ''} with image variants from Stage 7.`,
      });
    } catch (err) {
      console.error('Failed to load from Stage 7:', err);
      toast({ title: 'Failed to load images', description: 'Check console for details.', variant: 'destructive' });
    } finally {
      setIsLoadingFromStage7(false);
    }
  }, [currentProjectId, frames, toast, filteredFrames, selectedPartIndex]);

  // ── Derived values ───────────────────────────────────────
  const imagesAssignedCount = filteredFrames.filter((f) => f.imageData || getSelectedImageUrl(f)).length;
  const completedCount      = filteredFrames.filter((f) => f.status === 'completed').length;

  // ── Loading state ────────────────────────────────────────
  if (isLoadingData) {
    return <Loader message="Loading..." />;
  }

  // ============================================================
  // Render
  // ============================================================
  return (
    <div className="space-y-6 pb-12">
      {/* Part selector - mirrors BgSheetGenerator behavior */}
      {availablePartIndices.length > 1 && (
        <div className="mb-4 p-1 rounded-lg flex gap-1 flex-wrap">
          {availablePartIndices.map((partIdx) => (
            <button
              key={partIdx}
              onClick={() => setSelectedPartIndex(partIdx)}
              className={`px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                selectedPartIndex === partIdx
                  ? "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
                  : "text-gray-400 hover:text-[#E8E8E8]"
              }`}
            >
              Part {partIdx + 1}
            </button>
          ))}
        </div>
      )}

      {/* ── Section 1: CSV Import (shown when no frames) ── */}
      {frames.length === 0 && (
        <div className="bg-gray-900 p-6 rounded-xl border border-gray-700 shadow-lg">
          <h2 className="text-xl font-bold mb-4 text-white flex items-center gap-2">
            <span className="bg-[#619CD1] text-xs px-2 py-1 rounded-full">Step 1</span>
            Import Script (CSV)
          </h2>

          {csvStep === 1 && (
            <div className="space-y-4">
              <div className="border-2 border-dashed border-gray-600 rounded-lg p-12 text-center hover:border-[#619CD1] transition-colors bg-gray-950/50">
                <input
                  type="file"
                  accept=".csv"
                  multiple
                  onChange={handleCsvFileUpload}
                  className="hidden"
                  id="wt-csv-upload"
                />
                <label htmlFor="wt-csv-upload" className="cursor-pointer flex flex-col items-center">
                  <svg xmlns="http://www.w3.org/2000/svg" className="h-12 w-12 text-gray-400 mb-2" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 17v-2m3 2v-4m3 4v-6m2 10H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                  </svg>
                  <span className="text-gray-300 font-medium">Click to upload CSV Script(s)</span>
                  <span className="text-gray-500 text-sm mt-1">Multiple files supported — rows are concatenated. Supports Video Prompt and Video Prompt A/B/C/D.</span>
                </label>
              </div>

              <div className="flex items-center gap-4">
                <div className="flex-1 h-px bg-gray-700" />
                <span className="text-xs text-gray-500 uppercase font-bold">or</span>
                <div className="flex-1 h-px bg-gray-700" />
              </div>

              <div className="text-center">
                <input
                  type="file"
                  accept=".json"
                  onChange={handleImportProject}
                  className="hidden"
                  id="wt-json-import"
                />
                <label
                  htmlFor="wt-json-import"
                  className="inline-flex items-center gap-2 cursor-pointer px-4 py-2 bg-gray-800 hover:bg-gray-700 text-gray-300 rounded-lg transition-colors text-sm font-medium"
                >
                  <Upload className="h-4 w-4" />
                  Import from Project JSON
                </label>
              </div>
            </div>
          )}

          {csvStep === 2 && (
            <div className="space-y-4">
              <p className="text-gray-400 text-sm">
                Map your CSV columns. Supports both generic and per-variant video prompts.
              </p>

              {/* Required fields */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mb-2">
                <div>
                  <label className="block text-xs font-semibold text-[#619CD1] uppercase tracking-wider mb-2">
                    Video Prompt *
                  </label>
                  <select
                    className="w-full bg-gray-950 border border-gray-700 rounded-md px-3 py-2 text-white focus:outline-none focus:ring-0"
                    value={mapping.veoPrompt}
                    onChange={(e) => setMapping({ ...mapping, veoPrompt: e.target.value })}
                  >
                    <option value="">-- Select Column --</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                  <span className="text-[10px] text-gray-500 ml-1">Default: Col AF</span>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-gray-400 uppercase tracking-wider mb-2">
                    Frame Number (Optional)
                  </label>
                  <select
                    className="w-full bg-gray-950 border border-gray-700 rounded-md px-3 py-2 text-white focus:outline-none focus:ring-0"
                    value={mapping.frameNumber}
                    onChange={(e) => setMapping({ ...mapping, frameNumber: e.target.value })}
                  >
                    <option value="">-- Auto (row index) --</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                  <span className="text-[10px] text-gray-500 ml-1">Default: Col B</span>
                </div>
              </div>

              <div className="h-px bg-gray-700 w-full my-4"></div>

              {/* Optional fields */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                <div>
                  <label className="block text-xs font-semibold text-gray-400 uppercase tracking-wider mb-2">
                    Dialogue (Optional)
                  </label>
                  <select
                    className="w-full bg-gray-950 border border-gray-700 rounded-md px-3 py-2 text-white focus:outline-none focus:ring-0"
                    value={mapping.dialogue}
                    onChange={(e) => setMapping({ ...mapping, dialogue: e.target.value })}
                  >
                    <option value="">-- None --</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                  <span className="text-[10px] text-gray-500 ml-1">Default: Col L</span>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-gray-400 uppercase tracking-wider mb-2">
                    Sound Effect (Optional)
                  </label>
                  <select
                    className="w-full bg-gray-950 border border-gray-700 rounded-md px-3 py-2 text-white focus:outline-none focus:ring-0"
                    value={mapping.sfx}
                    onChange={(e) => setMapping({ ...mapping, sfx: e.target.value })}
                  >
                    <option value="">-- None --</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                  <span className="text-[10px] text-gray-500 ml-1">Default: Col N</span>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-gray-400 uppercase tracking-wider mb-2">
                    Clip Length (Optional)
                  </label>
                  <select
                    className="w-full bg-gray-950 border border-gray-700 rounded-md px-3 py-2 text-white focus:outline-none focus:ring-0"
                    value={mapping.clipLength}
                    onChange={(e) => setMapping({ ...mapping, clipLength: e.target.value })}
                  >
                    <option value="">-- None --</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                  <span className="text-[10px] text-gray-500 ml-1">Default: Col C</span>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-gray-400 uppercase tracking-wider mb-2">
                    Video API (Optional)
                  </label>
                  <select
                    className="w-full bg-gray-950 border border-gray-700 rounded-md px-3 py-2 text-white focus:outline-none focus:ring-0"
                    value={mapping.videoApi}
                    onChange={(e) => setMapping({ ...mapping, videoApi: e.target.value })}
                  >
                    <option value="">-- None --</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                </div>

              </div>

              <div className="h-px bg-gray-700 w-full my-4"></div>
              <p className="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-3">Image Variants (Optional)</p>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-2">
                {(['A', 'B', 'C', 'D'] as const).map((v) => (
                  <div key={v}>
                    <label className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">Image Prompt {v}</label>
                    <select
                      className="w-full bg-gray-950 border border-gray-700 rounded-md px-2 py-1.5 text-white text-sm focus:outline-none focus:ring-0"
                      value={mapping[`imagePrompt${v}` as keyof WebnovelTrailerColumnMapping]}
                      onChange={(e) => setMapping({ ...mapping, [`imagePrompt${v}`]: e.target.value })}
                    >
                      <option value="">-- None --</option>
                      {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                    </select>
                  </div>
                ))}
              </div>

              <div className="h-px bg-gray-700 w-full my-4"></div>
              <p className="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-3">Video Prompt Variants (Optional)</p>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-2">
                {(['A', 'B', 'C', 'D'] as const).map((v) => (
                  <div key={`video-${v}`}>
                    <label className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">Video Prompt {v}</label>
                    <select
                      className="w-full bg-gray-950 border border-gray-700 rounded-md px-2 py-1.5 text-white text-sm focus:outline-none focus:ring-0"
                      value={mapping[`videoPrompt${v}` as keyof WebnovelTrailerColumnMapping]}
                      onChange={(e) => setMapping({ ...mapping, [`videoPrompt${v}`]: e.target.value })}
                    >
                      <option value="">-- None --</option>
                      {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                    </select>
                  </div>
                ))}
              </div>

              <div className="h-px bg-gray-700 w-full my-4"></div>
              <p className="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-3">Provider-Specific Prompts (Optional)</p>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 mb-2">
                <div>
                  <label className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">Sora Prompt</label>
                  <select className="w-full bg-gray-950 border border-gray-700 rounded-md px-2 py-1.5 text-white text-sm focus:outline-none focus:ring-0" value={mapping.soraPrompt} onChange={(e) => setMapping({ ...mapping, soraPrompt: e.target.value })}>
                    <option value="">-- None --</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">Veo Prompt</label>
                  <select className="w-full bg-gray-950 border border-gray-700 rounded-md px-2 py-1.5 text-white text-sm focus:outline-none focus:ring-0" value={mapping.veoPromptCol} onChange={(e) => setMapping({ ...mapping, veoPromptCol: e.target.value })}>
                    <option value="">-- None --</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">PixAI Prompt</label>
                  <select className="w-full bg-gray-950 border border-gray-700 rounded-md px-2 py-1.5 text-white text-sm focus:outline-none focus:ring-0" value={mapping.pixaiPrompt} onChange={(e) => setMapping({ ...mapping, pixaiPrompt: e.target.value })}>
                    <option value="">-- None --</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                </div>
              </div>

              <div className="flex justify-between pt-6">
                <button
                  onClick={() => setCsvStep(1)}
                  className="text-gray-400 hover:text-white text-sm underline"
                >
                  ← Back
                </button>
                <button
                  onClick={handleConfirmMapping}
                  className="bg-[#619CD1] hover:bg-[#4A84BA] text-white font-bold py-2 px-6 rounded-lg shadow-lg transform transition hover:-translate-y-0.5"
                >
                  Create Storyboard
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ── Section 2: Bulk Image Upload ── */}
      {frames.length > 0 && showImageUploader && (
        <div className="bg-gray-900 p-6 rounded-xl border border-gray-700 shadow-lg">
          <div className="flex justify-between items-center mb-4">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="bg-[#619CD1] text-xs px-2 py-1 rounded-full">Step 2</span>
              Upload Images
            </h2>
            <span
              className={`text-sm font-medium ${
                imagesAssignedCount === frames.length ? 'text-green-400' : 'text-yellow-400'
              }`}
            >
              {imagesAssignedCount} / {frames.length} assigned
            </span>
          </div>

          <div className="border-2 border-dashed border-gray-600 rounded-lg p-8 text-center bg-gray-950/30 hover:bg-gray-950/60 transition-colors">
            <input
              type="file"
              accept="image/*"
              multiple
              onChange={handleBulkImagesUploadedByFilename}
              className="hidden"
              id="wt-bulk-image-upload"
            />
            <label htmlFor="wt-bulk-image-upload" className="cursor-pointer flex flex-col items-center">
              <div className="bg-gray-800 p-3 rounded-full mb-3">
                <svg xmlns="http://www.w3.org/2000/svg" className="h-6 w-6 text-gray-300" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12" />
                </svg>
              </div>
              <span className="text-gray-300 font-medium">Click to upload named variant images</span>
              <span className="text-gray-500 text-sm mt-1">
                Images are sorted by filename and assigned sequentially — first image → first clip
              </span>
              <span className="text-[#619CD1] text-xs mt-2">
                Recommended format: frame1_A, frame1_B, frame2_C
              </span>
            </label>
          </div>

        </div>
      )}

      {/* ── Section 3: Storyboard Grid ── */}
      {frames.length > 0 && (
        <div>
          {/* Header row */}
          <div className="flex justify-between items-end mb-6">
            <div>
              <h2 className="text-2xl font-bold text-white mb-1">Storyboard</h2>
              <div className="flex items-center gap-2 flex-wrap">
                <p className="text-gray-400 text-sm">
                  {filteredFrames.length} clips • {imagesAssignedCount} images ready
                  {completedCount > 0 && ` • ${completedCount}/${filteredFrames.length} completed`}
                </p>
                <button
                  onClick={() => setShowImageUploader((v) => !v)}
                  className="text-xs text-[#619CD1] hover:text-[#4A84BA] underline ml-2"
                >
                  {showImageUploader ? 'Hide Upload' : 'Upload More Images'}
                </button>
              </div>
            </div>

            <div className="flex items-center gap-2 flex-wrap justify-end">
              {/* Directing style preset */}
              <select
                value={selectedStyleId ?? ''}
                onChange={(e) => e.target.value ? handlePresetSelect(e.target.value) : handleClearPreset()}
                className="bg-gray-800 text-xs text-gray-300 border border-gray-600 rounded-lg px-2.5 py-1.5 focus:outline-none focus:ring-0 focus:border-purple-400"
              >
                <option value="">Style: None</option>
                {ALL_STYLE_IDS.map((id) => {
                  const entry = getStyleEntry(id);
                  if (!entry) return null;
                  return (
                    <option key={id} value={id}>
                      {entry.preset.displayName} / {phrase(dictionary, entry.card.titleKey, language) || entry.card.filmTitle}
                    </option>
                  );
                })}
              </select>

              {/* Aspect ratio toggle */}
              <div className="bg-gray-800 rounded-lg p-1 flex text-xs font-bold">
                {ASPECT_RATIOS.map((ar) => (
                  <button
                    key={ar.value}
                    onClick={() => setAspectRatio(ar.value as AspectRatio)}
                    className={`px-3 py-1 rounded ${
                      aspectRatio === ar.value
                        ? 'bg-gray-600 text-white'
                        : 'text-gray-400 hover:text-white'
                    }`}
                  >
                    {ar.value}
                  </button>
                ))}
              </div>

              {/* Action buttons */}
              <button
                onClick={handleLoadFromStage7}
                disabled={isLoadingFromStage7}
                className="flex items-center gap-1 py-1.5 px-3 rounded-lg text-sm font-medium border border-[#619CD1]/40 bg-[#619CD1]/10 hover:bg-[#619CD1]/20 text-[#619CD1] transition-colors disabled:opacity-50"
                title="Load generated images from Stage 7 (ImageGenerator)"
              >
                <Download className="h-4 w-4" />
                {isLoadingFromStage7 ? 'Loading...' : 'Import from Image Generator'}
              </button>

              <button
                onClick={handleRefinePrompts}
                disabled={isRefining || filteredFrames.filter((f) => (getSelectedImageUrl(f) || f.imageData) && f.veoPrompt.trim()).length === 0}
                className="flex items-center gap-1 py-1.5 px-3 rounded-lg text-sm font-medium bg-gray-700 hover:bg-gray-600 text-white transition-colors disabled:opacity-50"
                title="Refine prompts to match reference images"
              >
                <Sparkles className="h-4 w-4" />
                {isRefining
                  ? `Refining ${refineProgress.done}/${refineProgress.total}...`
                  : 'Refine Prompts'}
              </button>

              <button
                onClick={handleSave}
                disabled={isSaving}
                className="flex items-center gap-1 py-1.5 px-3 rounded-lg text-sm font-medium bg-gray-700 hover:bg-gray-600 text-white transition-colors"
              >
                <Save className="h-4 w-4" />
                {isSaving
                  ? (phrase(dictionary, 'sora_saving', language) || 'Saving...')
                  : (phrase(dictionary, 'sora_save', language) || 'Save')}
              </button>

              {completedCount > 0 && (
                <button
                  onClick={handleDownloadAll}
                  disabled={isDownloadingZip}
                  className="flex items-center gap-1 py-1.5 px-3 rounded-lg text-sm font-medium bg-gray-700 hover:bg-gray-600 text-white transition-colors disabled:opacity-50"
                  title="Download all videos as ZIP"
                >
                  {isDownloadingZip ? (
                    <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                  ) : (
                    <Download className="h-4 w-4" />
                  )}
                  {isDownloadingZip ? 'Downloading...' : 'ZIP'}
                </button>
              )}

              <button
                onClick={handleExportProject}
                disabled={frames.length === 0}
                className="flex items-center gap-1 py-1.5 px-3 rounded-lg text-sm font-medium bg-gray-700 hover:bg-gray-600 text-white transition-colors disabled:opacity-50"
                title="Export project as JSON"
              >
                <FileDown className="h-4 w-4" />
                Export
              </button>

              <button
                onClick={handleClear}
                className="flex items-center gap-1 py-1.5 px-3 rounded-lg text-sm font-medium bg-gray-700 hover:bg-red-700 text-white transition-colors"
                title="Clear all clips and start over"
              >
                <Trash2 className="h-4 w-4" />
              </button>

              <button
                onClick={handleAddFrame}
                disabled={!currentProjectId}
                className="flex items-center gap-1 py-1.5 px-3 rounded-lg text-sm font-medium bg-gray-700 hover:bg-gray-600 text-white transition-colors disabled:opacity-50"
                title="Add a blank clip"
              >
                <Plus className="h-4 w-4" />
                Add Clip
              </button>

              {isGeneratingAll ? (
                <button
                  onClick={handleStop}
                  className="flex items-center gap-2 py-2 px-5 rounded-lg font-bold bg-red-600 hover:bg-red-500 text-white transition-all"
                >
                  <StopCircle className="h-5 w-5" />
                  {phrase(dictionary, 'sora_stop', language) || 'Stop'}
                </button>
              ) : (
                imagesAssignedCount > 0 && (
                  <button
                    onClick={handleGenerateAll}
                    className="flex items-center gap-2 py-2 px-5 rounded-lg font-bold bg-[#619CD1] hover:bg-[#4A84BA] text-white shadow-xl transform transition hover:-translate-y-0.5"
                  >
                    <Sparkles className="h-5 w-5" />
                    {phrase(dictionary, 'sora_generate_all', language) || 'Generate All'}
                  </button>
                )
              )}
            </div>
          </div>

          {/* Progress bar */}
          {isGeneratingAll && filteredFrames.length > 0 && (
            <div className="w-full bg-gray-800 rounded-full h-2 mb-4">
              <div
                className="bg-[#619CD1] h-2 rounded-full transition-all duration-300"
                style={{ width: `${(completedCount / filteredFrames.length) * 100}%` }}
              />
            </div>
          )}

          {/* Append more CSV(s) */}
          <div className="bg-gray-900/60 border border-gray-700 border-dashed rounded-xl p-4 flex items-center gap-4 mb-2">
            <div className="shrink-0 bg-gray-800 p-2 rounded-lg">
              <svg xmlns="http://www.w3.org/2000/svg" className="h-5 w-5 text-gray-400" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 4v16m8-8H4" />
              </svg>
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium text-gray-300">Append more clips</p>
              <p className="text-xs text-gray-500">Import additional CSV file(s) — clips are added after the existing {filteredFrames.length} (selected part)</p>
            </div>
            <input
              type="file"
              accept=".csv"
              multiple
              onChange={handleAppendCsvUpload}
              className="hidden"
              id="wt-append-csv"
            />
            <label
              htmlFor="wt-append-csv"
              className="shrink-0 cursor-pointer px-4 py-1.5 bg-gray-700 hover:bg-gray-600 text-white text-sm font-medium rounded-lg transition-colors"
            >
              + Import CSV
            </label>
          </div>

          {/* Clip cards — grouped by shotGroup */}
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
            {/* ── Video Inpaint Modal ── */}
            {inpaintModal && (
              <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4">
                <div className="relative bg-[#0a0a0a] rounded-xl border border-white/10 w-full max-w-2xl max-h-[90vh] overflow-y-auto">
                  <div className="flex items-center justify-between px-6 pt-5 pb-2">
                    <h2 className="text-sm font-semibold text-white">
                      Edit Video — Clip #{frames.find(f => f.id === inpaintModal.frameId)?.frameNumber ?? '?'} {inpaintModal.variant}
                    </h2>
                    <button
                      onClick={() => setInpaintModal(null)}
                      className="text-white/40 hover:text-white text-lg leading-none"
                    >
                      ✕
                    </button>
                  </div>
                  <div className="mx-6 mb-3 flex items-center gap-2 rounded-md border border-yellow-500/30 bg-yellow-500/10 px-3 py-2 text-xs text-yellow-400">
                    <svg xmlns="http://www.w3.org/2000/svg" className="h-3.5 w-3.5 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round">
                      <path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>
                    </svg>
                    Video inpainting currently only supports <strong>8-second clips</strong>. Clips of other lengths may be rejected.
                  </div>
                  <VideoInpaintEditor
                    projectId={currentProjectId ?? ""}
                    initialVideoUrl={inpaintModal.videoUrl}
                    onComplete={handleInpaintComplete}
                  />
                </div>
              </div>
            )}

            {groupedFrames.map(([groupId, groupClips], shotIdx) => (
              <div key={groupId} className={`p-5 rounded-2xl border-l-4 ${getShotColor(shotIdx)} shadow-xl relative`}>
                <div className="absolute -top-3 left-6 px-3 py-1 bg-gray-900 text-gray-400 text-[10px] font-black rounded-full border border-gray-700 tracking-widest uppercase">
                  Sequence {groupId}
                </div>
                <div className="grid grid-cols-1 gap-4 mt-3">
                  {groupClips.map((frame) => (
                    <TrailerClipCard
                      key={frame.id}
                      frame={frame}
                      globalProvider={selectedProvider}
                      onGenerate={generateFrame}
                      onRegenerate={regenerateFrame}
                      onCancel={handleCancelClip}
                      onGenerateAllVariants={generateAllVariants}
                      onDelete={deleteFrame}
                      onUpdatePrompt={updatePrompt}
                      onUpdateStartImage={updateStartImage}
                      onUpdateVariantImage={updateVariantImage}
                      onUpdateDuration={updateDuration}
                      onUpdateVideoApi={updateVideoApi}
                      onRefinePrompt={handleRefineClip}
                      onSelectVariant={selectVariant}
                      onEdit={(frameId, variant, videoUrl) => setInpaintModal({ frameId, variant, videoUrl })}
                    />
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

