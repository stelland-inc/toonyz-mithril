import { NextRequest, NextResponse } from 'next/server';
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from '@/lib/mithrilAuth';
import { correlationHeaders } from '@/lib/observability/correlation';

import * as Sentry from "@sentry/nextjs";

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || 'http://localhost:8000';
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || '';

export const maxDuration = 60;

interface SynthesizeRequest {
  text: string;
  voiceId: string;
  projectId: string;
  sceneIndex: number;
  clipIndex: number;
  apiKey?: string;
}

/**
 * Per-clip TTS preview. Proxies to the backend, which owns the ElevenLabs call
 * so preview shares the account-wide rate-limit slot with the export job and
 * gets its spend recorded — neither happened while this route synthesized here.
 */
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

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/audio-tts/preview`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Internal-Secret': INTERNAL_SERVICE_SECRET,
        'X-User-Id': session.userId,
        'X-User-Email': session.email || '',
        ...correlationHeaders(),
      },
      body: JSON.stringify({
        project_id: projectId,
        scene_index: sceneIndex,
        clip_index: clipIndex,
        text,
        voice_id: voiceId,
        api_key: apiKey,
      }),
    });

    const responseText = await response.text();
    let data: Record<string, unknown>;
    try {
      data = JSON.parse(responseText);
    } catch (error) {
      Sentry.captureException(error);
      return NextResponse.json(
        unreadableBackend(responseText),
        { status: 502 }
      );
    }

    if (!response.ok) {
      return NextResponse.json(
        { error: (data as { detail?: string }).detail || 'TTS synthesis failed' },
        { status: response.status }
      );
    }

    return NextResponse.json({
      s3FileName: data.s3_file_name,
      audioUrl: data.audio_url,
      characterCount: data.character_count,
    });
  } catch (err) {
    Sentry.captureException(err);
    console.error('[audio/tts/synthesize] Error:', err);
    return NextResponse.json(
      { error: err instanceof Error ? err.message : 'TTS synthesis failed' },
      { status: 500 }
    );
  }
}
