"use client";

import { isAdultProject } from "../config/projectTypes";
import { withAdultHeader } from "@/lib/ai/adultRequest";
import { useState, useEffect, useCallback } from "react";
import { ImageIcon, Sparkles, Download, Save, RefreshCw, CheckCircle2 } from "lucide-react";
import { useProject } from "@/contexts/ProjectContext";
import { useToast } from "@/hooks/use-toast";
import { updateMetadata } from "../services/firestore/metadata";
import { recordPromptProvenance } from "../services/firestore/promptProvenance";
import { getMetadata } from "../services/firestore/metadata";
import { uploadThumbnailImage } from "../services/s3/images";
import { scoreCandidates, type ThumbnailClip } from "./utils/thumbnailScoring";
import { Button } from "@/components/shadcnUI/Button";
import { Card } from "@/components/shadcnUI/Card";
import { Textarea } from "@/components/shadcnUI/Textarea";

interface ThumbnailOption {
  base64: string;
  label: string;
  url?: string; // set after S3 upload (on save)
}

export interface ThumbnailCreatorProps {
  projectId: string;
  /** If not provided, an aspect ratio selector is shown inside the component */
  aspectRatio?: "16:9" | "9:16";
  apiKey?: string;
  /** All clips from the pipeline — component scores and picks the best candidates */
  clips: ThumbnailClip[];
}

