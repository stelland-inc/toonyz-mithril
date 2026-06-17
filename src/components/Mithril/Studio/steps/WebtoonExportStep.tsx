"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Loader2,
  Download,
  CheckCircle2,
  Film,
  AlertTriangle,
} from "lucide-react";
import type { GuidedStepProps } from "./types";
import { useMithril } from "../../MithrilContext";
import { getI2VVideoClips } from "../../services/firestore/i2vVideo";
import { useProject } from "@/contexts/ProjectContext";
import { DEFAULT_GUIDED_ASPECT, type GuidedAspectRatio } from "../guidedConfig";

/**
 * Guided webtoon export step (terminal). Lists every completed video from the
 * project's i2vVideo clips collection and offers per-video download plus a
 * "Download all (ZIP)" action.
 *
 * This is the LAST step for the image-guided flow: the shell's Next is a
 * disabled finish action, and this step NEVER calls onNext(). No generation
 * happens here — videos are produced in the WebtoonVideo step.
 *
 * Differences from ExportStep:
 * - Reads from getI2VVideoClips (i2vVideo collection) instead of getVideoClips.
 * - Maps c.videoRef → videoUrl (I2VVideoClipDocument uses videoRef, not videoUrl).
 * - No audio export section.
 */

interface ExportClip {
  sceneIndex: number;
  clipIndex: number;
  sceneTitle: string;
  videoUrl: string;
  s3FileName: string | null;
}

export default function WebtoonExportStep(props: GuidedStepProps) {
  void props; // terminal step — never advances

  const { currentProjectId, isLoading: projectLoading } = useMithril();
  const { currentProject } = useProject();
  const aspectRatio: GuidedAspectRatio =
    currentProject?.guidedSettings?.aspectRatio ?? DEFAULT_GUIDED_ASPECT;

  const [loading, setLoading] = useState(true);
  const [clips, setClips] = useState<ExportClip[]>([]);
  const [zipping, setZipping] = useState(false);
  const [zipError, setZipError] = useState<string | null>(null);

  // Load completed videos from the i2vVideo clip collection.
  useEffect(() => {
    if (projectLoading) return;
    const projectId = currentProjectId;
    if (!projectId) {
      setLoading(false);
      return;
    }

    let cancelled = false;
    setLoading(true);
    void (async () => {
      try {
        const saved = await getI2VVideoClips(projectId);
        const completed: ExportClip[] = saved
          .filter((c) => c.status === "completed" && c.videoRef)
          .map((c) => ({
            sceneIndex: c.sceneIndex,
            clipIndex: c.clipIndex,
            sceneTitle: c.sceneTitle || `Scene ${c.sceneIndex + 1}`,
            videoUrl: c.videoRef as string,
            s3FileName: c.s3FileName ?? null,
          }));
        if (!cancelled) setClips(completed);
      } catch {
        if (!cancelled) setClips([]);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [projectLoading, currentProjectId]);

  const downloadAll = useCallback(async () => {
    const zippable = clips.filter((c) => c.s3FileName);
    if (zippable.length === 0) return;

    setZipping(true);
    setZipError(null);
    try {
      const zipFileName = `webtoon_videos_${Date.now()}.zip`;
      const response = await fetch("/api/video/zip", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          clips: zippable.map((c) => ({
            s3FileName: c.s3FileName,
            sceneIndex: c.sceneIndex,
            clipIndex: c.clipIndex,
          })),
          zipFileName,
        }),
      });
      if (!response.ok) {
        throw new Error("Failed to create ZIP");
      }

      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = zipFileName;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
    } catch (err) {
      setZipError(
        err instanceof Error ? err.message : "Failed to download ZIP.",
      );
    } finally {
      setZipping(false);
    }
  }, [clips]);

  const completedCount = clips.length;
  const hasZippable = clips.some((c) => c.s3FileName);

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 py-16 text-center m-6">
        <Loader2 className="animate-spin text-[#619CD1]" size={28} />
        <p className="text-sm text-gray-500 dark:text-gray-400">Loading…</p>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4 p-6">
      {/* ── Summary ── */}
      {completedCount > 0 ? (
        <div className="flex flex-col gap-3 rounded-xl border border-[#619CD1]/40 bg-[#619CD1]/5 p-5">
          <div className="flex items-center gap-2 text-[#619CD1]">
            <CheckCircle2 size={20} />
            <h3 className="text-sm font-semibold">
              Your video is ready — {completedCount} clip
              {completedCount === 1 ? "" : "s"} generated
            </h3>
          </div>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Download individual clips below, or grab everything in one ZIP.
          </p>
          <div className="flex justify-start">
            <button
              type="button"
              onClick={() => void downloadAll()}
              disabled={zipping || !hasZippable}
              className="flex items-center gap-2 rounded-md bg-[#619CD1] px-5 py-2 text-sm font-medium text-white transition-colors hover:bg-[#4A84BA] disabled:cursor-not-allowed disabled:opacity-50"
            >
              {zipping ? (
                <>
                  <Loader2 className="animate-spin" size={16} /> Preparing ZIP…
                </>
              ) : (
                <>
                  <Download size={16} /> Download all (ZIP)
                </>
              )}
            </button>
          </div>
          {zipError && (
            <div className="flex items-center gap-2 text-xs text-red-400">
              <AlertTriangle size={14} /> {zipError}
            </div>
          )}
        </div>
      ) : (
        <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
          <AlertTriangle size={16} className="shrink-0" />
          <span>
            No finished videos yet — return to the Video step to generate them.
          </span>
        </div>
      )}

      {/* ── Per-video grid ── */}
      {completedCount > 0 && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {clips.map((clip) => (
            <div
              key={`${clip.sceneIndex}-${clip.clipIndex}`}
              className="flex flex-col gap-2 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 p-3"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="truncate text-xs font-medium text-gray-700 dark:text-gray-300">
                  {clip.sceneTitle} · Cut {clip.clipIndex + 1}
                </span>
                <Film size={14} className="shrink-0 text-gray-400" />
              </div>
              <div className={`${aspectRatio === "9:16" ? "aspect-[9/16]" : "aspect-video"} w-full overflow-hidden rounded-lg bg-gray-200 dark:bg-gray-800`}>
                <video
                  controls
                  src={clip.videoUrl}
                  className="h-full w-full object-cover"
                />
              </div>
              <a
                href={clip.videoUrl}
                download={`scene_${clip.sceneIndex + 1}_clip_${
                  clip.clipIndex + 1
                }.mp4`}
                className="flex items-center justify-center gap-1.5 rounded-md border border-gray-300 px-2 py-1.5 text-xs font-medium text-gray-600 transition-colors hover:bg-gray-100 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-800"
              >
                <Download size={13} /> Download
              </a>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
