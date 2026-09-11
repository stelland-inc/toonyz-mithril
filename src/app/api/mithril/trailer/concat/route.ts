import { NextRequest, NextResponse } from "next/server";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { getWebnovelTrailerClipsByPart, resolveCompletedClipVideoUrl } from "@/components/Mithril/services/firestore/webnovelTrailer";
import { concatClipsToSingleVideo } from "@/utils/video/concatClips";

import * as Sentry from "@sentry/nextjs";
export const maxDuration = 300;

interface ConcatRequest {
  projectId: string;
  partIndices: number[];
}

export async function POST(request: NextRequest): Promise<NextResponse> {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    const body: ConcatRequest = await request.json();
    const { projectId, partIndices } = body;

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

    const orderedUrls: string[] = [];
    clipsByPart.forEach((clips) => {
      [...clips]
        .sort((a, b) => a.sceneIndex - b.sceneIndex || a.clipIndex - b.clipIndex)
        .forEach((clip) => {
          const url = resolveCompletedClipVideoUrl(clip);
          if (url) orderedUrls.push(url);
        });
    });

    if (orderedUrls.length === 0) {
      return NextResponse.json({ error: "No completed clips to merge." }, { status: 400 });
    }

    const result = await concatClipsToSingleVideo(orderedUrls, projectId);

    return NextResponse.json({
      mergedS3FileName: result.s3FileName,
      mergedVideoUrl: result.url,
      clipCount: orderedUrls.length,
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
