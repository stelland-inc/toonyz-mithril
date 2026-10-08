"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { useMithril } from "../../MithrilContext";
import { useToast } from "@/hooks/use-toast";
import { useProject } from "@/contexts/ProjectContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { phrase } from "@/utils/phrases";
import { Sparkles, StopCircle, Save, Trash2, Download, Upload, FileDown, Plus } from "lucide-react";
import { getProviderConstraints, getDefaultProviderId, getProviderOptions } from "../../VideoGenerator/providers";
import { detectSeedanceAlert } from "../../VideoGenerator/apiSelector";
import { compressBase64Image } from "../ImageToScriptWriter/utils/imageCompression";
import { ASPECT_RATIOS } from "../../VideoGenerator/types";
import type { AspectRatio } from "../../VideoGenerator/providers/types";
import { resolveStyle, getStyleEntry, ALL_STYLE_IDS } from "@/lib/ai/directing-style";
import { updateProject } from "../../services/firestore/projects";
import {
  getCsvVideoMeta,
  getCsvVideoClips,
  saveCsvVideoMeta,
  saveCsvVideoClip,
  updateCsvVideoClipStatus,
  clearCsvVideo,
  mapJobToClipUpdate,
  getActiveProjectJobs,
  resolvePredecessorFinalClip,
} from "../../services/firestore";
import { useVideoOrchestrator, type ClipUpdate } from "../../VideoGenerator/useVideoOrchestrator";
import type { CsvFrame, CsvColumnMapping } from "./types";
import { parseCSV, autoDetectMapping, applyMapping } from "./utils/csvHelpers";
import { Button } from "@/components/shadcnUI/Button";
import { Textarea } from "@/components/shadcnUI/Textarea";

// ============================================================
// Constants
// ============================================================

const CSV_VIDEO_STAGE = 5;

const DEFAULT_MAPPING: CsvColumnMapping = {
  frameNumber: '',
  veoPrompt: '',
  referenceFilename: '',
  dialogue: '',
  sfx: '',
  clipLength: '',
  videoApi: '',
};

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
// StoryboardItemCard — mirrors StoryboardItem.tsx from reference
// ============================================================

interface StoryboardItemCardProps {
  frame: CsvFrame;
  globalProvider: string;
  onGenerate: (id: string) => void;
  onRegenerate: (id: string) => void;
  onCancel: (id: string) => void;
  onDelete: (id: string) => void;
  onUpdatePrompt: (id: string, prompt: string) => void;
  onUpdateStartImage: (id: string, data: string | null) => void;
  onUpdateEndFrame: (id: string, data: string | null) => void;
  onUpdateDuration: (id: string, duration: string) => void;
  onUpdateVideoApi: (id: string, videoApi: string) => void;
}

