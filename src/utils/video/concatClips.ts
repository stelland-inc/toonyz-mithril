import ffmpeg from 'fluent-ffmpeg';
import ffmpegStatic from 'ffmpeg-static';

ffmpeg.setFfmpegPath(ffmpegStatic as string);

import fs from 'fs';
import os from 'os';
import path from 'path';
import { randomUUID } from 'crypto';
import { s3Client } from '@/utils/s3';
import { PutObjectCommand } from '@aws-sdk/client-s3';

const VIDEOS_BUCKET_NAME = process.env.VIDEOS_BUCKET_NAME ?? '';

export interface ConcatResult {
  s3FileName: string;
  url: string;
}

async function downloadUrlToFile(url: string, localPath: string): Promise<void> {
  const res = await fetch(url);
  if (!res.ok) {
    throw new Error(`Failed to download clip (${res.status}): ${url}`);
  }
  const buffer = Buffer.from(await res.arrayBuffer());
  fs.writeFileSync(localPath, buffer);
}

/**
 * Re-encodes and hard-cuts every clip together in order (video only — no
 * audio track, since generated clips aren't guaranteed to have one). Each
 * clip is scaled/padded to a common 1280x720 canvas before the concat filter
 * runs, so clips from different providers/resolutions still concatenate
 * cleanly (unlike the concat *demuxer*'s `-c copy`, which requires every
 * input to already share identical codec parameters).
 */
function runFfmpegConcat(clipPaths: string[], outputPath: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const command = ffmpeg();
    clipPaths.forEach((p) => command.input(p));

    const scaleLabels = clipPaths
      .map((_, i) => `[${i}:v]scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1[v${i}]`)
      .join(';');
    const concatInputs = clipPaths.map((_, i) => `[v${i}]`).join('');
    const filterComplex = `${scaleLabels};${concatInputs}concat=n=${clipPaths.length}:v=1:a=0[outv]`;

    command
      .complexFilter(filterComplex, 'outv')
      .outputOptions(['-c:v libx264', '-pix_fmt yuv420p', '-movflags +faststart'])
      .output(outputPath)
      .on('end', () => resolve())
      .on('error', (err: Error) => reject(err))
      .run();
  });
}

/**
 * Downloads every clip URL (in the given order), concatenates them into a
 * single mp4, and uploads the result to S3. Returns the merged file's S3 key
 * and CDN URL.
 */
export async function concatClipsToSingleVideo(
  clipUrls: string[],
  projectId: string
): Promise<ConcatResult> {
  if (clipUrls.length === 0) {
    throw new Error('No clips to concatenate.');
  }

  const id = randomUUID();
  const tmpDir = os.tmpdir();
  const clipPaths = clipUrls.map((_, i) => path.join(tmpDir, `concat_${id}_${i}.mp4`));
  const outputPath = path.join(tmpDir, `concat_${id}_out.mp4`);

  try {
    await Promise.all(clipUrls.map((url, i) => downloadUrlToFile(url, clipPaths[i])));
    await runFfmpegConcat(clipPaths, outputPath);

    const outputBuffer = fs.readFileSync(outputPath);
    const s3FileName = `projects/${projectId}/trailer/merged_${id}.mp4`;

    await s3Client.send(
      new PutObjectCommand({
        Bucket: VIDEOS_BUCKET_NAME,
        Key: s3FileName,
        Body: outputBuffer,
        ContentType: 'video/mp4',
      })
    );

    const videosCdn = process.env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT ?? '';
    const url = `https://${videosCdn}/${s3FileName}`;

    return { s3FileName, url };
  } finally {
    for (const p of [...clipPaths, outputPath]) {
      try {
        if (fs.existsSync(p)) fs.unlinkSync(p);
      } catch {
        // Best-effort cleanup
      }
    }
  }
}