export default function ThumbnailCreator({
  projectId,
  aspectRatio: aspectRatioProp,
  apiKey,
  clips,
}: ThumbnailCreatorProps) {
  const { toast } = useToast();
  const isAdult = isAdultProject(useProject().currentProject);
  const [internalAspectRatio, setInternalAspectRatio] = useState<"16:9" | "9:16">("16:9");
  const aspectRatio = aspectRatioProp ?? internalAspectRatio;

  const [autoOptions, setAutoOptions] = useState<(ThumbnailOption | null)[]>([]);
  const [autoLoading, setAutoLoading] = useState<boolean[]>([]);
  const [customOptions, setCustomOptions] = useState<ThumbnailOption[]>([]);
  const [isGeneratingCustom, setIsGeneratingCustom] = useState(false);
  const [customPrompt, setCustomPrompt] = useState("");
  const [selectedBase64, setSelectedBase64] = useState<string | null>(null);
  const [savedUrl, setSavedUrl] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [hasGeneratedAuto, setHasGeneratedAuto] = useState(false);

  // Load persisted thumbnail on mount
  useEffect(() => {
    if (!projectId) return;
    getMetadata(projectId).then((meta) => {
      if (meta?.thumbnailRef) setSavedUrl(meta.thumbnailRef);
    }).catch(() => {});
  }, [projectId]);

  const generateSingle = useCallback(async (
    clip: ThumbnailClip,
    label: string,
    index: number
  ): Promise<ThumbnailOption | null> => {
    try {
      const res = await fetch("/api/thumbnail/generate", {
        method: "POST",
        headers: withAdultHeader({ "Content-Type": "application/json" }, isAdult),
        body: JSON.stringify({
          sceneContext: clip.videoPrompt,
          sceneTitle: clip.sceneTitle,
          referenceBase64: clip.imageBase64 ?? null,
          referenceUrl: clip.imageBase64 ? null : (clip.imageUrl ?? null),
          aspectRatio,
          customApiKey: apiKey,
        }),
      });

      const data = await res.json();
      if (!res.ok || data.error) throw new Error(data.error || "Generation failed");

      // #712 — direct routes are the pipeline's only unversioned edge
      // (logAICall is a prod no-op). Best-effort inside the helper.
      await recordPromptProvenance(projectId, data.promptProvenance);
      return { base64: data.imageBase64, label };
    } catch (err) {
      const message = err instanceof Error ? err.message : "Failed";
      toast({ title: `Thumbnail ${index + 1} failed`, description: message, variant: "destructive" });
      return null;
    }
  }, [isAdult, aspectRatio, apiKey, projectId, toast]);

  const handleGenerateAuto = useCallback(async () => {
    if (clips.length === 0) {
      toast({ title: "No clips available", description: "Load clips first before generating thumbnails.", variant: "destructive" });
      return;
    }

    const candidates = scoreCandidates(clips, 3);
    const count = candidates.length;

    setAutoOptions(Array(count).fill(null));
    setAutoLoading(Array(count).fill(true));
    setHasGeneratedAuto(true);
    setSelectedBase64(null);

    // Generate all candidates in parallel
    await Promise.all(
      candidates.map(async (candidate, i) => {
        const label = candidate.sceneTitle || `Scene ${candidate.sceneIndex + 1}`;
        const option = await generateSingle(candidate, label, i);
        setAutoOptions((prev) => {
          const next = [...prev];
          next[i] = option;
          return next;
        });
        setAutoLoading((prev) => {
          const next = [...prev];
          next[i] = false;
          return next;
        });
      })
    );
  }, [clips, generateSingle, toast]);

  const handleGenerateCustom = useCallback(async () => {
    if (!customPrompt.trim()) return;
    setIsGeneratingCustom(true);
    try {
      const bestClip = scoreCandidates(clips, 1)[0] ?? null;
      const res = await fetch("/api/thumbnail/generate", {
        method: "POST",
        headers: withAdultHeader({ "Content-Type": "application/json" }, isAdult),
        body: JSON.stringify({
          sceneContext: "",
          sceneTitle: "Custom",
          referenceBase64: bestClip?.imageBase64 ?? null,
          referenceUrl: bestClip?.imageBase64 ? null : (bestClip?.imageUrl ?? null),
          aspectRatio,
          customPrompt: customPrompt.trim(),
          customApiKey: apiKey,
        }),
      });
      const data = await res.json();
      if (!res.ok || data.error) throw new Error(data.error || "Generation failed");

      // #712 — direct routes are the pipeline's only unversioned edge
      // (logAICall is a prod no-op). Best-effort inside the helper.
      await recordPromptProvenance(projectId, data.promptProvenance);
      setCustomOptions((prev) => [{ base64: data.imageBase64, label: "Custom" }, ...prev]);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Failed";
      toast({ title: "Custom thumbnail failed", description: message, variant: "destructive" });
    } finally {
      setIsGeneratingCustom(false);
    }
  }, [isAdult, customPrompt, aspectRatio, apiKey, projectId, toast]);

  const handleSave = useCallback(async () => {
    if (!selectedBase64 || !projectId) return;
    setIsSaving(true);
    try {
      const url = await uploadThumbnailImage(projectId, selectedBase64, "image/webp");

      // Collect all existing S3 option URLs plus the new one
      const existingOptions = (await getMetadata(projectId))?.thumbnailOptions ?? [];
      const allOptions = Array.from(new Set([...existingOptions, url]));

      await updateMetadata(projectId, { thumbnailRef: url, thumbnailOptions: allOptions });
      setSavedUrl(url);
      toast({ title: "Thumbnail saved", description: "Your thumbnail has been saved." });
    } catch (err) {
      const message = err instanceof Error ? err.message : "Save failed";
      toast({ title: "Save failed", description: message, variant: "destructive" });
    } finally {
      setIsSaving(false);
    }
  }, [selectedBase64, projectId, toast]);

  const handleDownload = useCallback((base64: string, label: string) => {
    const link = document.createElement("a");
    link.href = `data:image/webp;base64,${base64}`;
    link.download = `thumbnail_${label.replace(/\s+/g, "_")}_${Date.now()}.webp`;
    link.click();
  }, []);

  const allOptions = [
    ...autoOptions.map((o, i) => ({ option: o, isLoading: autoLoading[i] ?? false, group: "auto" as const })),
    ...customOptions.map((o) => ({ option: o, isLoading: false, group: "custom" as const })),
  ];

  return (
    <Card className="mt-8 border-gray-200 dark:border-gray-700 rounded-xl p-6 bg-white dark:bg-gray-900">
      <div className="flex items-center gap-2 mb-4 flex-wrap">
        <ImageIcon className="w-5 h-5 text-blue-500" />
        <h3 className="text-base font-semibold text-gray-900 dark:text-gray-100">Thumbnail</h3>
        {savedUrl && (
          <span className="flex items-center gap-1 text-xs text-green-500 ml-2">
            <CheckCircle2 className="w-3.5 h-3.5" /> Saved
          </span>
        )}
        {!aspectRatioProp && (
          <div className="ml-auto flex items-center gap-1 rounded-lg border border-gray-200 dark:border-gray-700 overflow-hidden text-xs">
            {(["16:9", "9:16"] as const).map((r) => (
              <Button
                key={r}
                variant="ghost"
                onClick={() => setInternalAspectRatio(r)}
                className={`h-auto px-3 py-1.5 rounded-none ${
                  internalAspectRatio === r
                    ? "bg-blue-500 text-white hover:bg-blue-500"
                    : "bg-white dark:bg-gray-800 text-gray-600 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-700"
                }`}
              >
                {r}
              </Button>
            ))}
          </div>
        )}
      </div>

      {/* Saved thumbnail preview */}
      {savedUrl && !hasGeneratedAuto && (
        <div className="mb-4">
          <p className="text-xs text-gray-500 dark:text-gray-400 mb-2">Current thumbnail</p>
          <img
            src={savedUrl}
            alt="Saved thumbnail"
            className="h-32 rounded-lg object-cover border border-blue-300"
          />
        </div>
      )}

      {/* Auto-generate button */}
      <Button
        onClick={handleGenerateAuto}
        disabled={autoLoading.some(Boolean)}
        className="h-auto gap-2 px-4 py-2 rounded-lg bg-blue-500 hover:bg-blue-600 disabled:opacity-50 text-sm font-medium mb-5"
      >
        {autoLoading.some(Boolean) ? (
          <RefreshCw className="w-4 h-4 animate-spin" />
        ) : (
          <Sparkles className="w-4 h-4" />
        )}
        {hasGeneratedAuto ? "Regenerate Thumbnails" : "Generate Thumbnails"}
      </Button>

      {/* Options grid */}
      {(hasGeneratedAuto || customOptions.length > 0) && (
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 mb-5">
          {allOptions.map(({ option, isLoading, group }, idx) => {
            const isSelected = option && selectedBase64 === option.base64;
            return (
              <Button
                key={`${group}-${idx}`}
                variant="ghost"
                onClick={() => option && setSelectedBase64(option.base64)}
                disabled={isLoading || !option}
                className={`h-auto p-0 relative rounded-lg overflow-hidden border-2 aspect-video ${
                  isSelected
                    ? "border-blue-500 ring-2 ring-blue-400 hover:bg-transparent"
                    : "border-gray-200 dark:border-gray-700 hover:border-blue-300 hover:bg-transparent"
                } ${isLoading || !option ? "cursor-not-allowed" : "cursor-pointer"}`}
              >
                {isLoading && (
                  <div className="absolute inset-0 flex items-center justify-center bg-gray-100 dark:bg-gray-800">
                    <RefreshCw className="w-5 h-5 animate-spin text-blue-400" />
                  </div>
                )}
                {!isLoading && option && (
                  <>
                    <img
                      src={`data:image/webp;base64,${option.base64}`}
                      alt={option.label}
                      className="w-full h-full object-cover"
                    />
                    <div className="absolute bottom-0 left-0 right-0 bg-black/50 px-2 py-1">
                      <span className="text-white text-xs truncate block">{option.label}</span>
                    </div>
                    {isSelected && (
                      <div className="absolute top-1.5 right-1.5">
                        <CheckCircle2 className="w-4 h-4 text-blue-400 drop-shadow" />
                      </div>
                    )}
                  </>
                )}
                {!isLoading && !option && (
                  <div className="absolute inset-0 flex items-center justify-center bg-gray-100 dark:bg-gray-800 text-xs text-gray-400">
                    Failed
                  </div>
                )}
              </Button>
            );
          })}
        </div>
      )}

      {/* Custom prompt */}
      <div className="mb-4">
        <p className="text-xs font-medium text-gray-600 dark:text-gray-400 mb-1.5">
          Not satisfied? Describe what you want:
        </p>
        <div className="flex gap-2">
          <Textarea
            value={customPrompt}
            onChange={(e) => setCustomPrompt(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) handleGenerateCustom();
            }}
            placeholder='e.g. "Close-up of the main character looking shocked, dramatic lighting"'
            rows={2}
            className="flex-1 resize-none rounded-lg border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 !text-sm text-gray-900 dark:text-gray-100 px-3 py-2 focus-visible:ring-blue-500"
          />
          <Button
            onClick={handleGenerateCustom}
            disabled={isGeneratingCustom || !customPrompt.trim()}
            className="h-auto gap-1.5 px-3 py-2 rounded-lg bg-gray-100 dark:bg-gray-700 hover:bg-gray-200 dark:hover:bg-gray-600 disabled:opacity-50 text-gray-800 dark:text-gray-200 text-sm font-medium self-end"
          >
            {isGeneratingCustom ? (
              <RefreshCw className="w-4 h-4 animate-spin" />
            ) : (
              <Sparkles className="w-4 h-4" />
            )}
            Generate
          </Button>
        </div>
        <p className="text-xs text-gray-400 dark:text-gray-500 mt-1">Tip: Ctrl+Enter to generate</p>
      </div>

      {/* Action buttons */}
      {selectedBase64 && (
        <div className="flex gap-2 pt-3 border-t border-gray-100 dark:border-gray-800">
          <Button
            onClick={handleSave}
            disabled={isSaving}
            className="h-auto gap-1.5 px-4 py-2 rounded-lg bg-blue-500 hover:bg-blue-600 disabled:opacity-50 text-sm font-medium"
          >
            {isSaving ? (
              <RefreshCw className="w-4 h-4 animate-spin" />
            ) : (
              <Save className="w-4 h-4" />
            )}
            Save Thumbnail
          </Button>
          <Button
            onClick={() => {
              const selected = allOptions.find((o) => o.option?.base64 === selectedBase64);
              if (selected?.option) handleDownload(selected.option.base64, selected.option.label);
            }}
            className="h-auto gap-1.5 px-4 py-2 rounded-lg bg-gray-100 dark:bg-gray-700 hover:bg-gray-200 dark:hover:bg-gray-600 text-gray-800 dark:text-gray-200 text-sm font-medium"
          >
            <Download className="w-4 h-4" />
            Download
          </Button>
        </div>
      )}
    </Card>
  );
}