"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Download, Loader2 } from "lucide-react";
import { useMithril } from "../MithrilContext";
import { useToast } from "@/hooks/use-toast";
import { getWebnovelTrailerClips, type WebnovelTrailerClipDocument } from "../services/firestore/webnovelTrailer";
import { updateMetadata } from "../services/firestore";
import { getVoiceConfig } from "../services/firestore/voiceConfig";
import type { DialogueLanguage } from "../services/firestore/types";
import type { Continuity, Scene } from "../StoryboardGenerator/types";
import VideoTimelineEditor from "../VideoTimeline/VideoTimelineEditor";
import ExportDialog from "../VideoTimeline/ExportDialog";
import type { ExportOptions } from "@/utils/video/exportSpec";
import { MOCK_CLIPS, type TimelineClip } from "../VideoTimeline/mockClips";
import { isMockPipelineEnabled } from "../Studio/mockPipeline";
import { useLanguage } from "@/contexts/LanguageContext";

const ACCENT_PALETTE = ["#f97316", "#38bdf8", "#a78bfa", "#4ade80", "#f472b6", "#facc15"];

// Same resolution order as useAudioExport's buildClipList, so the caption
// shown here always matches what the dialogue-language toggle would voice:
// selected language's dialogue first, then the other language, then narration.
function resolveCaption(clip: Continuity | undefined, language: DialogueLanguage): string | undefined {
  if (!clip) return undefined;
  const ko = language === "ko";
  const candidates = [
    ko ? clip.dialogue : clip.dialogueEn,
    ko ? clip.dialogueEn : clip.dialogue,
    ko ? clip.narration : clip.narrationEn,
    ko ? clip.narrationEn : clip.narration,
  ];
  const found = candidates.find((c) => (c ?? "").trim());
  return found?.trim() || undefined;
}

// Keyed the same way mapClipToTimelineClip below keys its TimelineClip id
// (`${partIndex}-${sceneIndex}-${clipIndex}`), so lookups line up directly.
function buildCaptionMap(
  partIndices: number[],
  getScenesForPart: (partIndex: number) => Scene[],
  language: DialogueLanguage
): Map<string, string> {
  const map = new Map<string, string>();
  partIndices.forEach((partIndex) => {
    getScenesForPart(partIndex).forEach((scene, sceneIndex) => {
      (scene.clips ?? []).forEach((clip, clipIndex) => {
        const caption = resolveCaption(clip, language);
        if (caption) map.set(`${partIndex}-${sceneIndex}-${clipIndex}`, caption);
      });
    });
  });
  return map;
}

function mapClipToTimelineClip(
  clip: WebnovelTrailerClipDocument,
  index: number,
  captionMap: Map<string, string>
): TimelineClip | null {
  const variant = clip.selectedVariant ?? "A";
  const videoUrl =
    (variant === "A" && clip.videoRefA) ||
    (variant === "B" && clip.videoRefB) ||
    (variant === "C" && clip.videoRefC) ||
    (variant === "D" && clip.videoRefD) ||
    clip.videoRef ||
    null;
  if (!videoUrl) return null;

  const sourceDuration = Number(clip.length?.replace(/[^0-9]/g, "")) || 5;
  const id = `${clip.partIndex ?? 0}-${clip.sceneIndex}-${clip.clipIndex}`;

  return {
    id,
    s3ClipUrl: videoUrl,
    label: clip.sceneTitle || `Scene ${clip.sceneIndex}.${clip.clipIndex}`,
    accentColor: ACCENT_PALETTE[index % ACCENT_PALETTE.length],
    sourceDuration,
    trimIn: 0,
    trimOut: sourceDuration,
    caption: captionMap.get(id),
  };
}

