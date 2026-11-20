/** One timed caption line, in the clip's source-video seconds (before trim and playback rate). */
export interface CaptionCue {
  startSec: number;
  endSec: number;
  text: string;
}

export interface TimelineClip {
  id: string;
  /** Mirrors ShotSegment.s3_clip_url so this can later be swapped for real project data. */
  s3ClipUrl: string;
  label: string;
  accentColor: string;
  sourceDuration: number;
  trimIn: number;
  trimOut: number;
  /** Playback speed multiplier — 1 (or unset) = normal. Clamped to
   *  MIN_PLAYBACK_RATE..MAX_PLAYBACK_RATE (see useTimelinePlayback.ts) since a
   *  single ffmpeg `atempo` filter only covers 0.5x-2.0x cleanly. */
  playbackRate?: number;
  /** Clip-level subtitle text (dialogue/narration), shown in the preview
   *  overlay and burned into the exported video when captions are enabled. */
  caption?: string;
  /** Timed caption lines (#1017 D10), in source seconds. When set (even empty) they replace
   *  `caption` in the preview: the text shows only while its cue is active. Unset on every
   *  clip that does not time its lines, so those keep the single `caption`. */
  captionCues?: CaptionCue[];
  /** Audio gain, 0 (mute) - 2. Unset = 1. */
  volume?: number;
  /** Fade-in / fade-out length in seconds, applied to video and audio on export. Unset/0 = none. */
  fadeIn?: number;
  fadeOut?: number;
  /** The music bed is silent on this clip (#1044 D9). A creative choice, not a level knob; only
   *  meaningful while music is on. Saved by the page as the plan's `music.mutedShotIds`. */
  musicMuted?: boolean;
}

const TEST_VIDEOS_BASE = "https://test-videos.co.uk/vids";

export const MOCK_CLIPS: TimelineClip[] = [
  {
    id: "clip-1",
    s3ClipUrl: `${TEST_VIDEOS_BASE}/bigbuckbunny/mp4/h264/360/Big_Buck_Bunny_360_10s_1MB.mp4`,
    label: "Scene 1 — Big Buck Bunny",
    accentColor: "#f97316",
    sourceDuration: 10,
    trimIn: 0,
    trimOut: 8,
  },
  {
    id: "clip-2",
    s3ClipUrl: `${TEST_VIDEOS_BASE}/sintel/mp4/h264/360/Sintel_360_10s_1MB.mp4`,
    label: "Scene 2 — Sintel",
    accentColor: "#38bdf8",
    sourceDuration: 10,
    trimIn: 1,
    trimOut: 9,
  },
  {
    id: "clip-3",
    s3ClipUrl: `${TEST_VIDEOS_BASE}/jellyfish/mp4/h264/360/Jellyfish_360_10s_1MB.mp4`,
    label: "Scene 3 — Jellyfish",
    accentColor: "#a78bfa",
    sourceDuration: 10,
    trimIn: 0,
    trimOut: 10,
  },
  {
    id: "clip-4",
    s3ClipUrl: "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4",
    label: "Scene 4 — Flower",
    accentColor: "#4ade80",
    sourceDuration: 5,
    trimIn: 0,
    trimOut: 5,
  },
];
