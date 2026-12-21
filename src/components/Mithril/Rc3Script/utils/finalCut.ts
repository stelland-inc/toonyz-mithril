import type { Rc3SceneTexts } from '@/lib/rc3/sceneText';
import { isRc3ClipCurrent, rc3ChosenDraw } from '../../services/firestore/rc3Runs';
import type {
  Rc3AssetSource,
  Rc3Clip,
  Rc3Cut,
  Rc3Direction,
  Rc3Frame,
  Rc3MusicTrack,
  Rc3Run,
  Rc3Storyboard,
  Rc3VideoPlan,
} from '../../services/firestore/types';
import type { CaptionCue, TimelineClip } from '../../VideoTimeline/mockClips';
import { beatTextById, dialogueBeatIds } from './direction';
import { rc3VoiceChange, type Rc3VoiceChange } from './voiceVersion';
import type { Rc3VoiceProfile } from '../../services/firestore/rc3VoiceBible';

/** The runtime's code for a verified scene state that could not be read (backend `app.runtime.errors`). */
export const STATE_UNAVAILABLE = 'state_unavailable';

/** RC4 SA-P4 P4-C-4: a cut finished without the export contract whose verified scene state could not be read. The cut
 * doc's own error says so; the cut is kept, never the final video. With the contract, the manifest alone decides. */
export function isStateUnavailableCut(cut: Rc3Cut): boolean {
  return !cut.manifest && cut.error?.code === STATE_UNAVAILABLE;
}

/** Audit P0.4: a cut is final when it passed the export check, or the PD accepted it. */
export function isRc3CutDeliverable(cut: Rc3Cut): boolean {
  const m = cut.manifest;
  // No export contract: every finished cut is final, as before, unless its scene state could not be read (P4-C-4).
  if (!m) return !isStateUnavailableCut(cut);
  return m.verdict === 'pass' || (m.verdict === 'blocked' && Boolean(m.override?.reason));
}

const ACCENT_COLORS = ['#f97316', '#38bdf8', '#a78bfa', '#4ade80', '#f472b6', '#facc15'];

/**
 * Why a clip that is in the cut carries a warning (#1017 D8). Warn-only: the clip is still used.
 * Owner decision R3: `old_voice`, the draw's line was spoken with an older voice than the Voice Bible has now.
 */
export type Rc3CutNote = 'stale' | 'older_draw' | 'old_voice';

export interface Rc3FinalCutInput {
  plan: Rc3VideoPlan;
  clips: Rc3Clip[];
  frames: Rc3Frame[];
  storyboard: Rc3Storyboard;
  direction: Rc3Direction;
  script: Rc3Run['script'];
  /** Owner decision R3: the Voice Bible as it is now; without it no voice is compared. */
  voiceProfiles?: Rc3VoiceProfile[];
  /**
   * The direction's assets with each image read from the sheet doc now (`rc3LiveAssetSources`,
   * #1027 S12). Absent = the sheets are not compared. The spoken line always is.
   */
  assetSources?: Record<string, Rc3AssetSource>;
  /** Each speaker's voice now and the PD's picks (#1033 R7). Absent = voices are not compared. */
  voices?: Record<string, string>;
  picks?: Record<string, string> | null;
  /** Each shot's on-screen texts now (#1037 D9). Absent = not compared. */
  sceneTexts?: Record<string, Rc3SceneTexts>;
  /** Shots whose clip has the music bed muted (#1044 D9): seeds `musicMuted`. */
  mutedShotIds?: string[];
}

export interface Rc3FinalCut {
  /** Ready clips in plan order. `id` is the clip's shot id; `s3ClipUrl` is the chosen draw. */
  timelineClips: TimelineClip[];
  /** The S3 key of each clip's chosen draw, by shot id. This is what the export names. */
  videoKeyByShot: Record<string, string>;
  /** Plan jobs with no usable draw (#1017 D7), in plan order. `number` is the `#N` of rc3-video. */
  leftOut: { shotId: string; number: number }[];
  /** Ready clips that carry a warning, by shot id. */
  notes: Record<string, Rc3CutNote[]>;
  /** Owner decision R3: the voice change behind each `old_voice` note, by shot id. */
  oldVoices: Record<string, Rc3VoiceChange>;
}

