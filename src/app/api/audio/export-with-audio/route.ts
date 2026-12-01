import { NextRequest, NextResponse } from 'next/server';
import { getCurrentSession } from '@/lib/mithrilAuth';
import JSZip from 'jszip';
import { s3Client } from '@/utils/s3';
import { GetObjectCommand } from '@aws-sdk/client-s3';
import { processWithConcurrency } from '@/utils/concurrency';
import { synthesizeDialogue, ttsAudioKey } from '@/utils/audio/tts';
import { muxVideoAudio, muxedVideoKey } from '@/utils/audio/mux';
import { mayReadVideo } from '@/lib/proxyReadAccess';
import { attachmentHeader } from '@/lib/downloadName';

import * as Sentry from "@sentry/nextjs";
export const maxDuration = 300;

const VIDEOS_BUCKET_NAME = process.env.VIDEOS_BUCKET_NAME ?? '';
/** At most this many clips per export, refused before any lookup (as the video ZIP's cap). */
const MAX_CLIPS = 200;

interface AudioExportClip {
  sceneIndex: number;
  clipIndex: number;
  videoS3FileName: string;
  dialogueEn?: string;
  voiceId: string;
}

interface AudioExportRequest {
  projectId: string;
  videoApiKey?: string;
  clips: AudioExportClip[];
}

/** Every answer that is not the ZIP: a fixed message, never cached. */
function failure(status: number, error: string) {
  return NextResponse.json({ error }, { status, headers: { 'Cache-Control': 'no-store' } });
}

async function downloadS3ToBuffer(s3Key: string): Promise<Buffer> {
  const cmd = new GetObjectCommand({ Bucket: VIDEOS_BUCKET_NAME, Key: s3Key });
  const res = await s3Client.send(cmd);
  if (!res.Body) throw new Error(`S3 object ${s3Key} has no body`);
  const bytes = await res.Body.transformToByteArray();
  return Buffer.from(bytes);
}

/** A scene or clip index: a non-negative integer, never text. */
function isIndex(value: unknown): value is number {
  return Number.isSafeInteger(value) && (value as number) >= 0;
}

function hasDialogue(clip: AudioExportClip): boolean {
  return typeof clip.dialogueEn === 'string' && clip.dialogueEn.trim().length > 0;
}

/**
 * Every key a clip makes this route read: its video and, when it has dialogue, the speech file and the muxed copy,
 * which are written under the request's project and then read back.
 */
function keysRead(projectId: string, clip: AudioExportClip): string[] {
  const { sceneIndex, clipIndex, videoS3FileName } = clip;
  return hasDialogue(clip)
    ? [videoS3FileName, ttsAudioKey(projectId, sceneIndex, clipIndex), muxedVideoKey(projectId, sceneIndex, clipIndex)]
    : [videoS3FileName];
}

/**
 * P0-4b (Phase 0): a signed-in user exports only videos they may read. Every key the export reads is checked first with
 * the video routes' rule (`mayReadVideo`); when any key is refused, the answer is 403 and nothing is read, synthesized
 * or written.
 */
export async function POST(request: NextRequest): Promise<NextResponse> {
  try {
    const session = await getCurrentSession();
    if (!session) return failure(401, 'Authentication required');

    const body: AudioExportRequest = await request.json();
    const { projectId, videoApiKey, clips } = body ?? ({} as AudioExportRequest);

    if (typeof projectId !== 'string' || !projectId || !Array.isArray(clips) || clips.length === 0) {
      return failure(400, 'projectId and a non-empty clips array are required');
    }
    if (clips.length > MAX_CLIPS) {
      return failure(400, `At most ${MAX_CLIPS} clips per export`);
    }

    // Clips without a video file are skipped, as before.
    const withVideo = clips.filter((clip) => clip && clip.videoS3FileName);
    if (withVideo.some((clip) => typeof clip.videoS3FileName !== 'string' || clip.videoS3FileName.length > 1024)) {
      return failure(400, 'Invalid videoS3FileName');
    }
    // P4b-L1: the indices name the ZIP entries (and the derived keys), so they must be plain counts.
    if (withVideo.some((clip) => !isIndex(clip.sceneIndex) || !isIndex(clip.clipIndex))) {
      return failure(400, 'Invalid sceneIndex or clipIndex');
    }

    const keys = new Set(withVideo.flatMap((clip) => keysRead(projectId, clip)));
    for (const key of keys) {
      if (!(await mayReadVideo(session, key))) {
        console.warn(`[audio-export] refused (no access to one of ${keys.size} files) user=${session.userId}`);
        return failure(403, 'Forbidden');
      }
    }

    const zip = new JSZip();

    await processWithConcurrency(
      withVideo,
      async (clip) => {
        const { sceneIndex, clipIndex, videoS3FileName, dialogueEn, voiceId } = clip;

        let videoBuffer: Buffer;

        if (hasDialogue(clip)) {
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
        // P0-4b: the name holds the page's projectId, so it is sanitized as the video routes' names are.
        'Content-Disposition': attachmentHeader(`${projectId}_audio_export.zip`, 'audio_export.zip'),
        'Content-Length': zipBuffer.byteLength.toString(),
        'X-Content-Type-Options': 'nosniff',
        'Cache-Control': 'private, no-store',
      },
    });
  } catch (err) {
    Sentry.captureException(err);
    console.error('[audio/export-with-audio] Error:', err);
    return failure(500, 'Export failed');
  }
}
