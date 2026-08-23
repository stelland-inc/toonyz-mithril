import { NextRequest, NextResponse } from 'next/server';
import { getCurrentSession } from '@/lib/mithrilAuth';
import { muxVideoAudio } from '@/utils/audio/mux';

import * as Sentry from "@sentry/nextjs";
export const maxDuration = 300;

interface MuxRequest {
  videoS3FileName: string;
  audioS3FileName: string;
  projectId: string;
  sceneIndex: number;
  clipIndex: number;
}

export async function POST(request: NextRequest): Promise<NextResponse> {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: 'Authentication required' }, { status: 401 });
    }

    const body: MuxRequest = await request.json();
    const { videoS3FileName, audioS3FileName, projectId, sceneIndex, clipIndex } = body;

    if (!videoS3FileName || !audioS3FileName || !projectId) {
      return NextResponse.json(
        { error: 'videoS3FileName, audioS3FileName, and projectId are required' },
        { status: 400 }
      );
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
    return NextResponse.json(
      { error: err instanceof Error ? err.message : 'Mux failed' },
      { status: 500 }
    );
  }
}
