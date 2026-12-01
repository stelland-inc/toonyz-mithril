import { NextRequest, NextResponse } from 'next/server';
import { getCurrentSession } from '@/lib/mithrilAuth';
import { muxVideoAudio, muxedVideoKey } from '@/utils/audio/mux';
import { mayReadVideo } from '@/lib/proxyReadAccess';

import * as Sentry from "@sentry/nextjs";
export const maxDuration = 300;

interface MuxRequest {
  videoS3FileName: string;
  audioS3FileName: string;
  projectId: string;
  sceneIndex: number;
  clipIndex: number;
}

/** Every answer that is not the result: a fixed message, never cached. */
function failure(status: number, error: string) {
  return NextResponse.json({ error }, { status, headers: { 'Cache-Control': 'no-store' } });
}

/**
 * P0-4b (Phase 0): a signed-in user muxes only files they may read. The two keys the mux reads (the video and the
 * audio) and the key it writes the muxed copy to (under the request's project) are checked first with the video
 * routes' rule (`mayReadVideo`); when any is refused, the answer is 403 and nothing is read or written.
 */
export async function POST(request: NextRequest): Promise<NextResponse> {
  try {
    const session = await getCurrentSession();
    if (!session) return failure(401, 'Authentication required');

    const body: MuxRequest = await request.json();
    const { videoS3FileName, audioS3FileName, projectId, sceneIndex, clipIndex } = body ?? ({} as MuxRequest);

    if (!videoS3FileName || !audioS3FileName || !projectId) {
      return failure(400, 'videoS3FileName, audioS3FileName, and projectId are required');
    }
    if ([videoS3FileName, audioS3FileName, projectId].some((value) => typeof value !== 'string' || value.length > 1024)) {
      return failure(400, 'Invalid file name or projectId');
    }

    for (const key of [videoS3FileName, audioS3FileName, muxedVideoKey(projectId, sceneIndex, clipIndex)]) {
      if (!(await mayReadVideo(session, key))) {
        console.warn(`[audio-mux] refused (no access to one of 3 files) user=${session.userId}`);
        return failure(403, 'Forbidden');
      }
    }

    const result = await muxVideoAudio(
      videoS3FileName,
      audioS3FileName,
      projectId,
      sceneIndex,
      clipIndex
    );

    return NextResponse.json({
      muxedVideoS3FileName: result.muxedS3FileName,
      muxedVideoUrl: result.muxedUrl,
    });
  } catch (err) {
    Sentry.captureException(err);
    console.error('[audio/mux] Error:', err);
    return failure(500, 'Mux failed');
  }
}
