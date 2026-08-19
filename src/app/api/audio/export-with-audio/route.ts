import { NextRequest, NextResponse } from 'next/server';
import { getCurrentSession } from '@/lib/mithrilAuth';
import JSZip from 'jszip';
import { s3Client } from '@/utils/s3';
import { GetObjectCommand } from '@aws-sdk/client-s3';
import { processWithConcurrency } from '@/utils/concurrency';
import { synthesizeDialogue } from '@/utils/audio/tts';
import { muxVideoAudio } from '@/utils/audio/mux';

import * as Sentry from "@sentry/nextjs";
export const maxDuration = 300;

const VIDEOS_BUCKET_NAME = process.env.VIDEOS_BUCKET_NAME ?? '';

interface AudioExportClip {
  sceneIndex: number;
  clipIndex: number;
  videoS3FileName: string;
  dialogueEn?: string;
  sfxS3Key?: string;
  voiceId: string;
}

interface AudioExportRequest {
  projectId: string;
  videoApiKey?: string;
  clips: AudioExportClip[];
}

async function downloadS3ToBuffer(s3Key: string): Promise<Buffer> {
  const cmd = new GetObjectCommand({ Bucket: VIDEOS_BUCKET_NAME, Key: s3Key });
  const res = await s3Client.send(cmd);
  if (!res.Body) throw new Error(`S3 object ${s3Key} has no body`);
  const bytes = await res.Body.transformToByteArray();
  return Buffer.from(bytes);
}

export async function POST(request: NextRequest): Promise<NextResponse> {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: 'Authentication required' }, { status: 401 });
    }

    const body: AudioExportRequest = await request.json();
    const { projectId, videoApiKey, clips } = body;

    if (!projectId || !Array.isArray(clips) || clips.length === 0) {
      return NextResponse.json(
        { error: 'projectId and a non-empty clips array are required' },
        { status: 400 }
      );
    }

    const zip = new JSZip();

    await processWithConcurrency(
      clips,
      async (clip) => {
        const { sceneIndex, clipIndex, videoS3FileName, dialogueEn, voiceId } = clip;
        const hasDialogue = typeof dialogueEn === 'string' && dialogueEn.trim().length > 0;

        if (!videoS3FileName) {
          // Skip clips without a video file
          return;
        }

        let videoBuffer: Buffer;

        if (hasDialogue) {
          try {
            // 1. Synthesize TTS
            const ttsResult = await synthesizeDialogue(
              dialogueEn as string,
              voiceId,
              projectId,
              sceneIndex,
              clipIndex,
              videoApiKey
            );

            // 2. Mux video + audio
            const muxResult = await muxVideoAudio(
              videoS3FileName,
              ttsResult.s3FileName,
              projectId,
              sceneIndex,
              clipIndex
            );

            // 3. Download muxed video
            videoBuffer = await downloadS3ToBuffer(muxResult.muxedS3FileName);
          } catch (err) {
            console.error(
              `[export-with-audio] TTS/mux failed for s${sceneIndex}c${clipIndex}, falling back to original:`,
              err
            );
            // Fall back to original video on error
            videoBuffer = await downloadS3ToBuffer(videoS3FileName);
          }
        } else {
          // No dialogue — use original video
          videoBuffer = await downloadS3ToBuffer(videoS3FileName);
        }

        const fileName = `scene_${sceneIndex + 1}_clip_${clipIndex + 1}.mp4`;
        zip.file(fileName, videoBuffer, { compression: 'STORE' });
      },
      {
        concurrency: 2,
        onError: (error, clip) => {
          console.error(
            `[export-with-audio] Failed clip s${clip.sceneIndex}c${clip.clipIndex}:`,
            error
          );
        },
      }
    );

    const zipBuffer = await zip.generateAsync({
      type: 'arraybuffer',
      compression: 'STORE',
    });

    return new NextResponse(zipBuffer, {
      status: 200,
      headers: {
        'Content-Type': 'application/zip',
        'Content-Disposition': `attachment; filename="${projectId}_audio_export.zip"`,
        'Content-Length': zipBuffer.byteLength.toString(),
      },
    });
  } catch (err) {
    Sentry.captureException(err);
    console.error('[audio/export-with-audio] Error:', err);
    return NextResponse.json(
      { error: err instanceof Error ? err.message : 'Export failed' },
      { status: 500 }
    );
  }
}
