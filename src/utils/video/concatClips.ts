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
import {
  DEFAULT_EXPORT_OPTIONS,
  canvasSize,
  formatSpec,
  videoFadeFilter,
  audioLevelFilter,
  type ExportOptions,
} from './exportSpec';

const VIDEOS_BUCKET_NAME = process.env.VIDEOS_BUCKET_NAME ?? '';

export interface ConcatResult {
  s3FileName: string;
  url: string;
}

export interface ClipInput {
  url: string;
  /** Seconds into the source file to start/stop at. Both omitted = full clip. */
  trimIn?: number;
  trimOut?: number;
  /** Playback speed multiplier, 0.5-2.0 (a single ffmpeg `atempo` filter only
   *  covers that range cleanly). Omitted/1 = normal speed. */
  playbackRate?: number;
  /** Subtitle text burned into this clip's segment of the output, bottom-center. */
  caption?: string;
  /** Audio gain, 0 (mute) - 2. Omitted = 1. */
  volume?: number;
  /** Fade-in / fade-out length in seconds (video and audio). Omitted/0 = none. */
  fadeIn?: number;
  fadeOut?: number;
}

// Bundled separately from the app's UI fonts (which ship as .woff2) because
// ffmpeg's drawtext needs a file libfreetype can open directly, and the
// ffmpeg-static binary isn't built against fontconfig to fall back on a
// system font.
const CAPTION_FONT_PATH = path.join(process.cwd(), 'public', 'fonts', 'NotoSansKR-Variable.ttf');

// drawtext has no auto-wrap, so long dialogue is pre-wrapped into lines here —
// a plain character-count heuristic, not word-aware line-breaking, but good
// enough to keep a caption from running off the 1280px-wide canvas.
export function wrapCaptionText(text: string, maxCharsPerLine = 28): string {
  const words = text.trim().split(/\s+/);
  const lines: string[] = [];
  let current = '';
  for (const word of words) {
    const candidate = current ? `${current} ${word}` : word;
    if (candidate.length > maxCharsPerLine && current) {
      lines.push(current);
      current = word;
    } else {
      current = candidate;
    }
  }
  if (current) lines.push(current);
  return lines.join('\n');
}

// A Windows absolute path's drive-letter colon breaks this ffmpeg build's
// drawtext option parsing outright — `fontfile=C:\...` (escaped or not) makes
// it report "Both text and text file provided" and abort, regardless of
// backslash/colon escaping style. Passing the path relative to the server
// process's cwd instead sidesteps the colon entirely (and is a no-op concern
// on POSIX, which has no drive letters to begin with).
function toFfmpegFilterPath(absolutePath: string): string {
  return path.relative(process.cwd(), absolutePath).replace(/\\/g, '/');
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
export function runFfmpegConcat(
  clipPaths: string[],
  probes: ClipProbe[],
  outputPath: string,
  trims: Array<{ trimIn?: number; trimOut?: number; playbackRate?: number; volume?: number; fadeIn?: number; fadeOut?: number }>,
  captions: Array<string | undefined>,
  // Caller-assigned, deterministic paths (one per clip, only written for clips
  // that have a caption) — computed upfront in concatClipsToSingleVideo, same
  // as clipPaths/outputPath, so they're covered by that function's cleanup
  // even when this call rejects partway through.
  captionFilePaths: Array<string | null>,
  options: ExportOptions = DEFAULT_EXPORT_OPTIONS
): Promise<void> {
  const { width, height } = canvasSize(options.aspect, options.resolution);
  const format = formatSpec(options.format);
  // drawtext's `textfile` reads its content at filter init, so Korean/quote/
  // colon-heavy dialogue never has to be escaped into the filtergraph string.
  const captionFileByClipIndex = new Map<number, string>();
  captions.forEach((caption, i) => {
    const filePath = captionFilePaths[i];
    if (!caption || !filePath) return;
    // Portrait canvases are narrower, so wrap earlier to keep the caption inside the frame.
    // A Latin letter is about half as wide as a Hangul one, so a wide picture takes the usual 42 (as video_cut.py).
    const wide = /[\u1100-\u11ff\u3000-\u9fff\uac00-\ud7a3\uff00-\uffef]/.test(caption) ? 28 : 42;
    const maxChars = options.aspect === '9:16' ? 16 : options.aspect === '1:1' ? 22 : wide;
    fs.writeFileSync(filePath, wrapCaptionText(caption, maxChars), 'utf-8');
    captionFileByClipIndex.set(i, filePath);
  });

  return new Promise((resolve, reject) => {
    const command = ffmpeg();
    clipPaths.forEach((p, i) => {
      command.input(p);
      const { trimIn, trimOut } = trims[i] ?? {};
      // `.seekInput()`/`.inputOptions()` here attach to the input just added
      // above, same as the anullsrc inputs' own inputOptions() calls below.
      // Trim is always expressed in the SOURCE's own time, unaffected by
      // playbackRate below (which only stretches/compresses after the cut).
      if (trimIn !== undefined) command.seekInput(trimIn);
      if (trimIn !== undefined && trimOut !== undefined) {
        command.inputOptions(['-t', String(Math.max(0, trimOut - trimIn))]);
      }
    });

    // Trim-aware duration per clip — the silent-audio stand-in below must match
    // the TRIMMED, RATE-ADJUSTED length, or the video and its generated silent
    // track would end up different durations.
    const effectiveDurations = probes.map((probe, i) => {
      const { trimIn, trimOut, playbackRate } = trims[i] ?? {};
      const trimmed =
        trimIn !== undefined && trimOut !== undefined ? Math.max(0, trimOut - trimIn) : probe.duration;
      return trimmed / (playbackRate ?? 1);
    });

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
        .inputOptions(['-t', String(effectiveDurations[i] > 0 ? effectiveDurations[i] : 0.04)]);
      silentInputIndexByClip.set(i, nextInputIndex);
      nextInputIndex += 1;
    });

    const chains: string[] = [];
    clipPaths.forEach((_, i) => {
      const rate = trims[i]?.playbackRate ?? 1;
      // setpts scales presentation timestamps — dividing by rate is what
      // actually speeds up (rate>1) or slows down (rate<1) playback.
      const rateVideoFilter = rate !== 1 ? `,setpts=${(1 / rate).toFixed(6)}*PTS` : '';
      const captionFile = captionFileByClipIndex.get(i);
      const captionFilter = captionFile
        ? `,drawtext=fontfile=${toFfmpegFilterPath(CAPTION_FONT_PATH)}:textfile=${toFfmpegFilterPath(captionFile)}:fontsize=${Math.round((42 * height) / 720)}:fontcolor=white:line_spacing=6:box=1:boxcolor=black@0.55:boxborderw=${Math.round((14 * height) / 720)}:x=(w-text_w)/2:y=h-th-${Math.round((60 * height) / 720)}`
        : '';
      chains.push(
        `[${i}:v]scale=${width}:${height}:force_original_aspect_ratio=decrease,pad=${width}:${height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p,settb=AVTB${rateVideoFilter}${videoFadeFilter(trims[i]?.fadeIn, trims[i]?.fadeOut, effectiveDurations[i])}${captionFilter}[v${i}]`
      );
      const audioInput = probes[i].hasAudio ? `[${i}:a]` : `[${silentInputIndexByClip.get(i)}:a]`;
      // atempo only accepts 0.5-2.0 in one filter instance — enforced upstream
      // (MIN/MAX_PLAYBACK_RATE) so a single filter always suffices here.
      const rateAudioFilter = rate !== 1 ? `,atempo=${rate.toFixed(6)}` : '';
      chains.push(
        `${audioInput}aresample=async=1,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,asettb=AVTB${rateAudioFilter}${audioLevelFilter(trims[i]?.volume, trims[i]?.fadeIn, trims[i]?.fadeOut, effectiveDurations[i])}[a${i}]`
      );
    });

    const concatInputs = clipPaths.map((_, i) => `[v${i}][a${i}]`).join('');
    const filterComplex = `${chains.join(';')};${concatInputs}concat=n=${clipPaths.length}:v=1:a=1[outv][outa]`;

    command
      .complexFilter(filterComplex, ['outv', 'outa'])
      .outputOptions([
        '-c:v libx264',
        '-preset veryfast',
        '-pix_fmt yuv420p',
        '-c:a aac',
        '-b:a 128k',
        '-ar 48000',
        '-movflags +faststart',
      ])
      .format(format.muxer)
      .output(outputPath)
      .on('end', () => resolve())
      .on('error', (err: Error) => reject(err))
      .run();
  });
}