/** Dialogue beats a plan job speaks, in order: the `kind == "dialogue"` beats of its shots (D9). */
function jobDialogueBeats(
  shotIds: string[],
  direction: Rc3Direction,
  texts: Record<string, string>,
  dialogue: Set<string>
): { id: string; text: string }[] {
  const shots = direction.direction?.shots ?? [];
  const out: { id: string; text: string }[] = [];
  for (const shotId of shotIds) {
    const shot = shots.find((s) => s.shot_id === shotId);
    for (const beatId of shot?.primary_beat_ids ?? []) {
      const text = (texts[beatId] ?? '').trim();
      if (dialogue.has(beatId) && text) out.push({ id: beatId, text });
    }
  }
  return out;
}

/** After the last thing that happens in a glance, before it is cut away from. */
const GLANCE_TAIL_SEC = 0.5;

/**
 * Steps 6-7 audit, gap 6: where a glance is cut. The plan's time on screen, when that is shorter than the clip; later
 * when something the check timed happens later. A clip that speaks, one the next clip goes on from and an older draw
 * (nobody timed it) play whole.
 */
function glanceEnd(
  shotId: string,
  clip: Rc3Clip,
  isCurrent: boolean,
  plan: Rc3VideoPlan,
  clips: Rc3Clip[],
  duration: number
): number {
  const planned = plan.duration?.shots.find((s) => s.shotId === shotId);
  if (!planned || !(planned.onScreenSec > 0) || planned.onScreenSec >= planned.renderSec) return duration;
  if (!isCurrent || planned.kind !== 'action' || clip.spokenLine || clip.dialogueTiming?.length) return duration;
  if (clips.some((c) => c.frameMode === 'chain' && c.chainedFrom === shotId)) return duration;
  const last = (clip.visualQa?.answers ?? []).reduce(
    (max, a) => (a.answer === 'yes' && typeof a.seconds === 'number' ? Math.max(max, a.seconds) : max),
    0
  );
  return Math.min(duration, Math.max(planned.onScreenSec, last > 0 ? last + GLANCE_TAIL_SEC : 0));
}

/**
 * Build the timeline of one video plan (#1017 D7-D11). The one place that decides which draw a
 * clip uses and what its captions say; the browser sends the result with the export.
 *
 * - Every plan job in `order`. A job whose clip is not `done`, or whose chosen draw has no file,
 *   is left out and listed, never dropped silently.
 * - The draw is `rc3ChosenDraw` (an unknown pick falls back to the current draw).
 * - Captions are the job's dialogue beats only. A draw with `dialogueTiming` gets one cue per
 *   timed beat; a draw without it (older clip, or an older history entry) gets the beats joined
 *   into the single `caption`, shown for the whole clip.
 */
export function rc3TimelineClips(input: Rc3FinalCutInput): Rc3FinalCut {
  const { plan, clips, frames, storyboard, direction, script, voiceProfiles = [], assetSources, voices, picks, sceneTexts } = input;
  const muted = new Set(input.mutedShotIds ?? []);
  const jobs = plan.plan?.jobs ?? [];
  const clipByShot = new Map(clips.map((clip) => [clip.shotId, clip]));
  const frameByShot = new Map(frames.map((frame) => [frame.shotId, frame]));
  const texts = beatTextById(script);
  const dialogue = dialogueBeatIds(script);

  const result: Rc3FinalCut = { timelineClips: [], videoKeyByShot: {}, leftOut: [], notes: {}, oldVoices: {} };

  jobs.forEach((job, index) => {
    const shotId = job.shot_ids[0];
    const number = index + 1;
    const clip = clipByShot.get(shotId);
    const draw = clip && clip.status === 'done' ? rc3ChosenDraw(clip) : null;
    const duration = clip?.durationSec && clip.durationSec > 0 ? clip.durationSec : job.request_duration_sec;
    if (!clip || !draw || !draw.videoUrl || !(duration > 0)) {
      result.leftOut.push({ shotId, number });
      return;
    }

    const notes: Rc3CutNote[] = [];
    const frame = frameByShot.get(shotId);
    if (
      !frame ||
      !isRc3ClipCurrent(clip, frame, storyboard, plan, {
        assetSources,
        direction: direction.direction,
        script,
        voices,
        picks,
        sceneTexts,
        clips,
      })
    ) {
      notes.push('stale');
    }
    if (!draw.isCurrent) notes.push('older_draw');
    // Owner decision R3: the voice of the draw the cut uses (an older draw keeps its own, when it recorded one);
    // a current draw whose line was not laid has no voice to compare.
    const voiceChange =
      draw.isCurrent && clip.dialogueAudio === 'none' ? null : rc3VoiceChange(draw.lipsyncVoice, voiceProfiles);
    if (voiceChange) {
      notes.push('old_voice');
      result.oldVoices[shotId] = voiceChange;
    }
    if (notes.length > 0) result.notes[shotId] = notes;

    const beats = jobDialogueBeats(job.shot_ids, direction, texts, dialogue);
    const textByBeat = new Map(beats.map((beat) => [beat.id, beat.text]));
    const cues: CaptionCue[] = (draw.dialogueTiming ?? [])
      .filter((timing) => textByBeat.has(timing.beatId) && timing.endSec > timing.startSec)
      .map((timing) => ({
        startSec: timing.startSec,
        endSec: timing.endSec,
        text: textByBeat.get(timing.beatId) as string,
      }));

    const timelineClip: TimelineClip = {
      id: shotId,
      s3ClipUrl: draw.videoUrl,
      label: `#${number}`,
      accentColor: ACCENT_COLORS[index % ACCENT_COLORS.length],
      sourceDuration: duration,
      trimIn: 0,
      trimOut: beats.length > 0 ? duration : glanceEnd(shotId, clip, draw.isCurrent, plan, clips, duration),
    };
    if (muted.has(shotId)) timelineClip.musicMuted = true;
    if (cues.length > 0) timelineClip.captionCues = cues;
    else if (beats.length > 0) timelineClip.caption = beats.map((beat) => beat.text).join(' ');

    result.timelineClips.push(timelineClip);
    result.videoKeyByShot[shotId] = draw.videoKey;
  });

  return result;
}

