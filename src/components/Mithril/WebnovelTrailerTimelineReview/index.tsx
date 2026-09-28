"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Download, Loader2 } from "lucide-react";
import { useMithril } from "../MithrilContext";
import { useToast } from "@/hooks/use-toast";
import { getWebnovelTrailerClips, type WebnovelTrailerClipDocument } from "../services/firestore/webnovelTrailer";
import { updateMetadata } from "../services/firestore";
import VideoTimelineEditor from "../VideoTimeline/VideoTimelineEditor";
import { MOCK_CLIPS, type TimelineClip } from "../VideoTimeline/mockClips";
import { isMockPipelineEnabled } from "../Studio/mockPipeline";
import { useLanguage } from "@/contexts/LanguageContext";

const ACCENT_PALETTE = ["#f97316", "#38bdf8", "#a78bfa", "#4ade80", "#f472b6", "#facc15"];

function mapClipToTimelineClip(clip: WebnovelTrailerClipDocument, index: number): TimelineClip | null {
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

  return {
    id: `${clip.partIndex ?? 0}-${clip.sceneIndex}-${clip.clipIndex}`,
    s3ClipUrl: videoUrl,
    label: clip.sceneTitle || `Scene ${clip.sceneIndex}.${clip.clipIndex}`,
    accentColor: ACCENT_PALETTE[index % ACCENT_PALETTE.length],
    sourceDuration,
    trimIn: 0,
    trimOut: sourceDuration,
  };
}

export default function WebnovelTrailerTimelineReview() {
  const { currentProjectId, isLoading: isContextLoading } = useMithril();
  const router = useRouter();
  const { toast } = useToast();
  const { t } = useLanguage();
  const [clips, setClips] = useState<TimelineClip[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [partIndices, setPartIndices] = useState<number[]>([]);
  const [isExporting, setIsExporting] = useState(false);
  // The timeline editor's live committed state (order + trim), kept in sync via
  // onClipsChange so Export can send what the user actually did here instead of
  // re-deriving order from Firestore.
  const [editedClips, setEditedClips] = useState<TimelineClip[] | null>(null);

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
        const mapped = sorted
          .map((clip, i) => mapClipToTimelineClip(clip, i))
          .filter((c): c is TimelineClip => c !== null);
        setPartIndices(Array.from(new Set(sorted.map((clip) => clip.partIndex ?? 0))).sort((a, b) => a - b));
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
  }, [currentProjectId, isContextLoading]);

  // Renders the timeline's current clip order (order + trim) into one real mp4
  // on the server and hands off to the completion screen. `timeline` carries
  // exactly what the editor below committed — the concat route uses it as-is
  // instead of re-deriving order from Firestore when present.
  const handleExport = async () => {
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
          })),
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Failed to export video.");

      await updateMetadata(currentProjectId, { finalVideoUrl: data.mergedVideoUrl });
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
      <div className="flex justify-end">
        <button
          type="button"
          onClick={() => void handleExport()}
          disabled={isExporting}
          className="flex items-center gap-2 rounded-lg bg-[#619CD1] hover:bg-[#4A85BA] disabled:opacity-60 disabled:cursor-not-allowed px-4 py-2 text-sm font-semibold text-white transition-colors"
        >
          {isExporting ? <Loader2 size={16} className="animate-spin" /> : <Download size={16} />}
          {isExporting ? t("timeline_exporting") : t("timeline_export")}
        </button>
      </div>
      <VideoTimelineEditor initialClips={clips} onClipsChange={setEditedClips} />
    </div>
  );
}