/**
 * Downloads every clip (in the given order), concatenates them into a single
 * mp4 or mov (per `options.format`) — trimming each to its own `trimIn`/`trimOut` when given — and uploads
 * the result to S3. Returns the merged file's S3 key and CDN URL.
 */
export async function concatClipsToSingleVideo(
  clips: ClipInput[],
  projectId: string,
  options: ExportOptions = DEFAULT_EXPORT_OPTIONS
): Promise<ConcatResult> {
  if (clips.length === 0) {
    throw new Error('No clips to concatenate.');
  }

  const id = randomUUID();
  const tmpDir = os.tmpdir();
  const clipPaths = clips.map((_, i) => path.join(tmpDir, `concat_${id}_${i}.mp4`));
  const format = formatSpec(options.format);
  const outputPath = path.join(tmpDir, `concat_${id}_out.${format.extension}`);
  const captionFilePaths = clips.map((c, i) => (c.caption ? path.join(tmpDir, `caption_${id}_${i}.txt`) : null));

  try {
    await Promise.all(clips.map((c, i) => downloadUrlToFile(c.url, clipPaths[i])));
    const probes = await Promise.all(clipPaths.map((p) => probeClip(p)));
    const trims = clips.map((c) => ({
      trimIn: c.trimIn,
      trimOut: c.trimOut,
      playbackRate: c.playbackRate,
      volume: c.volume,
      fadeIn: c.fadeIn,
      fadeOut: c.fadeOut,
    }));
    const captions = clips.map((c) => c.caption);
    await runFfmpegConcat(clipPaths, probes, outputPath, trims, captions, captionFilePaths, options);

    const outputBuffer = fs.readFileSync(outputPath);
    const s3FileName = `projects/${projectId}/trailer/merged_${id}.${format.extension}`;

    await s3Client.send(
      new PutObjectCommand({
        Bucket: VIDEOS_BUCKET_NAME,
        Key: s3FileName,
        Body: outputBuffer,
        ContentType: format.contentType,
      })
    );

    const videosCdn = process.env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT ?? '';
    const url = `https://${videosCdn}/${s3FileName}`;

    return { s3FileName, url };
  } finally {
    for (const p of [...clipPaths, outputPath, ...captionFilePaths.filter((p): p is string => p !== null)]) {
      try {
        if (fs.existsSync(p)) fs.unlinkSync(p);
      } catch {
        // Best-effort cleanup
      }
    }
  }
}
