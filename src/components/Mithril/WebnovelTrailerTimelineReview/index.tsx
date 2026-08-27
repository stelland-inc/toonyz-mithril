"use client";

import { useEffect, useState } from "react";
import { useMithril } from "../MithrilContext";
import { getWebnovelTrailerClips, type WebnovelTrailerClipDocument } from "../services/firestore/webnovelTrailer";
import VideoTimelineEditor from "../VideoTimeline/VideoTimelineEditor";
import type { TimelineClip } from "../VideoTimeline/mockClips";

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
  const [clips, setClips] = useState<TimelineClip[] | null>(null);
  const [error, setError] = useState<string | null>(null);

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
        setClips(mapped);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Failed to load clips");
      });

    return () => {
      cancelled = true;
    };
  }, [currentProjectId, isContextLoading]);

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
    <div className="mx-auto w-full max-w-5xl px-6 py-6">
      <VideoTimelineEditor initialClips={clips} />
    </div>
  );
}
