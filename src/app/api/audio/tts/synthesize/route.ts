import { NextRequest, NextResponse } from 'next/server';
import { getCurrentSession } from '@/lib/mithrilAuth';
import { synthesizeDialogue } from '@/utils/audio/tts';

import * as Sentry from "@sentry/nextjs";
export const maxDuration = 60;

interface SynthesizeRequest {
  text: string;
  voiceId: string;
  projectId: string;
  sceneIndex: number;
  clipIndex: number;
  apiKey?: string;
}

export async function POST(request: NextRequest): Promise<NextResponse> {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: 'Authentication required' }, { status: 401 });
    }

    const body: SynthesizeRequest = await request.json();
    const { text, voiceId, projectId, sceneIndex, clipIndex, apiKey } = body;

    if (!text || !voiceId || !projectId) {
      return NextResponse.json(
        { error: 'text, voiceId, and projectId are required' },
        { status: 400 }
      );
    }

    const result = await synthesizeDialogue(
      text,
      voiceId,
      projectId,
      sceneIndex,
      clipIndex,
      apiKey
    );

    return NextResponse.json(result);
  } catch (err) {
    Sentry.captureException(err);
    console.error('[audio/tts/synthesize] Error:', err);
    return NextResponse.json(
      { error: err instanceof Error ? err.message : 'TTS synthesis failed' },
      { status: 500 }
    );
  }
}