export default function WebnovelTrailerTimelineReview() {
  const { currentProjectId, isLoading: isContextLoading, getScenesForPart } = useMithril();
  const router = useRouter();
  const { toast } = useToast();
  const { t } = useLanguage();
  const [clips, setClips] = useState<TimelineClip[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [partIndices, setPartIndices] = useState<number[]>([]);
  const [isExporting, setIsExporting] = useState(false);
  const [exportDialogOpen, setExportDialogOpen] = useState(false);
  // The timeline editor's live committed state (order + trim), kept in sync via
  // onClipsChange so Export can send what the user actually did here instead of
  // re-deriving order from Firestore.
  const [editedClips, setEditedClips] = useState<TimelineClip[] | null>(null);
  // Defaults to 'en' so this matches useAudioExport's default until the
  // project's saved voice config (if any) says otherwise.
  const [dialogueLanguage, setDialogueLanguage] = useState<DialogueLanguage>("en");
  const [captionsEnabled, setCaptionsEnabled] = useState(true);

  useEffect(() => {
    if (!currentProjectId) return;
    let cancelled = false;
    void getVoiceConfig(currentProjectId)
      .then((cfg) => {
        if (!cancelled && cfg?.dialogueLanguage) setDialogueLanguage(cfg.dialogueLanguage);
      })
      .catch(() => {
        // Non-fatal: caption language defaults to 'en'
      });
    return () => {
      cancelled = true;
    };
  }, [currentProjectId]);

  useEffect(() => {
    if (isContextLoading || !currentProjectId) return;

    let cancelled = false;
    setClips(null);
    setError(null);

    getWebnovelTrailerClips(currentProjectId)
      .then((docs) => {
        if (cancelled) return;
        const sorted = [...docs].sort((a, b) => {
          const partDiff = (a.partIndex ?? 0) - (b.partIndex ?? 0);
          if (partDiff !== 0) return partDiff;
          if (a.sceneIndex !== b.sceneIndex) return a.sceneIndex - b.sceneIndex;
          return a.clipIndex - b.clipIndex;
        });
        const uniquePartIndices = Array.from(new Set(sorted.map((clip) => clip.partIndex ?? 0))).sort(
          (a, b) => a - b
        );
        const captionMap = buildCaptionMap(uniquePartIndices, getScenesForPart, dialogueLanguage);
        const mapped = sorted
          .map((clip, i) => mapClipToTimelineClip(clip, i, captionMap))
          .filter((c): c is TimelineClip => c !== null);
        setPartIndices(uniquePartIndices);
        // UI/UX preview: with no real clips generated yet, show sample footage
        // in the timeline instead of an empty state, so the flow stays walkable
        // end to end. Only ever kicks in under the local mock pipeline.
        setClips(mapped.length === 0 && isMockPipelineEnabled() ? MOCK_CLIPS : mapped);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Failed to load clips");
      });

    return () => {
      cancelled = true;
    };
  }, [currentProjectId, isContextLoading, dialogueLanguage, getScenesForPart]);

  // Renders the timeline's current clip order (order + trim) into one real mp4
  // on the server and hands off to the completion screen. `timeline` carries
  // exactly what the editor below committed — the concat route uses it as-is
  // instead of re-deriving order from Firestore when present.
  const handleExport = async (exportOptions: ExportOptions) => {
    if (!currentProjectId || partIndices.length === 0) return;
    setIsExporting(true);
    try {
      const response = await fetch("/api/mithril/trailer/concat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          projectId: currentProjectId,
          partIndices,
          timeline: (editedClips ?? clips ?? []).map((c) => ({
            id: c.id,
            trimIn: c.trimIn,
            trimOut: c.trimOut,
            playbackRate: c.playbackRate,
            caption: captionsEnabled ? c.caption : undefined,
            volume: c.volume,
            fadeIn: c.fadeIn,
            fadeOut: c.fadeOut,
          })),
          exportOptions,
        }),
      });
      // A platform timeout (maxDuration=300 on the concat route) or similar
      // infra error returns an HTML/plain-text body instead of JSON, which
      // used to surface as a cryptic "Unexpected token <" parse error.
      const responseText = await response.text();
      let data: { error?: string; warning?: string; mergedVideoUrl?: string; mergedS3FileName?: string; downloadFileName?: string };
      try {
        data = JSON.parse(responseText);
      } catch {
        throw new Error(
          response.status === 504 || !responseText
            ? "Export timed out — the video may be too long to merge in one request."
            : responseText.slice(0, 200)
        );
      }
      if (!response.ok) throw new Error(data.error || "Failed to export video.");

      if (data.warning) {
        toast({
          variant: "destructive",
          title: t("timeline_export_warning_title"),
          description: data.warning,
        });
      }

      await updateMetadata(currentProjectId, { finalVideoUrl: data.mergedVideoUrl });

      // Hand the finished file to the browser right away, in the chosen format.
      if (data.mergedS3FileName) {
        const link = document.createElement("a");
        link.href = `/api/video/download?s3FileName=${encodeURIComponent(data.mergedS3FileName)}&downloadFileName=${encodeURIComponent(data.downloadFileName ?? `trailer.${exportOptions.format}`)}`;
        link.download = data.downloadFileName ?? `trailer.${exportOptions.format}`;
        document.body.appendChild(link);
        link.click();
        link.remove();
      }
      setExportDialogOpen(false);
      router.push(`/mithril/export?projectId=${currentProjectId}`);
    } catch (err) {
      toast({
        variant: "destructive",
        title: t("timeline_export_failed_title"),
        description: err instanceof Error ? err.message : t("timeline_export_failed_desc"),
      });
    } finally {
      setIsExporting(false);
    }
  };

  if (error) {
    return (
      <div className="flex min-h-[40vh] items-center justify-center text-sm text-red-300">{error}</div>
    );
  }

  if (clips === null) {
    return (
      <div className="flex min-h-[40vh] items-center justify-center text-sm text-white/30">Loading clips…</div>
    );
  }

  if (clips.length === 0) {
    return (
      <div className="flex min-h-[40vh] items-center justify-center text-sm text-white/30">
        No completed clips yet — finish generating videos in the previous step first.
      </div>
    );
  }

  return (
    <div className="mx-auto w-full max-w-5xl px-6 py-6 flex flex-col gap-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-4">
          <label className="flex items-center gap-2 text-sm text-white/70">
            <input
              type="checkbox"
              checked={captionsEnabled}
              onChange={(e) => setCaptionsEnabled(e.target.checked)}
              className="h-4 w-4 accent-[#619CD1]"
            />
            {t("trailer_timeline_show_captions")}
          </label>
          <div className="flex items-center gap-1 rounded-md border border-white/10 p-0.5">
            {(["ko", "en"] as const).map((lang) => (
              <button
                key={lang}
                type="button"
                onClick={() => setDialogueLanguage(lang)}
                className={`rounded px-2 py-1 text-xs font-medium transition-colors ${
                  dialogueLanguage === lang ? "bg-white text-black" : "text-white/50 hover:text-white"
                }`}
              >
                {lang === "ko" ? t("trailer_timeline_lang_ko") : "English"}
              </button>
            ))}
          </div>
        </div>
        <button
          type="button"
          onClick={() => setExportDialogOpen(true)}
          disabled={isExporting}
          className="flex items-center gap-2 rounded-lg bg-[#619CD1] hover:bg-[#4A85BA] disabled:opacity-60 disabled:cursor-not-allowed px-4 py-2 text-sm font-semibold text-white transition-colors"
        >
          {isExporting ? <Loader2 size={16} className="animate-spin" /> : <Download size={16} />}
          {isExporting ? t("timeline_exporting") : t("timeline_export")}
        </button>
      </div>
      <ExportDialog
        open={exportDialogOpen}
        isExporting={isExporting}
        onOpenChange={setExportDialogOpen}
        onConfirm={(options) => void handleExport(options)}
      />
      {/* Remounts on language change so newly-fetched captions (dialogueLanguage
          is a dep of the clip-loading effect above) become the editor's seed —
          trim/reorder edits made before a language switch are not preserved. */}
      <VideoTimelineEditor
        key={dialogueLanguage}
        initialClips={clips}
        onClipsChange={setEditedClips}
        captionsEnabled={captionsEnabled}
      />
    </div>
  );
}
