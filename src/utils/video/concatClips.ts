import ffmpeg from 'fluent-ffmpeg';
import ffmpegStatic from 'ffmpeg-static';
import ffprobeInstaller from '@ffprobe-installer/ffprobe';

ffmpeg.setFfmpegPath(ffmpegStatic as string);
ffmpeg.setFfprobePath(ffprobeInstaller.path);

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

interface ClipProbe {
  hasAudio: boolean;
  duration: number;
}

/**
 * Reads whether a clip carries an audio stream, and how long it runs. Both are
 * needed by the concat below: clips without audio get a silent track generated
 * at exactly their own duration, so every concat segment has the same stream
 * layout.
 */
function probeClip(clipPath: string): Promise<ClipProbe> {
  return new Promise((resolve, reject) => {
    ffmpeg.ffprobe(clipPath, (err, data) => {
      if (err) {
        reject(err);
        return;
      }
      const hasAudio = (data.streams ?? []).some((stream) => stream.codec_type === 'audio');
      const duration = Number(data.format?.duration ?? 0);
      resolve({ hasAudio, duration: Number.isFinite(duration) && duration > 0 ? duration : 0 });
    });
  });
}

/**
 * Re-encodes and hard-cuts every clip together in order, keeping audio. Each
 * clip is scaled/padded to a common 1280x720 canvas and its audio resampled to
 * a common 48kHz stereo fltp layout before the concat filter runs, so clips
 * from different providers/resolutions still concatenate cleanly (unlike the
 * concat *demuxer*'s `-c copy`, which requires every input to already share
 * identical codec parameters).
 *
 * Every segment is also forced to 30fps, yuv420p and a common timebase: the
 * concat filter stalls ("More than 1000 frames duplicated", output time barely
 * advancing) when segments arrive with different frame rates or timebases.
 *
 * The concat filter needs every segment to expose the same stream layout, and
 * generated clips aren't guaranteed to carry audio — a clip whose dialogue was
 * never muxed in (#801) has none. Each such clip gets its own `anullsrc` input,
 * cut to that clip's duration, standing in for the missing track. One shared
 * silent input can't serve several clips: a filter label is consumed once.
 */
function runFfmpegConcat(
  clipPaths: string[],
  probes: ClipProbe[],
  outputPath: string
): Promise<void> {
  return new Promise((resolve, reject) => {
    const command = ffmpeg();
    clipPaths.forEach((p) => command.input(p));

    // Silent stand-ins are appended after every real clip input, so the clip
    // inputs keep indices 0..n-1 and these take the indices above them.
    const silentInputIndexByClip = new Map<number, number>();
    let nextInputIndex = clipPaths.length;
    probes.forEach((probe, i) => {
      if (probe.hasAudio) return;
      command
        .input('anullsrc=channel_layout=stereo:sample_rate=48000')
        .inputFormat('lavfi')
        // Without a duration cap anullsrc never ends and the concat filter
        // would wait on that segment forever.
        .inputOptions(['-t', String(probe.duration > 0 ? probe.duration : 0.04)]);
      silentInputIndexByClip.set(i, nextInputIndex);
      nextInputIndex += 1;
    });

    const chains: string[] = [];
    clipPaths.forEach((_, i) => {
      chains.push(
        `[${i}:v]scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p,settb=AVTB[v${i}]`
      );
      const audioInput = probes[i].hasAudio ? `[${i}:a]` : `[${silentInputIndexByClip.get(i)}:a]`;
      chains.push(
        `${audioInput}aresample=async=1,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,asettb=AVTB[a${i}]`
      );
    });

    const concatInputs = clipPaths.map((_, i) => `[v${i}][a${i}]`).join('');
    const filterComplex = `${chains.join(';')};${concatInputs}concat=n=${clipPaths.length}:v=1:a=1[outv][outa]`;

    command
      .complexFilter(filterComplex, ['outv', 'outa'])
      .outputOptions([
        '-c:v libx264',
        '-pix_fmt yuv420p',
        '-c:a aac',
        '-b:a 128k',
        '-ar 48000',
        '-movflags +faststart',
      ])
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
    const probes = await Promise.all(clipPaths.map((p) => probeClip(p)));
    await runFfmpegConcat(clipPaths, probes, outputPath);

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
