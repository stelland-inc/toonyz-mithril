"use client";

import { useState, useRef } from "react";
import {
  Play,
  Download,
  AlertCircle,
  Loader2,
  Video,
  RefreshCw,
  ChevronDown,
  ChevronUp,
  Edit3,
  Upload,
  X,
} from "lucide-react";
import Image from "next/image";
import { useLanguage } from "@/contexts/LanguageContext";
import { phrase } from "@/utils/phrases";
import type { VideoClip, ClipStatus } from "./types";
import { getProviderPrompt } from "./utils/promptSelection";

// Helper to check if string is a URL
function isUrl(str: string): boolean {
  return str.startsWith("http://") || str.startsWith("https://");
}

interface ClipCardProps {
  clip: VideoClip;
  selectedProvider: string;
  onGenerate: (clipIndex: number, sceneIndex: number, customPrompt?: string) => void;
  onRegenerate: (clipIndex: number, sceneIndex: number, customPrompt?: string) => void;
  onUpdatePrompt: (clipIndex: number, sceneIndex: number, prompt: string) => void;
  onUpdateFrames?: (clipIndex: number, sceneIndex: number, startImage: string | null, endImage: string | null) => void;
  onUpdateDuration?: (clipIndex: number, sceneIndex: number, duration: number) => void;
  providerDurations?: number[];
  isGeneratingAll: boolean;
}

const StatusBadge = ({ status }: { status: ClipStatus }) => {
  const { language, dictionary } = useLanguage();

  const styles: Record<ClipStatus, string> = {
    pending: "bg-gray-200 dark:bg-gray-700 text-gray-600 dark:text-gray-400",
    generating:
      "bg-yellow-100 dark:bg-yellow-900/30 text-yellow-700 dark:text-yellow-400",
    completed:
      "bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400",
    failed: "bg-red-100 dark:bg-red-900/30 text-red-700 dark:text-red-400",
    retrying:
      "bg-orange-100 dark:bg-orange-900/30 text-orange-700 dark:text-orange-400",
  };

  const labelKeys: Record<ClipStatus, string> = {
    pending: "sora_status_pending",
    generating: "sora_status_generating",
    completed: "sora_status_done",
    failed: "sora_status_failed",
    retrying: "sora_status_retrying",
  };

  // Fallback labels in case translation keys don't exist
  const fallbackLabels: Record<ClipStatus, string> = {
    pending: "Pending",
    generating: "Generating",
    completed: "Done",
    failed: "Failed",
    retrying: "Retrying",
  };

  const label = phrase(dictionary, labelKeys[status], language) || fallbackLabels[status];

  return (
    <span
      className={`text-[10px] font-medium px-1.5 py-0.5 rounded ${styles[status]}`}
    >
      {label}
    </span>
  );
};

