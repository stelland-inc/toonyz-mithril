import { NextRequest, NextResponse } from "next/server";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { getWebnovelTrailerClipsByPart, resolveCompletedClipVideoUrl, type WebnovelTrailerClipDocument } from "@/components/Mithril/services/firestore/webnovelTrailer";
import { concatClipsToSingleVideo, type ClipInput } from "@/utils/video/concatClips";
import { normalizeExportOptions, formatSpec } from "@/utils/video/exportSpec";

import * as Sentry from "@sentry/nextjs";
export const maxDuration = 300;

interface ConcatRequest {
  projectId: string;
  partIndices: number[];
  /** The timeline editor's committed clip order + trim (VideoTimelineEditor's
   *  `onClipsChange`), in the exact order to render. When present, this
   *  REPLACES the default sceneIndex/clipIndex sort below — reordering/trimming
   *  done in the editor is honored instead of discarded. `id` matches the
   *  `${partIndex}-${sceneIndex}-${clipIndex}` format `mapClipToTimelineClip`
   *  produces, optionally suffixed with `#...` (split/duplicate) which is
   *  stripped before parsing. */
  timeline?: Array<{
    id: string;
    trimIn: number;
    trimOut: number;
    playbackRate?: number;
    caption?: string;
    volume?: number;
    fadeIn?: number;
    fadeOut?: number;
  }>;
  /** Output container / canvas: `{ format: 'mp4' | 'mov', aspect, resolution }`. Invalid or missing fields use defaults. */
  exportOptions?: unknown;
}

export async function POST(request: NextRequest): Promise<NextResponse> {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    const body: ConcatRequest = await request.json();
    const { projectId, partIndices, timeline } = body;
    const exportOptions = normalizeExportOptions(body.exportOptions);

    if (!projectId || !Array.isArray(partIndices) || partIndices.length === 0) {
      return NextResponse.json(
        { error: "projectId and a non-empty partIndices array are required" },
        { status: 400 }
      );
    }

    const sortedParts = [...partIndices].sort((a, b) => a - b);
    const clipsByPart = await Promise.all(
      sortedParts.map((partIndex) => getWebnovelTrailerClipsByPart(projectId, partIndex))
    );

    let orderedClips: ClipInput[];
    // Total clips the request actually asked for, so a URL-resolution miss
    // (clip never finished rendering, or its video doc is missing) can be
    // surfaced as a warning instead of silently shrinking the merged output
    // with no indication anything was dropped.
    const requestedClipCount = timeline && timeline.length > 0
      ? timeline.length
      : clipsByPart.reduce((sum, clips) => sum + clips.length, 0);

    if (timeline && timeline.length > 0) {
      // Honor the timeline editor's committed order/trim exactly, instead of
      // re-sorting by sceneIndex/clipIndex — this is what makes reordering and
      // trimming done in WebnovelTrailerTimelineReview actually reach the file.
      const clipByKey = new Map<string, WebnovelTrailerClipDocument>();
      clipsByPart.flat().forEach((clip) => {
        clipByKey.set(`${clip.partIndex ?? 0}-${clip.sceneIndex}-${clip.clipIndex}`, clip);
      });

      orderedClips = timeline
        .map((entry): ClipInput | null => {
          // Strip a split/duplicate suffix (`#a`, `#copy...`) before lookup —
          // several timeline entries can point at the same source clip.
          const key = entry.id.split('#')[0];
          const clip = clipByKey.get(key);
          const url = clip ? resolveCompletedClipVideoUrl(clip) : null;
          return url
            ? {
                url,
                trimIn: entry.trimIn,
                trimOut: entry.trimOut,
                playbackRate: entry.playbackRate,
                caption: entry.caption,
                volume: entry.volume,
                fadeIn: entry.fadeIn,
                fadeOut: entry.fadeOut,
              }
            : null;
        })
        .filter((c): c is ClipInput => c !== null);
    } else {
      orderedClips = [];
      clipsByPart.forEach((clips) => {
        [...clips]
          .sort((a, b) => a.sceneIndex - b.sceneIndex || a.clipIndex - b.clipIndex)
          .forEach((clip) => {
            const url = resolveCompletedClipVideoUrl(clip);
            if (url) orderedClips.push({ url });
          });
      });
    }

    if (orderedClips.length === 0) {
      return NextResponse.json({ error: "No completed clips to merge." }, { status: 400 });
    }

    const result = await concatClipsToSingleVideo(orderedClips, projectId, exportOptions);

    const droppedCount = requestedClipCount - orderedClips.length;
    if (droppedCount > 0) {
      console.warn(
        `[mithril/trailer/concat] ${droppedCount} of ${requestedClipCount} clip(s) had no resolved video URL and were skipped.`
      );
    }

    return NextResponse.json({
      mergedS3FileName: result.s3FileName,
      mergedVideoUrl: result.url,
      format: exportOptions.format,
      downloadFileName: `trailer.${formatSpec(exportOptions.format).extension}`,
      clipCount: orderedClips.length,
      ...(droppedCount > 0 ? { warning: `${droppedCount} clip(s) were not finished and were skipped from the merge.` } : {}),
    });
  } catch (err) {
    Sentry.captureException(err);
    console.error("[mithril/trailer/concat] Error:", err);
    return NextResponse.json(
      { error: err instanceof Error ? err.message : "Failed to merge clips." },
      { status: 500 }
    );
  }
}