function StoryboardItemCard({
  frame,
  globalProvider,
  onGenerate,
  onRegenerate,
  onCancel,
  onDelete,
  onUpdatePrompt,
  onUpdateStartImage,
  onUpdateEndFrame,
  onUpdateDuration,
  onUpdateVideoApi,
}: StoryboardItemCardProps) {
  const { language, dictionary, t } = useLanguage();

  const canGenerate = !!(frame.imageData || frame.imageUrl) && !!frame.veoPrompt;
  const isProcessing =
    frame.status === 'pending' || frame.status === 'generating' || frame.status === 'retrying';
  const isDone = frame.status === 'completed' && !!frame.videoUrl;
  const isError = frame.status === 'failed';

  const currentDuration = frame.clipLength
    ? frame.clipLength.replace(/[^0-9.]/g, '')
    : '5';

  const handleStartImageUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (evt) => {
      onUpdateStartImage(frame.id, evt.target?.result as string);
    };
    reader.readAsDataURL(file);
    e.target.value = '';
  };

  const handleEndFrameUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (evt) => {
      const result = evt.target?.result as string;
      onUpdateEndFrame(frame.id, result);
    };
    reader.readAsDataURL(file);
  };

  const startImageSrc = frame.imageData || frame.imageUrl;

  return (
    <div className="bg-gray-900 rounded-lg border border-gray-700 overflow-hidden flex flex-col shadow-md hover:shadow-xl transition-all duration-300">
      {/* Header */}
      <div className="bg-gray-950 px-4 py-2 border-b border-gray-800 flex justify-between items-center">
        <div className="flex items-center gap-4">
          <span className="font-mono text-sm text-[#619CD1] font-bold">#{frame.frameNumber}</span>
          <span
            className="text-xs text-gray-500 truncate max-w-[150px]"
            title={frame.referenceFilename}
          >
            {frame.referenceFilename}
          </span>
        </div>

        <div className="flex items-center gap-2">
          {/* Delete frame */}
          <Button
            variant="ghost"
            onClick={() => onDelete(frame.id)}
            className="h-auto w-auto text-gray-600 hover:text-red-500 hover:bg-transparent transition-colors p-0.5"
            title="Delete this frame"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </Button>
          {/* Per-frame Provider Selector */}
          <div className="flex items-center gap-1">
            <span className="text-[10px] text-gray-500 uppercase font-bold">API:</span>
            <select
              className="bg-gray-800 text-xs text-gray-300 border border-gray-700 rounded px-1 py-0.5 focus:outline-none focus:ring-0"
              value={frame.videoApi || ''}
              onChange={(e) => onUpdateVideoApi(frame.id, e.target.value)}
              onClick={(e) => e.stopPropagation()}
            >
              <option value="">Default ({getProviderOptions().find(p => p.id === globalProvider)?.name || globalProvider})</option>
              {getProviderOptions().map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </select>
          </div>

          {/* Duration Selector */}
          <div className="flex items-center gap-1">
            <span className="text-[10px] text-gray-500 uppercase font-bold">Dur:</span>
            <select
              className="bg-gray-800 text-xs text-gray-300 border border-gray-700 rounded px-1 py-0.5 focus:outline-none focus:ring-0"
              value={currentDuration}
              onChange={(e) => onUpdateDuration(frame.id, e.target.value)}
              onClick={(e) => e.stopPropagation()}
            >
              <option value="5">5s</option>
              <option value="8">8s</option>
              <option value="10">10s</option>
            </select>
          </div>
        </div>
      </div>

      <div className="flex flex-col md:flex-row h-full">
        {/* Inputs Section */}
        <div className="p-4 flex-1 flex flex-col gap-4 border-b md:border-b-0 md:border-r border-gray-800">
          {/* Images Area (Start & End) */}
          <div className="flex gap-2 h-64 shrink-0">
            {/* Start Frame */}
            <div className="flex-1 bg-gray-950 rounded-md overflow-hidden relative group border border-gray-800 flex items-center justify-center">
              <span className="absolute top-2 left-2 bg-black/70 text-[10px] text-gray-200 px-2 py-0.5 rounded backdrop-blur-sm z-10 font-bold">
                START
              </span>
              {startImageSrc ? (
                <>
                  <img
                    src={startImageSrc}
                    alt="Start"
                    className="w-full h-full object-contain"
                  />
                  {/* Hover overlay: replace or remove */}
                  <div className="absolute inset-0 bg-black/60 opacity-0 group-hover:opacity-100 transition-opacity flex flex-col items-center justify-center gap-2 z-10">
                    <label className="cursor-pointer flex items-center gap-1 bg-gray-800/90 hover:bg-[#619CD1] text-white text-xs font-bold px-3 py-1.5 rounded-lg transition-colors">
                      <input
                        type="file"
                        accept="image/*"
                        className="hidden"
                        onChange={handleStartImageUpload}
                      />
                      <svg xmlns="http://www.w3.org/2000/svg" className="h-3.5 w-3.5" viewBox="0 0 20 20" fill="currentColor">
                        <path fillRule="evenodd" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12" clipRule="evenodd" />
                      </svg>
                      Replace
                    </label>
                    <Button
                      variant="ghost"
                      onClick={() => onUpdateStartImage(frame.id, null)}
                      className="h-auto gap-1 bg-gray-800/90 hover:bg-red-600 text-white text-xs font-bold px-3 py-1.5 rounded-lg transition-colors"
                    >
                      <svg xmlns="http://www.w3.org/2000/svg" className="h-3.5 w-3.5" viewBox="0 0 20 20" fill="currentColor">
                        <path fillRule="evenodd" d="M4.293 4.293a1 1 0 011.414 0L10 8.586l4.293-4.293a1 1 0 111.414 1.414L11.414 10l4.293 4.293a1 1 0 01-1.414 1.414L10 11.414l-4.293 4.293a1 1 0 01-1.414-1.414L8.586 10 4.293 5.707a1 1 0 010-1.414z" clipRule="evenodd" />
                      </svg>
                      Remove
                    </Button>
                  </div>
                </>
              ) : (
                <label className="flex flex-col items-center justify-center w-full h-full cursor-pointer text-gray-500 hover:text-gray-300 transition-colors">
                  <input
                    type="file"
                    accept="image/*"
                    className="hidden"
                    onChange={handleStartImageUpload}
                  />
                  <svg xmlns="http://www.w3.org/2000/svg" className="h-6 w-6 mb-1" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 4v16m8-8H4" />
                  </svg>
                  <span className="text-xs font-medium">Add Start Image</span>
                  <span className="text-[10px] text-yellow-500/80 mt-0.5">Please upload in PNG format</span>
                </label>
              )}
            </div>

            {/* End Frame */}
            <div className="flex-1 bg-gray-950 rounded-md overflow-hidden relative group border border-dashed border-gray-700 hover:border-gray-500 transition-colors flex items-center justify-center">
              <span className="absolute top-2 left-2 bg-black/70 text-[10px] text-gray-200 px-2 py-0.5 rounded backdrop-blur-sm z-10 font-bold">
                END (OPTIONAL)
              </span>
              {frame.endFrameData ? (
                <>
                  <img
                    src={frame.endFrameData}
                    alt="End"
                    className="w-full h-full object-contain"
                  />
                  <Button
                    variant="ghost"
                    onClick={() => onUpdateEndFrame(frame.id, null)}
                    className="h-auto w-auto absolute top-2 right-2 bg-red-500/80 hover:bg-red-600 text-white rounded-full p-1 shadow-lg transition-colors"
                    title="Remove End Frame"
                  >
                    <svg xmlns="http://www.w3.org/2000/svg" className="h-3 w-3" viewBox="0 0 20 20" fill="currentColor">
                      <path fillRule="evenodd" d="M4.293 4.293a1 1 0 011.414 0L10 8.586l4.293-4.293a1 1 0 111.414 1.414L11.414 10l4.293 4.293a1 1 0 01-1.414 1.414L10 11.414l-4.293 4.293a1 1 0 01-1.414-1.414L8.586 10 4.293 5.707a1 1 0 010-1.414z" clipRule="evenodd" />
                    </svg>
                  </Button>
                </>
              ) : (
                <label className="flex flex-col items-center justify-center w-full h-full cursor-pointer text-gray-500 hover:text-gray-300 transition-colors">
                  <input
                    type="file"
                    accept="image/*"
                    className="hidden"
                    onChange={handleEndFrameUpload}
                  />
                  <svg xmlns="http://www.w3.org/2000/svg" className="h-6 w-6 mb-1" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 4v16m8-8H4" />
                  </svg>
                  <span className="text-xs font-medium">Add End Frame</span>
                  <span className="text-[10px] text-yellow-500/80 mt-0.5">Please upload in PNG format</span>
                </label>
              )}
            </div>
          </div>

          {/* Script Context (Dialogue / SFX) */}
          {(frame.dialogue || frame.sfx) && (
            <div className="bg-gray-950/50 p-2 rounded border border-gray-800 space-y-2">
              {frame.dialogue && (
                <div>
                  <span className="text-[10px] text-gray-500 uppercase font-bold block">Dialogue</span>
                  <p className="text-sm text-gray-300 font-serif italic">&ldquo;{frame.dialogue}&rdquo;</p>
                </div>
              )}
              {frame.sfx && (
                <div>
                  <span className="text-[10px] text-gray-500 uppercase font-bold block">SFX</span>
                  <p className="text-xs text-gray-400 font-mono">[{frame.sfx}]</p>
                </div>
              )}
            </div>
          )}

          {/* Prompt Input */}
          <div className="flex-1 flex flex-col min-h-[100px]">
            <label className="text-xs text-gray-500 uppercase font-bold mb-1 block">
              {phrase(dictionary, 'prompt', language) || 'Veo Prompt'}
            </label>
            <Textarea
              className="w-full flex-1 min-h-[80px] bg-gray-950 border-gray-700 p-2 !text-sm text-gray-300 resize-vertical"
              value={frame.veoPrompt}
              onChange={(e) => onUpdatePrompt(frame.id, e.target.value)}
              placeholder="Enter video prompt..."
            />
            {(() => {
              const seedance = detectSeedanceAlert(frame.veoPrompt);
              if (!seedance) return null;
              const label = seedance === 'ACTION' ? 'ACTION SCENE' : seedance === 'DANCE' ? 'DANCE SCENE' : 'TRANSFORMATION SCENE';
              return (
                <a
                  href="https://higgsfield.ai/ai/video"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-1 mt-1 text-[10px] text-yellow-400 hover:text-yellow-300 font-mono transition-colors"
                >
                  ⚔ {label} {t("i2v_csv_video_platform_detected")}
                </a>
              );
            })()}
          </div>
        </div>

        {/* Output Section */}
        <div className="p-4 flex-1 flex flex-col items-center justify-center bg-black/20 relative min-h-[250px]">
          {isDone ? (
            <div className="relative w-full h-full group">
              <video
                src={frame.videoUrl!}
                controls
                controlsList="nodownload"
                className="w-full h-full object-contain rounded shadow-lg"
                poster={startImageSrc || undefined}
              />
              <div className="absolute top-2 right-2 opacity-0 group-hover:opacity-100 transition-opacity">
                <a
                  href={frame.s3FileName ? `/api/video/download?s3FileName=${encodeURIComponent(frame.s3FileName)}&downloadFileName=${encodeURIComponent(frame.referenceFilename ? `${frame.referenceFilename.replace(/\.[^.]+$/, '')}.mp4` : `video_${frame.frameNumber}.mp4`)}` : frame.videoUrl!}
                  download
                  className="bg-gray-900/80 p-2 rounded-full text-white hover:bg-[#619CD1] block"
                  title="Download"
                >
                  <svg xmlns="http://www.w3.org/2000/svg" className="h-4 w-4" viewBox="0 0 20 20" fill="currentColor">
                    <path fillRule="evenodd" d="M3 17a1 1 0 011-1h12a1 1 0 110 2H4a1 1 0 01-1-1zm3.293-7.707a1 1 0 011.414 0L9 10.586V3a1 1 0 112 0v7.586l1.293-1.293a1 1 0 111.414 1.414l-3 3a1 1 0 01-1.414 0l-3-3a1 1 0 010-1.414z" clipRule="evenodd" />
                  </svg>
                </a>
              </div>
            </div>
          ) : (
            <div className="flex flex-col items-center justify-center h-full w-full">
              {isProcessing ? (
                <div className="flex flex-col items-center">
                  <div className="animate-spin rounded-full h-8 w-8 border-t-2 border-b-2 border-[#619CD1] mb-2"></div>
                  <span className="text-xs text-[#619CD1] animate-pulse">
                    {frame.status === 'retrying' ? 'Retrying...' : 'Generating...'}
                  </span>
                </div>
              ) : isError ? (
                <div className="text-center px-4">
                  <svg xmlns="http://www.w3.org/2000/svg" className="h-8 w-8 text-red-400 mx-auto mb-2" viewBox="0 0 20 20" fill="currentColor">
                    <path fillRule="evenodd" d="M18 10a8 8 0 11-16 0 8 8 0 0116 0zm-7 4a1 1 0 11-2 0 1 1 0 012 0zm-1-9a1 1 0 00-1 1v4a1 1 0 102 0V6a1 1 0 00-1-1z" clipRule="evenodd" />
                  </svg>
                  <p className="text-red-400 text-xs mt-1">{frame.error || 'Failed'}</p>
                  <Button
                    variant="ghost"
                    onClick={() => onRegenerate(frame.id)}
                    className="h-auto p-0 mt-2 text-xs underline text-gray-400 hover:text-white hover:bg-transparent"
                  >
                    Retry
                  </Button>
                </div>
              ) : (
                <div className="text-center opacity-30">
                  <svg xmlns="http://www.w3.org/2000/svg" className="h-10 w-10 mx-auto mb-2 text-gray-400" viewBox="0 0 20 20" fill="currentColor">
                    <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zM9.555 7.168A1 1 0 008 8v4a1 1 0 001.555.832l3-2a1 1 0 000-1.664l-3-2z" clipRule="evenodd" />
                  </svg>
                  <p className="text-xs">Ready to Generate</p>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Action Footer */}
      <div className="bg-gray-950 p-3 flex justify-between items-center border-t border-gray-800">
        <div className="flex items-center">
          {isDone && !isProcessing && (
            <span className="flex items-center text-green-400 text-xs font-bold mr-3">
              <svg xmlns="http://www.w3.org/2000/svg" className="h-4 w-4 mr-1" viewBox="0 0 20 20" fill="currentColor">
                <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clipRule="evenodd" />
              </svg>
              {phrase(dictionary, 'sora_status_done', language) || 'Completed'}
            </span>
          )}
          {isProcessing && (
            <span className="text-xs text-gray-500 font-mono">
              {phrase(dictionary, 'sora_status_generating', language) || 'Processing...'}
            </span>
          )}
          {frame.status === 'pending' && (
            <span className="text-xs text-yellow-500 font-mono">
              {phrase(dictionary, 'sora_status_pending', language) || 'Pending...'}
            </span>
          )}
        </div>

        {isProcessing ? (
          <Button
            onClick={() => onCancel(frame.id)}
            className="h-auto text-xs font-bold py-1.5 px-4 rounded transition-colors bg-red-700 hover:bg-red-600 text-white gap-1"
          >
            <StopCircle className="h-3.5 w-3.5" />
            Cancel
          </Button>
        ) : (
          <Button
            onClick={() => (isDone ? onRegenerate(frame.id) : onGenerate(frame.id))}
            disabled={!canGenerate}
            className={`h-auto text-xs font-bold py-1.5 px-4 rounded transition-colors ${
              canGenerate
                ? 'bg-[#619CD1] hover:bg-[#4A84BA] text-white'
                : 'bg-gray-800 text-gray-500 cursor-not-allowed'
            }`}
          >
            {isDone
              ? (phrase(dictionary, 'sora_clip_regenerate', language) || 'Regenerate')
              : (phrase(dictionary, 'sora_clip_generate', language) || 'Generate')}
          </Button>
        )}
      </div>
    </div>
  );
}

// ============================================================
// Main Component
// ============================================================

export default function CsvVideoGenerator() {
  const {
    currentProjectId,
    videoApiKey,
    currentStage,
    isLoading: isContextLoading,
  } = useMithril();
  const { toast } = useToast();
  const { currentProject } = useProject();
  const { language, dictionary } = useLanguage();

  // ── Directing style ──────────────────────────────────────
  // styleId lives on the project root (same field VideoGenerator reads), so it
  // stays in sync across the manual VideoGenerator, WebnovelTrailer and here.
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

  // ── Loading ──────────────────────────────────────────────
  const [isLoadingData, setIsLoadingData] = useState(true);
  const [hasLoaded, setHasLoaded] = useState(false);

  // ── Frame state ──────────────────────────────────────────
  const [frames, setFrames] = useState<CsvFrame[]>([]);
  const [showImageUploader, setShowImageUploader] = useState(true);

  // ── CSV import state ─────────────────────────────────────
  const [csvStep, setCsvStep] = useState<1 | 2>(1);
  const [headers, setHeaders] = useState<string[]>([]);
  const [csvData, setCsvData] = useState<string[][]>([]);
  const [mapping, setMapping] = useState<CsvColumnMapping>(DEFAULT_MAPPING);

  // ── Video generation state ───────────────────────────────
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>('16:9');
  const [selectedProvider, setSelectedProvider] = useState(getDefaultProviderId());
  const [isGeneratingAll, setIsGeneratingAll] = useState(false);
  const [isSaving, setIsSaving] = useState(false);

  const shouldStopRef    = useRef(false);
  const isMountedRef     = useRef(true);
  const activeJobsRef    = useRef<Set<string>>(new Set());
  const cancelledJobsRef = useRef<Set<string>>(new Set());
  const framesRef = useRef<CsvFrame[]>([]);
  framesRef.current = frames;
  const editDebounceRef  = useRef<Map<string, ReturnType<typeof setTimeout>>>(new Map());
  const workspaceRef     = useRef<HTMLDivElement>(null);

  useEffect(() => {
    isMountedRef.current = true;
    return () => { isMountedRef.current = false; };
  }, []);

  // ── Orchestrator hook ────────────────────────────────────
  const handleClipUpdate = useCallback((update: ClipUpdate) => {
    if (!isMountedRef.current) return;

    // Ignore stale updates for jobs that were explicitly cancelled
    if (cancelledJobsRef.current.has(update.jobId)) return;

    setFrames((prev) =>
      prev.map((f) => {
        if (f.rowIndex !== update.clipIndex) return f;
        // sceneIndex for CSV frames is always 0
        if (update.sceneIndex !== 0) return f;

        const isTerminal = update.status === 'completed' || update.status === 'failed';
        if (isTerminal) activeJobsRef.current.delete(update.jobId);

        return {
          ...f,
          jobId:     update.jobId,
          status:    update.status === 'completed' ? 'completed'
                   : update.status === 'failed'    ? 'failed'
                   : update.status === 'retrying'  ? 'retrying'
                   : 'generating',
          videoUrl:  update.videoUrl ?? f.videoUrl,
          s3FileName: update.s3FileName ?? f.s3FileName,
          error:     update.error,
          providerId: update.providerId,
        };
      })
    );

    // Auto-save on completion
    if (update.status === 'completed' && update.videoUrl && currentProjectId) {
      const clipId = `0_${update.clipIndex}`;
      updateCsvVideoClipStatus(currentProjectId, clipId, {
        videoRef:   update.videoUrl,
        s3FileName: update.s3FileName ?? undefined,
        jobId:      update.jobId,
        status:     'completed',
        providerId: update.providerId,
      }).catch(console.error);
    }
  }, [currentProjectId]);

  const { submitJob, cancelJob, pendingUpdates, clearPendingUpdates } =
    useVideoOrchestrator({
      projectId:    currentProjectId,
      enabled:      currentStage === CSV_VIDEO_STAGE,
      onClipUpdate: handleClipUpdate,
    });

  // ── Apply pending updates once data is loaded ────────────
  useEffect(() => {
    if (isLoadingData || !hasLoaded || pendingUpdates.length === 0) return;
    pendingUpdates.forEach((update) => {
      const isTerminal = update.status === 'completed' || update.status === 'failed';
      if (!isTerminal) activeJobsRef.current.add(update.jobId);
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
        const [meta, savedClips] = await Promise.all([
          getCsvVideoMeta(currentProjectId),
          getCsvVideoClips(currentProjectId),
        ]);

        if (cancelled) return;

        if (meta?.aspectRatio) setAspectRatio(meta.aspectRatio);
        if (meta?.providerId)  setSelectedProvider(meta.providerId);

        if (savedClips.length > 0) {
          // Reconstruct frames from Firestore clips (no CSV re-import needed)
          const restoredFrames: CsvFrame[] = savedClips.map((clip) => ({
            id:                 `frame-${clip.clipIndex}-restored`,
            rowIndex:           clip.clipIndex,
            frameNumber:        clip.sceneTitle?.replace('Frame ', '') || String(clip.clipIndex + 1),
            veoPrompt:          clip.videoPrompt || '',
            referenceFilename:  clip.referenceFilename || '',
            clipLength:         clip.length?.replace(/[^0-9]/g, '') || '5',
            videoApi:           clip.videoApi ?? undefined,
            imageData:          null,
            endFrameData:       null,
            imageUrl:           clip.imageUrl ?? null,
            videoUrl:           clip.videoRef ?? null,
            jobId:              clip.jobId ?? null,
            s3FileName:         clip.s3FileName ?? null,
            status:             (clip.status as CsvFrame['status']) || 'idle',
            error:              clip.error,
            providerId:         clip.providerId,
          }));

          // Re-track active jobs
          const activeJobs = await getActiveProjectJobs(currentProjectId);
          activeJobs.forEach((job) => {
            if (job.type && job.type !== 'video') return;
            const frameIdx = restoredFrames.findIndex(
              (f) => f.rowIndex === job.clip_index && job.scene_index === 0
            );
            if (frameIdx !== -1) {
              const update = mapJobToClipUpdate(job);
              activeJobsRef.current.add(update.jobId);
              restoredFrames[frameIdx] = {
                ...restoredFrames[frameIdx],
                jobId:  update.jobId,
                status: update.status === 'completed' ? 'completed'
                       : update.status === 'failed'   ? 'failed'
                       : 'generating',
              };
            }
          });

          // Cross-episode continuity (#562): 'recap' inserts the predecessor's
          // final clip verbatim as this episode's opening clip (row 0), no
          // regeneration. Only applies once — skip if row 0 already has a video.
          if (currentProject?.continuity === 'recap') {
            const openingIdx = restoredFrames.findIndex((f) => f.rowIndex === 0);
            const openingAlreadyHasVideo = savedClips.some(
              (c) => c.clipIndex === 0 && c.videoRef
            );
            if (openingIdx !== -1 && !openingAlreadyHasVideo) {
              try {
                const finalClip = await resolvePredecessorFinalClip(currentProject);
                if (finalClip?.videoRef) {
                  restoredFrames[openingIdx] = {
                    ...restoredFrames[openingIdx],
                    videoUrl: finalClip.videoRef,
                    s3FileName: finalClip.s3FileName,
                    status: 'completed',
                    providerId: finalClip.providerId,
                  };
                  await updateCsvVideoClipStatus(currentProjectId, '0_0', {
                    sceneIndex: 0,
                    clipIndex: 0,
                    videoRef: finalClip.videoRef,
                    s3FileName: finalClip.s3FileName,
                    status: 'completed',
                    providerId: finalClip.providerId,
                    error: null,
                  });
                }
              } catch (err) {
                console.warn('Failed to insert predecessor final clip for recap opening:', err);
              }
            }
          }

          setFrames(restoredFrames);
          setShowImageUploader(false);
        }
      } catch (err) {
        console.error('CsvVideoGenerator: failed to load persisted state', err);
      } finally {
        if (!cancelled) {
          setIsLoadingData(false);
          setHasLoaded(true);
        }
      }
    })();

    return () => { cancelled = true; };
  }, [currentProjectId, isContextLoading, currentProject]);

  // ── CSV Import handlers ──────────────────────────────────
  const handleCsvFileUpload = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (evt) => {
      const text = evt.target?.result as string;
      const parsed = parseCSV(text);
      if (parsed.length < 2) return;

      const headerRow = parsed[0];
      setHeaders(headerRow);
      setCsvData(parsed.slice(1));
      setMapping(autoDetectMapping(headerRow));
      setCsvStep(2);
    };
    reader.readAsText(file);
  }, []);

  const handleConfirmMapping = useCallback(async () => {
    if (!mapping.frameNumber || !mapping.veoPrompt || !mapping.referenceFilename) {
      toast({
        title: 'Missing required columns',
        description: 'Please map Frame Number, Veo Prompt, and Reference Filename.',
        variant: 'destructive',
      });
      return;
    }

    const newFrames = applyMapping(headers, csvData, mapping);
    if (newFrames.length === 0) {
      toast({
        title: 'No frames found',
        description: 'CSV produced no valid frames. Check your column mapping.',
        variant: 'destructive',
      });
      return;
    }

    setFrames(newFrames);
    setShowImageUploader(true);

    // Persist all frames to Firestore so they survive navigation
    if (currentProjectId) {
      try {
        await saveCsvVideoMeta(currentProjectId, aspectRatio, selectedProvider);
        await Promise.all(
          newFrames.map((frame) =>
            saveCsvVideoClip(currentProjectId, `0_${frame.rowIndex}`, {
              clipIndex:         frame.rowIndex,
              sceneIndex:        0,
              sceneTitle:        `Frame ${frame.frameNumber}`,
              videoPrompt:       frame.veoPrompt,
              referenceFilename: frame.referenceFilename,
              // `Clip.length` is persisted as "5초" — a stored data format read back by
              // the video stages, not a rendered label.
              // eslint-disable-next-line mithril/no-raw-hangul
              length:            `${frame.clipLength || '5'}초`,
              videoApi:          frame.videoApi ?? null,
              imageUrl:          frame.imageUrl ?? null,
            })
          )
        );
      } catch (err) {
        console.error('CsvVideoGenerator: failed to persist frames', err);
      }
    }
  }, [mapping, headers, csvData, toast, currentProjectId, aspectRatio, selectedProvider]);

  // ── Image matching ───────────────────────────────────────
  const handleImagesUploaded = useCallback(
    async (e: React.ChangeEvent<HTMLInputElement>) => {
      if (!e.target.files || e.target.files.length === 0) return;
      const files = Array.from(e.target.files);

      // Build name → base64 map
      const fileMap = new Map<string, string>();
      await Promise.all(
        files.map(
          (file) =>
            new Promise<void>((resolve) => {
              const reader = new FileReader();
              reader.onload = (evt) => {
                fileMap.set(file.name.toLowerCase(), evt.target?.result as string);
                resolve();
              };
              reader.readAsDataURL(file);
            })
        )
      );

      // Optimistically show base64 while S3 upload happens in background
      const matchedFrames = frames.filter((f) => fileMap.has(f.referenceFilename.toLowerCase()));
      setFrames((prev) =>
        prev.map((f) => {
          const match = fileMap.get(f.referenceFilename.toLowerCase());
          return match ? { ...f, imageData: match, imageUrl: null } : f;
        })
      );

      // Reset input
      e.target.value = '';

      if (!currentProjectId || matchedFrames.length === 0) return;

      // Upload each matched image to S3 and swap base64 for CDN URL
      await Promise.all(
        matchedFrames.map(async (frame) => {
          const data = fileMap.get(frame.referenceFilename.toLowerCase())!;
          const clipId = `0_${frame.rowIndex}`;
          try {
            const rawBase64 = data.split(',')[1];
            const base64 = await compressBase64Image(rawBase64, 1500, 0.8);
            const mimeType = 'image/jpeg';
            const response = await fetch('/api/mithril/s3/image', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                projectId: currentProjectId,
                imageType: 'csv-frame',
                csvFrameIndex: frame.rowIndex,
                base64,
                mimeType,
              }),
            });
            const result: { success: boolean; url?: string } = await response.json();
            if (result.success && result.url) {
              setFrames((prev) =>
                prev.map((f) => (f.id === frame.id ? { ...f, imageData: null, imageUrl: result.url! } : f))
              );
              await updateCsvVideoClipStatus(currentProjectId, clipId, { imageUrl: result.url });
            }
          } catch (err) {
            console.error(`CsvVideoGenerator: failed to upload image for frame ${frame.rowIndex}`, err);
          }
        })
      );
    },
    [frames, currentProjectId]
  );

  // ── Frame updaters ───────────────────────────────────────
  const debounceSaveClip = useCallback((frame: CsvFrame, updates: Parameters<typeof updateCsvVideoClipStatus>[2]) => {
    if (!currentProjectId) return;
    const key = frame.id;
    const existing = editDebounceRef.current.get(key);
    if (existing) clearTimeout(existing);
    const timer = setTimeout(() => {
      editDebounceRef.current.delete(key);
      updateCsvVideoClipStatus(currentProjectId, `0_${frame.rowIndex}`, updates).catch(console.error);
    }, 800);
    editDebounceRef.current.set(key, timer);
  }, [currentProjectId]);

  const updatePrompt = useCallback((id: string, prompt: string) => {
    setFrames((prev) => {
      const updated = prev.map((f) => (f.id === id ? { ...f, veoPrompt: prompt } : f));
      const frame = updated.find((f) => f.id === id);
      if (frame) debounceSaveClip(frame, { videoPrompt: prompt });
      return updated;
    });
  }, [debounceSaveClip]);

  const updateStartImage = useCallback(async (id: string, data: string | null) => {
    const frame = frames.find((f) => f.id === id);
    if (!frame) return;

    const clipId = `0_${frame.rowIndex}`;

    if (data === null) {
      // Remove: clear both local state and Firestore
      setFrames((prev) =>
        prev.map((f) => (f.id === id ? { ...f, imageData: null, imageUrl: null } : f))
      );
      if (currentProjectId) {
        await updateCsvVideoClipStatus(currentProjectId, clipId, { imageUrl: null }).catch(console.error);
      }
      return;
    }

    // Replace: optimistically show the base64 immediately
    setFrames((prev) =>
      prev.map((f) => (f.id === id ? { ...f, imageData: data, imageUrl: null } : f))
    );

    if (!currentProjectId) return;

    try {
      const mimeType = data.match(/data:(.*?);/)?.[1] || 'image/webp';
      const base64 = data.split(',')[1];

      const response = await fetch('/api/mithril/s3/image', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId: currentProjectId,
          imageType: 'csv-frame',
          csvFrameIndex: frame.rowIndex,
          base64,
          mimeType,
        }),
      });
      const result: { success: boolean; url?: string } = await response.json();

      if (result.success && result.url) {
        // Append cache-busting timestamp so the browser fetches the new image
        // even though the S3 key (and CDN URL) is the same on replacement
        const bustUrl = `${result.url}?t=${Date.now()}`;
        setFrames((prev) =>
          prev.map((f) =>
            f.id === id ? { ...f, imageData: null, imageUrl: bustUrl } : f
          )
        );
        await updateCsvVideoClipStatus(currentProjectId, clipId, { imageUrl: bustUrl });
      }
    } catch (err) {
      console.error('CsvVideoGenerator: failed to upload start image', err);
      toast({
        title: 'Upload failed',
        description: 'Could not save the start image.',
        variant: 'destructive',
      });
    }
  }, [frames, currentProjectId, toast]);

  const updateEndFrame = useCallback((id: string, data: string | null) => {
    setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, endFrameData: data } : f)));
  }, []);

  const updateDuration = useCallback((id: string, duration: string) => {
    setFrames((prev) => {
      const updated = prev.map((f) => (f.id === id ? { ...f, clipLength: duration } : f));
      const frame = updated.find((f) => f.id === id);
      // `Clip.length` is persisted as "5초" — a stored data format, not a label.
      // eslint-disable-next-line mithril/no-raw-hangul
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
    async (frameId: string) => {
      if (!currentProjectId) return;

      const frame = frames.find((f) => f.id === frameId);
      if (!frame) return;

      setFrames((prev) =>
        prev.map((f) =>
          f.id === frameId ? { ...f, status: 'generating', error: undefined, jobId: null } : f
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

        // Ensure start image is a CDN URL, not base64 (upload to S3 if needed)
        let resolvedStartImageUrl: string | undefined = frame.imageUrl || undefined;
        if (!resolvedStartImageUrl && frame.imageData) {
          const rawBase64 = frame.imageData.split(',')[1];
          const base64 = await compressBase64Image(rawBase64, 1500, 0.8);
          const res = await fetch('/api/mithril/s3/image', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ projectId: currentProjectId, imageType: 'csv-frame', csvFrameIndex: frame.rowIndex, base64, mimeType: 'image/jpeg' }),
          });
          const result: { success: boolean; url?: string } = await res.json();
          if (result.success && result.url) {
            resolvedStartImageUrl = result.url;
            setFrames((prev) => prev.map((f) => (f.id === frameId ? { ...f, imageData: null, imageUrl: result.url! } : f)));
          }
        }

        // Ensure end frame is a CDN URL, not base64 (upload to S3 if needed)
        let resolvedEndImageUrl: string | undefined = undefined;
        if (frame.endFrameData) {
          const rawBase64 = frame.endFrameData.split(',')[1];
          const base64 = await compressBase64Image(rawBase64, 1500, 0.8);
          const res = await fetch('/api/mithril/s3/image', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ projectId: currentProjectId, imageType: 'csv-frame', csvFrameIndex: frame.rowIndex, base64, mimeType: 'image/jpeg' }),
          });
          const result: { success: boolean; url?: string } = await res.json();
          if (result.success && result.url) resolvedEndImageUrl = result.url;
        }

        // Prepend directing-style movement tokens (M1–M6) when a style is active.
        const movementTokens = selectedStyleId
          ? resolveStyle(selectedStyleId, { projectFormat: aspectRatio === '9:16' ? 'portrait' : 'landscape' }).movementTokens
          : [];
        const promptWithStyle = movementTokens.length > 0
          ? `${movementTokens.join("; ")}. ${frame.veoPrompt}`
          : frame.veoPrompt;

        const response = await submitJob({
          projectId:   currentProjectId,
          sceneIndex:  0,
          clipIndex:   frame.rowIndex,
          providerId:  effectiveProvider as 'sora' | 'veo3' | 'seedance' | 'grok_i2v' | 'grok_imagine_i2v' | 'wan_i2v' | 'wan22_i2v',
          prompt:      promptWithStyle,
          imageUrl:    resolvedStartImageUrl,
          imageEndUrl: resolvedEndImageUrl,
          duration,
          aspectRatio,
          apiKey:      videoApiKey || undefined,
        });

        // Check if frame was cancelled while submitJob was in-flight (use ref to avoid stale closure)
        const currentFrame = framesRef.current.find((f) => f.id === frameId);
        if (currentFrame?.status === 'idle') {
          cancelledJobsRef.current.add(response.jobId);
          cancelJob({ jobId: response.jobId }).catch(console.error);
          return;
        }

        activeJobsRef.current.add(response.jobId);

        // Use the CDN URL returned by the submit route (base64 was uploaded to S3)
        const resolvedImageUrl = response.resolvedImageUrl || frame.imageUrl || null;

        setFrames((prev) =>
          prev.map((f) => (f.id === frameId ? { ...f, jobId: response.jobId, imageUrl: resolvedImageUrl } : f))
        );

        // Persist initial clip state to Firestore
        const clipId = `0_${frame.rowIndex}`;
        await saveCsvVideoClip(currentProjectId, clipId, {
          clipIndex:         frame.rowIndex,
          sceneIndex:        0,
          sceneTitle:        `Frame ${frame.frameNumber}`,
          videoPrompt:       frame.veoPrompt,
          referenceFilename: frame.referenceFilename,
          // `Clip.length` is persisted as "5초" — a stored data format, not a label.
          // eslint-disable-next-line mithril/no-raw-hangul
          length:            `${frame.clipLength || '5'}초`,
          imageUrl:          resolvedImageUrl,
        });
        await updateCsvVideoClipStatus(currentProjectId, clipId, {
          jobId:     response.jobId,
          status:    'generating',
          providerId: effectiveProvider,
        });
      } catch (err) {
        if (!isMountedRef.current) return;
        const errorMessage = err instanceof Error ? err.message : 'Unknown error';
        setFrames((prev) =>
          prev.map((f) => (f.id === frameId ? { ...f, status: 'failed', error: errorMessage } : f))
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
    [frames, currentProjectId, selectedProvider, aspectRatio, selectedStyleId, videoApiKey, submitJob, toast, dictionary, language]
  );

  const regenerateFrame = useCallback(
    async (frameId: string) => {
      setFrames((prev) =>
        prev.map((f) =>
          f.id === frameId
            ? { ...f, status: 'idle', videoUrl: null, jobId: null, s3FileName: null, error: undefined }
            : f
        )
      );
      await generateFrame(frameId);
    },
    [generateFrame]
  );

  const handleGenerateAll = useCallback(async () => {
    shouldStopRef.current = false;
    setIsGeneratingAll(true);

    for (const frame of frames) {
      if (shouldStopRef.current || !isMountedRef.current) break;
      if (frame.status === 'completed') continue;
      if (!frame.imageData && !frame.imageUrl) continue;

      await generateFrame(frame.id);
      await new Promise((res) => setTimeout(res, 200));
    }

    if (isMountedRef.current) setIsGeneratingAll(false);
  }, [frames, generateFrame]);

  const handleStop = useCallback(() => {
    shouldStopRef.current = true;
    setIsGeneratingAll(false);

    activeJobsRef.current.forEach((jobId) => {
      cancelledJobsRef.current.add(jobId);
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

  const cancelFrame = useCallback((id: string) => {
    setFrames((prev) => {
      const frame = prev.find((f) => f.id === id);
      if (!frame) return prev;
      if (frame.jobId) {
        cancelledJobsRef.current.add(frame.jobId);
        activeJobsRef.current.delete(frame.jobId);
        cancelJob({ jobId: frame.jobId }).catch(console.error);
      }
      return prev.map((f) =>
        f.id === id ? { ...f, status: 'idle', jobId: null } : f
      );
    });
  }, [cancelJob]);

  const deleteFrame = useCallback((id: string) => {
    setFrames((prev) => {
      const frame = prev.find((f) => f.id === id);
      if (frame?.jobId) {
        activeJobsRef.current.delete(frame.jobId);
        cancelJob({ jobId: frame.jobId }).catch(console.error);
      }
      return prev.filter((f) => f.id !== id);
    });
  }, [cancelJob]);

  const handleAddFrame = useCallback(async () => {
    if (!currentProjectId) return;
    const newRowIndex = frames.length;
    const newFrame: CsvFrame = {
      id: `frame-${newRowIndex}-${Date.now()}`,
      rowIndex: newRowIndex,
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
    };
    setFrames((prev) => [...prev, newFrame]);
    toast({ title: `Frame #${newFrame.frameNumber} added`, variant: 'success' });
    try {
      await saveCsvVideoClip(currentProjectId, `0_${newRowIndex}`, {
        clipIndex: newRowIndex,
        sceneIndex: 0,
        sceneTitle: `Frame ${newFrame.frameNumber}`,
        videoPrompt: '',
        referenceFilename: '',
        // `Clip.length` is persisted as "5초" — a stored data format, not a label.
        // eslint-disable-next-line mithril/no-raw-hangul
        length: '5초',
        videoApi: null,
        imageUrl: null,
      });
    } catch (err) {
      console.error('Failed to persist new frame', err);
    }
  }, [currentProjectId, frames.length, toast]);

  const handleSave = useCallback(async () => {
    if (!currentProjectId) return;
    setIsSaving(true);
    try {
      await saveCsvVideoMeta(currentProjectId, aspectRatio, selectedProvider);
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
    if (!confirm('Clear all frames and video data?')) return;
    try {
      await clearCsvVideo(currentProjectId);
    } catch {
      // ignore
    }
    setFrames([]);
    setCsvStep(1);
    setHeaders([]);
    setCsvData([]);
    setMapping(DEFAULT_MAPPING);
    setShowImageUploader(true);
    activeJobsRef.current.clear();
  }, [currentProjectId]);

  // ── ZIP download ────────────────────────────────────────
  const [isDownloadingZip, setIsDownloadingZip] = useState(false);

  const handleDownloadAll = useCallback(async () => {
    const completedFrames = frames.filter(
      (f) => f.status === 'completed' && f.s3FileName
    );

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
            s3FileName: f.s3FileName,
            sceneIndex: 0,
            clipIndex: f.rowIndex,
            downloadFileName: f.referenceFilename
              ? `${f.referenceFilename.replace(/\.[^.]+$/, '')}.mp4`
              : undefined,
          })),
          zipFileName: `csv_videos_${Date.now()}.zip`,
        }),
      });

      if (!response.ok) throw new Error('Failed to create ZIP');

      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `csv_videos_${Date.now()}.zip`;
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
  }, [frames, toast, dictionary, language]);

  // ── Project export/import ───────────────────────────────
  const handleExportProject = useCallback(() => {
    if (frames.length === 0) return;

    const projectData = {
      name: `csv_project_${Date.now()}`,
      aspectRatio,
      providerId: selectedProvider,
      frames: frames.map((f) => ({
        frameNumber:       f.frameNumber,
        veoPrompt:         f.veoPrompt,
        referenceFilename: f.referenceFilename,
        dialogue:          f.dialogue,
        sfx:               f.sfx,
        clipLength:        f.clipLength,
        videoApi:          f.videoApi,
        imageUrl:          f.imageUrl,
        videoUrl:          f.videoUrl,
        s3FileName:        f.s3FileName,
        status:            f.status,
        providerId:        f.providerId,
      })),
    };

    const blob = new Blob([JSON.stringify(projectData, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `csv_video_project_${Date.now()}.json`;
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
        if (data.providerId) setSelectedProvider(data.providerId);

        const now = Date.now();
        const importedFrames: CsvFrame[] = data.frames.map((f: Record<string, string | undefined>, i: number) => ({
          id:                `frame-${i}-${now}`,
          rowIndex:          i,
          frameNumber:       f.frameNumber || String(i + 1),
          veoPrompt:         f.veoPrompt || '',
          referenceFilename: f.referenceFilename || '',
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
          status:            (f.status as CsvFrame['status']) || 'idle',
          providerId:        f.providerId,
        }));

        setFrames(importedFrames);
        setShowImageUploader(true);

        toast({
          title: phrase(dictionary, 'sora_toast_success', language) || 'Success',
          description: `Imported ${importedFrames.length} frames.`,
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

    // Reset input so same file can be re-imported
    e.target.value = '';
  }, [toast, dictionary, language]);

  // ── Derived values ───────────────────────────────────────
  const missingImagesCount = frames.filter((f) => !f.imageData && !f.imageUrl).length;
  const matchedImagesCount = frames.length - missingImagesCount;
  const completedCount     = frames.filter((f) => f.status === 'completed').length;

  // ── Loading state ────────────────────────────────────────
  if (isLoadingData) {
    return <Loader message="Loading..." />;
  }

  // ============================================================
  // Render
  // ============================================================
  return (
    <div ref={workspaceRef} className="space-y-6 pb-12">
      {/* ── Section 1: CSV Import (shown when no frames) ── */}
      {frames.length === 0 && (
        <div className="bg-gray-900 p-6 rounded-xl border border-gray-700 shadow-lg">
          <h2 className="text-xl font-bold mb-4 text-white flex items-center gap-2">
            <span className="bg-[#619CD1] text-xs px-2 py-1 rounded-full">Step 1</span>
            {phrase(dictionary, 'csv_step1_title', language) || 'Import Script (CSV)'}
          </h2>

          {csvStep === 1 && (
            <div className="space-y-4">
              <div className="border-2 border-dashed border-gray-600 rounded-lg p-12 text-center hover:border-[#619CD1] transition-colors bg-gray-950/50">
                <input
                  type="file"
                  accept=".csv"
                  onChange={handleCsvFileUpload}
                  className="hidden"
                  id="csv-upload"
                />
                <label htmlFor="csv-upload" className="cursor-pointer flex flex-col items-center">
                  <svg xmlns="http://www.w3.org/2000/svg" className="h-12 w-12 text-gray-400 mb-2" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 17v-2m3 2v-4m3 4v-6m2 10H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                  </svg>
                  <span className="text-gray-300 font-medium">
                    {phrase(dictionary, 'csv_import_upload_label', language) || 'Click to upload CSV Script'}
                  </span>
                  <span className="text-gray-500 text-sm mt-1">
                    {phrase(dictionary, 'csv_import_upload_hint', language) || 'Expected columns: Frame Number, Prompt, Filename, (Optional) Dialogue, SFX'}
                  </span>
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
                  id="json-import"
                />
                <label
                  htmlFor="json-import"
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
                {phrase(dictionary, 'csv_import_mapping_hint', language) || 'Map your CSV columns. Defaults are auto-selected based on your template.'}
              </p>

              {/* Required fields */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-2">
                <div>
                  <label className="block text-xs font-semibold text-[#619CD1] uppercase tracking-wider mb-2">
                    {phrase(dictionary, 'csv_column_frame_number', language) || 'Frame Number'} *
                  </label>
                  <select
                    className="w-full bg-gray-950 border border-gray-700 rounded-md px-3 py-2 text-white focus:outline-none focus:ring-0"
                    value={mapping.frameNumber}
                    onChange={(e) => setMapping({ ...mapping, frameNumber: e.target.value })}
                  >
                    <option value="">-- Select Column --</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                  <span className="text-[10px] text-gray-500 ml-1">Default: Col B</span>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-[#619CD1] uppercase tracking-wider mb-2">
                    {phrase(dictionary, 'csv_column_prompt', language) || 'Veo Video Prompt'} *
                  </label>
                  <select
                    className="w-full bg-gray-950 border border-gray-700 rounded-md px-3 py-2 text-white focus:outline-none focus:ring-0"
                    value={mapping.veoPrompt}
                    onChange={(e) => setMapping({ ...mapping, veoPrompt: e.target.value })}
                  >
                    <option value="">-- Select Column --</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                  <span className="text-[10px] text-gray-500 ml-1">Default: Col J</span>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-[#619CD1] uppercase tracking-wider mb-2">
                    {phrase(dictionary, 'csv_column_reference', language) || 'Ref. Filename'} *
                  </label>
                  <select
                    className="w-full bg-gray-950 border border-gray-700 rounded-md px-3 py-2 text-white focus:outline-none focus:ring-0"
                    value={mapping.referenceFilename}
                    onChange={(e) => setMapping({ ...mapping, referenceFilename: e.target.value })}
                  >
                    <option value="">-- Select Column --</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                  <span className="text-[10px] text-gray-500 ml-1">Default: Col Q</span>
                </div>
              </div>

              <div className="h-px bg-gray-700 w-full my-4"></div>

              {/* Optional fields */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                <div>
                  <label className="block text-xs font-semibold text-gray-400 uppercase tracking-wider mb-2">
                    {phrase(dictionary, 'csv_column_dialogue', language) || 'Dialogue (Optional)'}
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
                    {phrase(dictionary, 'csv_column_sfx', language) || 'Sound Effect (Optional)'}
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
                    {phrase(dictionary, 'csv_column_length', language) || 'Clip Length (Optional)'}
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
                    {phrase(dictionary, 'csv_column_video_api', language) || 'Video API (Optional)'}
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

              <div className="flex justify-between pt-6">
                <Button
                  variant="ghost"
                  onClick={() => setCsvStep(1)}
                  className="h-auto p-0 text-gray-400 hover:text-white hover:bg-transparent text-sm underline"
                >
                  ← Back
                </Button>
                <Button
                  onClick={handleConfirmMapping}
                  className="h-auto bg-[#619CD1] hover:bg-[#4A84BA] text-white font-bold py-2 px-6 rounded-lg shadow-lg transform transition hover:-translate-y-0.5"
                >
                  {phrase(dictionary, 'csv_import_confirm', language) || 'Create Storyboard'}
                </Button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ── Section 2: Image Matcher ── */}
      {frames.length > 0 && showImageUploader && (
        <div className="bg-gray-900 p-6 rounded-xl border border-gray-700 shadow-lg">
          <div className="flex justify-between items-center mb-4">
            <h2 className="text-xl font-bold text-white flex items-center gap-2">
              <span className="bg-[#619CD1] text-xs px-2 py-1 rounded-full">Step 2</span>
              {phrase(dictionary, 'csv_step2_title', language) || 'Upload Reference Images'}
            </h2>
            <span
              className={`text-sm font-medium ${
                matchedImagesCount === frames.length ? 'text-green-400' : 'text-yellow-400'
              }`}
            >
              {matchedImagesCount} / {frames.length} Matched
            </span>
          </div>

          <div className="border-2 border-dashed border-gray-600 rounded-lg p-8 text-center bg-gray-950/30 hover:bg-gray-950/60 transition-colors">
            <input
              type="file"
              accept="image/*"
              multiple
              onChange={handleImagesUploaded}
              className="hidden"
              id="image-batch-upload"
            />
            <label htmlFor="image-batch-upload" className="cursor-pointer flex flex-col items-center">
              <div className="bg-gray-800 p-3 rounded-full mb-3">
                <svg xmlns="http://www.w3.org/2000/svg" className="h-6 w-6 text-gray-300" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12" />
                </svg>
              </div>
              <span className="text-gray-300 font-medium">
                {phrase(dictionary, 'csv_match_upload_label', language) || 'Click to upload or replace images'}
              </span>
              <span className="text-gray-500 text-sm mt-1">
                {phrase(dictionary, 'csv_match_upload_hint', language) || 'Files with matching filenames will be updated automatically.'}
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
              <h2 className="text-2xl font-bold text-white mb-1">
                {phrase(dictionary, 'csv_step3_title', language) || 'Storyboard'}
              </h2>
              <div className="flex items-center gap-2 flex-wrap">
                <p className="text-gray-400 text-sm">
                  {frames.length} frames • {matchedImagesCount} images ready
                  {completedCount > 0 && ` • ${completedCount}/${frames.length} completed`}
                </p>
                <Button
                  variant="ghost"
                  onClick={() => setShowImageUploader((v) => !v)}
                  className="h-auto p-0 text-xs text-[#619CD1] hover:text-[#4A84BA] hover:bg-transparent underline ml-2"
                >
                  {showImageUploader ? 'Hide Upload' : 'Replace / Add Images'}
                </Button>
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
                  <Button
                    key={ar.value}
                    variant="ghost"
                    onClick={() => setAspectRatio(ar.value as AspectRatio)}
                    className={`h-auto px-3 py-1 rounded ${
                      aspectRatio === ar.value
                        ? 'bg-gray-600 text-white hover:bg-gray-600'
                        : 'text-gray-400 hover:text-white hover:bg-transparent'
                    }`}
                  >
                    {ar.value}
                  </Button>
                ))}
              </div>

              {/* Action buttons */}
              <Button
                onClick={handleSave}
                disabled={isSaving}
                className="h-auto gap-1 py-1.5 px-3 rounded-lg text-sm font-medium bg-gray-700 hover:bg-gray-600 text-white transition-colors"
              >
                <Save className="h-4 w-4" />
                {isSaving
                  ? (phrase(dictionary, 'sora_saving', language) || 'Saving...')
                  : (phrase(dictionary, 'sora_save', language) || 'Save')}
              </Button>

              {completedCount > 0 && (
                <Button
                  onClick={handleDownloadAll}
                  disabled={isDownloadingZip}
                  className="h-auto gap-1 py-1.5 px-3 rounded-lg text-sm font-medium bg-gray-700 hover:bg-gray-600 text-white transition-colors disabled:opacity-50"
                  title="Download all videos as ZIP"
                >
                  {isDownloadingZip ? (
                    <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                  ) : (
                    <Download className="h-4 w-4" />
                  )}
                  {isDownloadingZip ? 'Downloading...' : 'ZIP'}
                </Button>
              )}

              <Button
                onClick={handleExportProject}
                disabled={frames.length === 0}
                className="h-auto gap-1 py-1.5 px-3 rounded-lg text-sm font-medium bg-gray-700 hover:bg-gray-600 text-white transition-colors disabled:opacity-50"
                title="Export project as JSON"
              >
                <FileDown className="h-4 w-4" />
                Export
              </Button>

              <Button
                onClick={handleClear}
                className="h-auto gap-1 py-1.5 px-3 rounded-lg text-sm font-medium bg-gray-700 hover:bg-red-700 text-white transition-colors"
                title="Clear all frames and start over"
              >
                <Trash2 className="h-4 w-4" />
              </Button>

              <Button
                onClick={handleAddFrame}
                disabled={!currentProjectId}
                className="h-auto gap-1 py-1.5 px-3 rounded-lg text-sm font-medium bg-gray-700 hover:bg-gray-600 text-white transition-colors disabled:opacity-50"
                title="Add a blank frame"
              >
                <Plus className="h-4 w-4" />
                Add Frame
              </Button>

              {isGeneratingAll ? (
                <Button
                  onClick={handleStop}
                  className="h-auto gap-2 py-2 px-5 rounded-lg font-bold bg-red-600 hover:bg-red-500 text-white transition-all"
                >
                  <StopCircle className="h-5 w-5" />
                  {phrase(dictionary, 'sora_stop', language) || 'Stop'}
                </Button>
              ) : (
                matchedImagesCount > 0 && (
                  <Button
                    onClick={handleGenerateAll}
                    className="h-auto gap-2 py-2 px-5 rounded-lg font-bold bg-[#619CD1] hover:bg-[#4A84BA] text-white shadow-xl transform transition hover:-translate-y-0.5"
                  >
                    <Sparkles className="h-5 w-5" />
                    {phrase(dictionary, 'sora_generate_all', language) || 'Generate All'}
                  </Button>
                )
              )}
            </div>
          </div>

          {/* Progress bar */}
          {isGeneratingAll && frames.length > 0 && (
            <div className="w-full bg-gray-800 rounded-full h-2">
              <div
                className="bg-[#619CD1] h-2 rounded-full transition-all duration-300"
                style={{ width: `${(completedCount / frames.length) * 100}%` }}
              />
            </div>
          )}

          {/* Frame cards */}
          <div className="grid grid-cols-1 gap-6">
            {frames.map((frame) => (
              <StoryboardItemCard
                key={frame.id}
                frame={frame}
                globalProvider={selectedProvider}
                onGenerate={generateFrame}
                onRegenerate={regenerateFrame}
                onCancel={cancelFrame}
                onDelete={deleteFrame}
                onUpdatePrompt={updatePrompt}
                onUpdateStartImage={updateStartImage}
                onUpdateEndFrame={updateEndFrame}
                onUpdateDuration={updateDuration}
                onUpdateVideoApi={updateVideoApi}
              />
            ))}
          </div>

          {/* Scroll to top */}
          {frames.length > 0 && (
            <div className="sticky bottom-2 flex justify-end">
              <Button
                onClick={() => workspaceRef.current?.scrollIntoView({ behavior: 'smooth' })}
                className="h-auto gap-1.5 bg-[#619CD1] hover:bg-[#4A84BA] text-white text-sm font-medium px-4 py-2.5 rounded-full shadow-lg transition-colors"
              >
                <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 11l7-7 7 7M5 19l7-7 7 7" />
                </svg>
                Top
              </Button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
