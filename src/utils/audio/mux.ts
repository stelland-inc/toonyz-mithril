import ffmpeg from 'fluent-ffmpeg';
import ffmpegStatic from 'ffmpeg-static';
import fs from 'fs';

ffmpeg.setFfmpegPath(ffmpegStatic as string);
import os from 'os';
import path from 'path';
import { randomUUID } from 'crypto';
import { s3Client } from '@/utils/s3';
import { GetObjectCommand, PutObjectCommand } from '@aws-sdk/client-s3';

const VIDEOS_BUCKET_NAME = process.env.VIDEOS_BUCKET_NAME ?? '';

export interface MuxResult {
  muxedS3FileName: string;
  muxedUrl: string;
}

/**
 * Download a file from S3 to a local temp path.
 */
async function downloadFromS3(s3Key: string, localPath: string): Promise<void> {
  const cmd = new GetObjectCommand({
    Bucket: VIDEOS_BUCKET_NAME,
    Key: s3Key,
  });
  const res = await s3Client.send(cmd);
  if (!res.Body) {
    throw new Error(`S3 object ${s3Key} has no body`);
  }
  const bytes = await res.Body.transformToByteArray();
  fs.writeFileSync(localPath, bytes);
}

/**
 * Run FFmpeg to mux video + audio into a single MP4 output file.
 * Returns a promise that resolves when encoding finishes.
 */
function runFfmpegMux(
  videoPath: string,
  audioPath: string,
  outputPath: string
): Promise<void> {
  return new Promise((resolve, reject) => {
    ffmpeg()
      .input(videoPath)
      .input(audioPath)
      .outputOptions([
        '-c:v copy',
        '-c:a aac',
        '-shortest',
        '-movflags +faststart',
      ])
      .output(outputPath)
      .on('end', () => resolve())
      .on('error', (err: Error) => reject(err))
      .run();
  });
}

/**
 * The key a muxed copy is written to (videos bucket). P0-4b: both audio routes check this exact key before any read.
 */
export function muxedVideoKey(projectId: string, sceneIndex: number, clipIndex: number): string {
  return `projects/${projectId}/audio/muxed_s${sceneIndex}_c${clipIndex}.mp4`;
}

/**
 * Mux a video file and an audio file from S3, upload the result back to S3.
 *
 * P0-4b: it reads the two keys it is given without checking them. Each caller (`/api/audio/mux`,
 * `/api/audio/export-with-audio`) checks them, and the output key, with `mayReadVideo` first (`s3Readers.test.ts`).
 *
 * @param videoS3FileName   - S3 key of the source video (MP4)
 * @param audioS3FileName   - S3 key of the audio file (MP3)
 * @param projectId         - Project ID (used as S3 path prefix)
 * @param sceneIndex        - Scene index (used in output S3 key)
 * @param clipIndex         - Clip index (used in output S3 key)
 */
export async function muxVideoAudio(
  videoS3FileName: string,
  audioS3FileName: string,
  projectId: string,
  sceneIndex: number,
  clipIndex: number
): Promise<MuxResult> {
  const id = randomUUID();
  const tmpDir = os.tmpdir();
  const videoPath = path.join(tmpDir, `mux_video_${id}.mp4`);
  const audioPath = path.join(tmpDir, `mux_audio_${id}.mp3`);
  const outputPath = path.join(tmpDir, `mux_out_${id}.mp4`);

  try {
    await Promise.all([
      downloadFromS3(videoS3FileName, videoPath),
      downloadFromS3(audioS3FileName, audioPath),
    ]);

    await runFfmpegMux(videoPath, audioPath, outputPath);

    const outputBuffer = fs.readFileSync(outputPath);
    const muxedS3FileName = muxedVideoKey(projectId, sceneIndex, clipIndex);

    await s3Client.send(
      new PutObjectCommand({
        Bucket: VIDEOS_BUCKET_NAME,
        Key: muxedS3FileName,
        Body: outputBuffer,
        ContentType: 'video/mp4',
      })
    );

    const videosCdn = process.env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT ?? '';
    const muxedUrl = `https://${videosCdn}/${muxedS3FileName}`;

    return { muxedS3FileName, muxedUrl };
  } finally {
    // Clean up temp files (best-effort)
    for (const p of [videoPath, audioPath, outputPath]) {
      try {
        if (fs.existsSync(p)) fs.unlinkSync(p);
      } catch {
        // Ignore cleanup errors
      }
    }
  }
}