/** The timeline's length in seconds: each clip's trim divided by its playback rate. */
export function rc3TimelineSeconds(clips: TimelineClip[]): number {
  return clips.reduce((sum, c) => sum + (c.trimOut - c.trimIn) / (c.playbackRate || 1), 0);
}

/** The longest music bed the server composes (RC3_MUSIC_MAX_SEC in mithril-backend/app/models/job.py). */
export const RC3_MUSIC_MAX_SEC = 180;

/**
 * The music length to ask for: the timeline's length to one decimal, at least 0.1 s and at most the server's cap.
 * A timeline a little longer than 180 s (fixed clip lengths add up past the target) used to be refused outright.
 */
export function rc3MusicLengthSec(timelineSec: number): number {
  const rounded = Math.round(timelineSec * 10) / 10;
  return Math.min(RC3_MUSIC_MAX_SEC, Math.max(0.1, Number.isFinite(rounded) ? rounded : 0.1));
}

/** About what one track for this timeline costs (elevenlabs_music_cost_per_min in mithril-backend/app/config.py). */
export function rc3MusicPriceUsd(timelineSec: number): number {
  return Math.max(0.01, (rc3MusicLengthSec(timelineSec) / 60) * 0.15);
}

/** The timeline's clips in order, each with its shot and how long it is on screen. */
export function rc3TimelineShots(clips: TimelineClip[]): { shotId: string; sec: number }[] {
  return clips
    .map((c) => ({ shotId: c.id.split('#')[0], sec: Math.round(rc3TimelineSeconds([c]) * 1000) / 1000 }))
    .filter((s) => s.sec > 0);
}

/** Shot ids of the clips with the bed muted. A split or copy (`SH1#a`) counts as its shot. */
export function rc3MutedShotIds(clips: TimelineClip[]): string[] {
  return [...new Set(clips.filter((c) => c.musicMuted).map((c) => c.id.split('#')[0]))].sort();
}

/**
 * The `music` part of a cut request (#1044 D10): only with music on and a finished picked track,
 * and always by id, never a URL. Anything else exports without music.
 */
export function rc3CutMusic(input: {
  enabled: boolean;
  trackId: string | null;
  tracks: Rc3MusicTrack[];
  clips: TimelineClip[];
}): { trackId: string; mutedShotIds: string[] } | undefined {
  if (!input.enabled || !input.trackId) return undefined;
  const track = input.tracks.find((t) => t.id === input.trackId);
  if (!track || track.status !== 'completed' || !track.audioKey) return undefined;
  return { trackId: track.id, mutedShotIds: rc3MutedShotIds(input.clips) };
}
