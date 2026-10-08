// Pure helpers shared by the timeline Export dialog (client) and the concat
// route / ffmpeg runner (server). No Node or browser APIs here.

export type ExportFormat = 'mp4' | 'mov';
export type ExportAspect = '16:9' | '9:16' | '1:1';
/** Short side of the canvas in pixels: 720 -> 1280x720, 1080 -> 1920x1080 (16:9). */
export type ExportResolution = 720 | 1080;

export interface ExportOptions {
  format: ExportFormat;
  aspect: ExportAspect;
  resolution: ExportResolution;
}

export const DEFAULT_EXPORT_OPTIONS: ExportOptions = { format: 'mp4', aspect: '16:9', resolution: 720 };

export const EXPORT_FORMATS: ExportFormat[] = ['mp4', 'mov'];
export const EXPORT_ASPECTS: ExportAspect[] = ['16:9', '9:16', '1:1'];
export const EXPORT_RESOLUTIONS: ExportResolution[] = [720, 1080];

export const MIN_CLIP_VOLUME = 0;
export const MAX_CLIP_VOLUME = 2;
/** Fade length used by the editor's one-click fade toggle. */
export const DEFAULT_FADE_SEC = 0.5;

/** Validates untrusted input (request body) and falls back to defaults per field. */
export function normalizeExportOptions(raw: unknown): ExportOptions {
  const o = (raw && typeof raw === 'object' ? raw : {}) as Record<string, unknown>;
  const format = EXPORT_FORMATS.find((f) => f === o.format) ?? DEFAULT_EXPORT_OPTIONS.format;
  const aspect = EXPORT_ASPECTS.find((a) => a === o.aspect) ?? DEFAULT_EXPORT_OPTIONS.aspect;
  const resolution = EXPORT_RESOLUTIONS.find((r) => r === Number(o.resolution)) ?? DEFAULT_EXPORT_OPTIONS.resolution;
  return { format, aspect, resolution };
}

export function canvasSize(aspect: ExportAspect, resolution: ExportResolution): { width: number; height: number } {
  const long = Math.round((resolution * 16) / 9);
  if (aspect === '9:16') return { width: resolution, height: long };
  if (aspect === '1:1') return { width: resolution, height: resolution };
  return { width: long, height: resolution };
}

export interface FormatSpec {
  extension: string;
  contentType: string;
  /** ffmpeg `-f` muxer name. */
  muxer: string;
}

export function formatSpec(format: ExportFormat): FormatSpec {
  return format === 'mov'
    ? { extension: 'mov', contentType: 'video/quicktime', muxer: 'mov' }
    : { extension: 'mp4', contentType: 'video/mp4', muxer: 'mp4' };
}

const clamp = (n: number, min: number, max: number) => Math.max(min, Math.min(max, n));

export function clampVolume(volume: number | undefined): number {
  if (volume === undefined || !Number.isFinite(volume)) return 1;
  return clamp(volume, MIN_CLIP_VOLUME, MAX_CLIP_VOLUME);
}

/** Each fade is capped at half the clip so fade-in and fade-out never overlap. */
export function clampFade(fade: number | undefined, clipDuration: number): number {
  if (fade === undefined || !Number.isFinite(fade) || fade <= 0 || clipDuration <= 0) return 0;
  return Math.min(fade, clipDuration / 2);
}

const num = (n: number) => n.toFixed(3);

/** ffmpeg video fade filters (leading comma included), applied AFTER setpts so times are output-time. */
export function videoFadeFilter(fadeIn: number | undefined, fadeOut: number | undefined, duration: number): string {
  const inD = clampFade(fadeIn, duration);
  const outD = clampFade(fadeOut, duration);
  let f = '';
  if (inD > 0) f += `,fade=t=in:st=0:d=${num(inD)}`;
  if (outD > 0) f += `,fade=t=out:st=${num(Math.max(0, duration - outD))}:d=${num(outD)}`;
  return f;
}

/** ffmpeg audio volume + fade filters (leading comma included), applied AFTER atempo. */
export function audioLevelFilter(
  volume: number | undefined,
  fadeIn: number | undefined,
  fadeOut: number | undefined,
  duration: number,
): string {
  const v = clampVolume(volume);
  let f = v !== 1 ? `,volume=${num(v)}` : '';
  const inD = clampFade(fadeIn, duration);
  const outD = clampFade(fadeOut, duration);
  if (inD > 0) f += `,afade=t=in:st=0:d=${num(inD)}`;
  if (outD > 0) f += `,afade=t=out:st=${num(Math.max(0, duration - outD))}:d=${num(outD)}`;
  return f;
}