export default function ClipCard({
  clip,
  selectedProvider,
  onGenerate,
  onRegenerate,
  onUpdatePrompt,
  onUpdateFrames,
  onUpdateDuration,
  providerDurations,
  isGeneratingAll,
}: ClipCardProps) {
  const { language, dictionary } = useLanguage();
  const [isPromptExpanded, setIsPromptExpanded] = useState(false);
  const [editedPrompt, setEditedPrompt] = useState("");
  const startFileInputRef = useRef<HTMLInputElement>(null);
  const endFileInputRef = useRef<HTMLInputElement>(null);

  const {
    clipIndex,
    sceneIndex,
    sceneTitle,
    imageBase64,
    imageEndBase64,
    videoUrl,
    status,
    error,
    soraVideoPrompt,
    veoVideoPrompt,
    videoPrompt,
    customPrompt,
    customDuration,
  } = clip;

  // Use custom prompt if set, otherwise use the selected provider's prompt.
  // `videoPrompt` is the Seedance/default baseline.
  const providerPrompt = getProviderPrompt(
    { videoPrompt, soraVideoPrompt, veoVideoPrompt },
    selectedProvider
  );
  const currentPrompt = customPrompt || providerPrompt || "";

  const [isDownloading, setIsDownloading] = useState(false);

  const handleDownload = async () => {
    if (!videoUrl || isDownloading) return;

    setIsDownloading(true);
    try {
      // Use proxy to avoid CORS issues with CloudFront/S3
      const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(videoUrl)}`;
      const response = await fetch(proxyUrl);
      if (!response.ok) {
        throw new Error('Failed to fetch video');
      }
      const blob = await response.blob();

      // Create an Object URL for the blob
      const blobUrl = URL.createObjectURL(blob);

      const link = document.createElement("a");
      link.href = blobUrl;
      link.download = `clip_${sceneIndex + 1}_${clipIndex + 1}.mp4`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);

      // Clean up the Object URL
      URL.revokeObjectURL(blobUrl);
    } catch (error) {
      console.error('Download failed:', error);
    } finally {
      setIsDownloading(false);
    }
  };

  const handleTogglePrompt = () => {
    if (!isPromptExpanded) {
      // Initialize edited prompt with current prompt when expanding
      setEditedPrompt(currentPrompt);
    }
    setIsPromptExpanded(!isPromptExpanded);
  };

  const handlePromptChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setEditedPrompt(e.target.value);
  };

  const handleSavePrompt = () => {
    onUpdatePrompt(clipIndex, sceneIndex, editedPrompt);
    setIsPromptExpanded(false);
  };

  const handleGenerateWithPrompt = () => {
    // Save the prompt first if it was edited
    if (editedPrompt && editedPrompt !== currentPrompt) {
      onUpdatePrompt(clipIndex, sceneIndex, editedPrompt);
    }
    onGenerate(clipIndex, sceneIndex, editedPrompt || currentPrompt);
    setIsPromptExpanded(false);
  };

  const handleRegenerateWithPrompt = () => {
    // Save the prompt first if it was edited
    if (editedPrompt && editedPrompt !== currentPrompt) {
      onUpdatePrompt(clipIndex, sceneIndex, editedPrompt);
    }
    onRegenerate(clipIndex, sceneIndex, editedPrompt || currentPrompt);
    setIsPromptExpanded(false);
  };

  const handleFrameFileChange = (
    e: React.ChangeEvent<HTMLInputElement>,
    isEnd: boolean
  ) => {
    const file = e.target.files?.[0];
    if (!file || !onUpdateFrames) return;
    const reader = new FileReader();
    reader.onload = (ev) => {
      const dataUrl = ev.target?.result as string;
      onUpdateFrames(
        clipIndex,
        sceneIndex,
        isEnd ? (imageBase64 ?? null) : dataUrl,
        isEnd ? dataUrl : (imageEndBase64 ?? null)
      );
    };
    reader.readAsDataURL(file);
    // Reset input so the same file can be re-selected
    e.target.value = "";
  };

  const handleClearFrame = (isEnd: boolean) => {
    if (!onUpdateFrames) return;
    onUpdateFrames(
      clipIndex,
      sceneIndex,
      isEnd ? (imageBase64 ?? null) : null,
      isEnd ? null : (imageEndBase64 ?? null)
    );
  };

  return (
    <div className="bg-gray-100 dark:bg-gray-700 rounded-lg overflow-hidden border border-gray-200 dark:border-gray-600">
      {/* Image/Video Preview */}
      <div className="relative aspect-video bg-gray-200 dark:bg-gray-800">
        {status === "completed" && videoUrl ? (
          // Show video player
          <video
            src={videoUrl}
            controls
            className="w-full h-full object-cover"
            preload="metadata"
          />
        ) : imageBase64 ? (
          // Show storyboard image (S3 URL or base64)
          <Image
            src={
              isUrl(imageBase64)
                ? imageBase64
                : imageBase64.startsWith("data:")
                ? imageBase64
                : `data:image/jpeg;base64,${imageBase64}`
            }
            alt={`Clip ${sceneIndex + 1}-${clipIndex + 1}`}
            fill
            className="object-cover"
            unoptimized
          />
        ) : (
          // No image placeholder
          <div className="absolute inset-0 flex items-center justify-center text-gray-400 dark:text-gray-500">
            <Video size={32} className="opacity-50" />
          </div>
        )}

        {/* Generating overlay */}
        {status === "generating" && (
          <div className="absolute inset-0 bg-black/50 flex items-center justify-center">
            <Loader2 className="w-8 h-8 text-white animate-spin" />
          </div>
        )}

        {/* Retrying overlay */}
        {status === "retrying" && (
          <div className="absolute inset-0 bg-orange-900/50 flex items-center justify-center flex-col gap-1">
            <Loader2 className="w-6 h-6 text-white animate-spin" />
            <span className="text-white text-xs">Retrying...</span>
          </div>
        )}

        {/* Error overlay */}
        {status === "failed" && (
          <div className="absolute inset-0 bg-red-900/50 flex items-center justify-center">
            <AlertCircle className="w-8 h-8 text-white" />
          </div>
        )}
      </div>

      {/* Start / End frame thumbnails */}
      {onUpdateFrames && (
        <div className="grid grid-cols-2 border-t border-gray-200 dark:border-gray-600">
          {/* hidden file inputs */}
          <input
            ref={startFileInputRef}
            type="file"
            accept="image/*"
            className="hidden"
            onChange={(e) => handleFrameFileChange(e, false)}
          />
          <input
            ref={endFileInputRef}
            type="file"
            accept="image/*"
            className="hidden"
            onChange={(e) => handleFrameFileChange(e, true)}
          />

          {/* Start frame cell */}
          <div className="relative group border-r border-gray-200 dark:border-gray-600">
            <button
              type="button"
              onClick={() => startFileInputRef.current?.click()}
              className="relative w-full aspect-video flex items-center justify-center bg-gray-200 dark:bg-gray-800 hover:bg-gray-300 dark:hover:bg-gray-700 transition-colors overflow-hidden"
              title="Upload start frame"
            >
              {imageBase64 ? (
                <Image
                  src={isUrl(imageBase64) ? imageBase64 : imageBase64.startsWith("data:") ? imageBase64 : `data:image/jpeg;base64,${imageBase64}`}
                  alt="Start frame"
                  fill
                  className="object-cover"
                  unoptimized
                />
              ) : (
                <Upload size={12} className="text-gray-400 dark:text-gray-500" />
              )}
              <div className="absolute inset-0 bg-black/0 group-hover:bg-black/30 transition-colors flex items-center justify-center">
                <Upload size={12} className="text-white opacity-0 group-hover:opacity-100 transition-opacity" />
              </div>
            </button>
            {imageBase64 && (
              <button
                type="button"
                onClick={(e) => { e.stopPropagation(); handleClearFrame(false); }}
                className="absolute top-0.5 right-0.5 z-10 w-3.5 h-3.5 bg-black/60 hover:bg-black/80 rounded-full flex items-center justify-center"
                title="Clear start frame"
              >
                <X size={8} className="text-white" />
              </button>
            )}
            <span className="block text-center text-[9px] text-gray-500 dark:text-gray-400 py-0.5 bg-gray-100 dark:bg-gray-700">
              Start
            </span>
          </div>

          {/* End frame cell */}
          <div className="relative group">
            <button
              type="button"
              onClick={() => endFileInputRef.current?.click()}
              className="relative w-full aspect-video flex items-center justify-center bg-gray-200 dark:bg-gray-800 hover:bg-gray-300 dark:hover:bg-gray-700 transition-colors overflow-hidden"
              title="Upload end frame"
            >
              {imageEndBase64 ? (
                <Image
                  src={isUrl(imageEndBase64) ? imageEndBase64 : imageEndBase64.startsWith("data:") ? imageEndBase64 : `data:image/jpeg;base64,${imageEndBase64}`}
                  alt="End frame"
                  fill
                  className="object-cover"
                  unoptimized
                />
              ) : (
                <Upload size={12} className="text-gray-400 dark:text-gray-500" />
              )}
              <div className="absolute inset-0 bg-black/0 group-hover:bg-black/30 transition-colors flex items-center justify-center">
                <Upload size={12} className="text-white opacity-0 group-hover:opacity-100 transition-opacity" />
              </div>
            </button>
            {imageEndBase64 && (
              <button
                type="button"
                onClick={(e) => { e.stopPropagation(); handleClearFrame(true); }}
                className="absolute top-0.5 right-0.5 z-10 w-3.5 h-3.5 bg-black/60 hover:bg-black/80 rounded-full flex items-center justify-center"
                title="Clear end frame"
              >
                <X size={8} className="text-white" />
              </button>
            )}
            <span className="block text-center text-[9px] text-gray-500 dark:text-gray-400 py-0.5 bg-gray-100 dark:bg-gray-700">
              End
            </span>
          </div>
        </div>
      )}

      {/* Info & Actions */}
      <div className="p-2 space-y-2">
        {/* Title and status */}
        <div className="flex items-center justify-between">
          <span className="text-xs font-medium text-gray-700 dark:text-gray-300 truncate">
            {sceneTitle} #{clipIndex + 1}
          </span>
          <StatusBadge status={status} />
        </div>

        {/* Duration selector */}
        {providerDurations && providerDurations.length > 0 && onUpdateDuration && (
          <div className="flex items-center gap-1">
            <span className="text-[9px] text-gray-500 dark:text-gray-400 shrink-0">Duration:</span>
            <div className="flex gap-0.5">
              {providerDurations.map((d) => (
                <button
                  key={d}
                  type="button"
                  onClick={() => onUpdateDuration(clipIndex, sceneIndex, d)}
                  className={`px-1.5 py-0.5 text-[9px] font-medium rounded transition-colors ${
                    customDuration === d
                      ? "bg-[#DB2777] text-white"
                      : "bg-gray-200 dark:bg-gray-600 text-gray-600 dark:text-gray-300 hover:bg-gray-300 dark:hover:bg-gray-500"
                  }`}
                >
                  {d}s
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Error message - show for failed and retrying status */}
        {(status === "failed" || status === "retrying") && error && (
          <p className="text-[10px] text-red-600 dark:text-red-400 line-clamp-2">
            {error}
          </p>
        )}

        {/* Prompt Editor Toggle */}
        <button
          onClick={handleTogglePrompt}
          className="w-full flex items-center justify-between gap-1 py-1 px-2 bg-gray-200 dark:bg-gray-600 hover:bg-gray-300 dark:hover:bg-gray-500 text-gray-700 dark:text-gray-300 text-[10px] font-medium rounded transition-colors"
        >
          <span className="flex items-center gap-1">
            <Edit3 size={12} />
            {customPrompt ? "Custom Prompt" : phrase(dictionary, "prompt", language)}
          </span>
          {isPromptExpanded ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
        </button>

        {/* Expanded Prompt Editor */}
        {isPromptExpanded && (
          <div className="space-y-2">
            <textarea
              value={editedPrompt}
              onChange={handlePromptChange}
              placeholder="Enter video generation prompt..."
              className="w-full h-24 p-2 text-[10px] bg-white dark:bg-gray-800 border border-gray-300 dark:border-gray-600 rounded resize-none focus:outline-none focus:ring-1 focus:ring-[#DB2777]"
            />
            <div className="flex gap-1">
              <button
                onClick={handleSavePrompt}
                className="flex-1 py-1 px-2 bg-gray-500 hover:bg-gray-600 text-white text-[10px] font-medium rounded transition-colors"
              >
                {phrase(dictionary, "sora_save", language)}
              </button>
              {status === "completed" ? (
                <button
                  onClick={handleRegenerateWithPrompt}
                  disabled={isGeneratingAll || !editedPrompt.trim()}
                  className="flex-1 py-1 px-2 bg-orange-500 hover:bg-orange-600 text-white text-[10px] font-medium rounded transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {phrase(dictionary, "sora_clip_regenerate", language)}
                </button>
              ) : (
                <button
                  onClick={handleGenerateWithPrompt}
                  disabled={status === "generating" || status === "retrying" || isGeneratingAll || !editedPrompt.trim()}
                  className="flex-1 py-1 px-2 bg-[#DB2777] hover:bg-[#BE185D] text-white text-[10px] font-medium rounded transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {phrase(dictionary, "generateButton", language)}
                </button>
              )}
            </div>
          </div>
        )}

        {/* Action buttons (only show when prompt editor is collapsed) */}
        {!isPromptExpanded && (
          <div className="flex gap-1">
            {status === "completed" && videoUrl ? (
              <>
                <button
                  onClick={handleDownload}
                  disabled={isDownloading}
                  className="flex-1 flex items-center justify-center gap-1 py-1.5 px-2 bg-gray-600 hover:bg-gray-700 text-white text-xs font-medium rounded transition-colors disabled:opacity-50 disabled:cursor-wait"
                >
                  {isDownloading ? (
                    <Loader2 size={14} className="animate-spin" />
                  ) : (
                    <Download size={14} />
                  )}
                  <span>{phrase(dictionary, "sora_clip_download", language)}</span>
                </button>
                <button
                  onClick={() => onRegenerate(clipIndex, sceneIndex)}
                  disabled={isGeneratingAll}
                  className="flex items-center justify-center gap-1 py-1.5 px-2 bg-orange-500 hover:bg-orange-600 text-white text-xs font-medium rounded transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                  title={phrase(dictionary, "sora_clip_regenerate", language)}
                >
                  <RefreshCw size={14} />
                </button>
              </>
            ) : (
              <button
                onClick={() => onGenerate(clipIndex, sceneIndex)}
                disabled={status === "generating" || status === "retrying" || isGeneratingAll}
                className="flex-1 flex items-center justify-center gap-1 py-1.5 px-2 bg-[#DB2777] hover:bg-[#BE185D] text-white text-xs font-medium rounded transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <Play size={14} />
                <span>{phrase(dictionary, "sora_clip_generate", language)}</span>
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
