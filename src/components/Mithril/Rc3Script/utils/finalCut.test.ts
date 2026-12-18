import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  toRc3Clip,
  toRc3Direction,
  toRc3Frame,
  toRc3Run,
  toRc3Storyboard,
  toRc3VideoPlan,
} from '../../services/firestore/rc3Runs';
import * as rc3Runs from '../../services/firestore/rc3Runs';
import type { Rc3Clip } from '../../services/firestore/types';
import { toRc3MusicTrack } from '../../services/firestore/rc3Runs';
import type { TimelineClip } from '../../VideoTimeline/mockClips';
import { rc3CutMusic, rc3MutedShotIds, rc3TimelineClips, rc3TimelineSeconds } from './finalCut';

// Staleness itself is tested in rc3Runs.test.ts; here only what the cut does with the answer.
vi.mock('../../services/firestore/rc3Runs', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../services/firestore/rc3Runs')>()),
  isRc3ClipCurrent: vi.fn(() => true),
}));

const script = {
  scenes: [
    {
      beats: [
        { beat_id: 'B1', kind: 'dialogue', text: '안녕하세요.' },
        { beat_id: 'B2', kind: 'narration', text: '밤이 깊었다.' },
        { beat_id: 'B3', kind: 'dialogue', text: '어디 가요?' },
        { beat_id: 'B4', kind: 'dialogue', text: '   ' },
      ],
    },
  ],
};

const run = toRc3Run('r1', { script });
const storyboard = toRc3Storyboard('s1', 'r1', 'd1', { status: 'ready', storyboardDigest: 'sd1' });
const shot = (shot_id: string, primary_beat_ids: string[]) => ({ shot_id, primary_beat_ids });
const direction = toRc3Direction('d1', 'r1', {
  direction: {
    shots: [shot('SH1', ['B1', 'B2', 'B3']), shot('SH2', ['B2']), shot('SH3', ['B4']), shot('SH4', [])],
  },
} as never);

const plan = toRc3VideoPlan('p1', 'r1', 'd1', 's1', {
  status: 'ready',
  plan: {
    script_hash: 'h',
    direction_hash: 'h',
    jobs: ['SH1', 'SH2', 'SH3', 'SH4'].map((s) => ({
      job_id: `J-${s}`,
      shot_ids: [s],
      request_duration_sec: 5,
      reference_ids: [],
    })),
  },
});

const clip = (shotId: string, extra: Partial<Rc3Clip> = {}) =>
  toRc3Clip(shotId, {
    order: 0,
    status: 'done',
    durationSec: 5,
    videoKey: `k/${shotId}.mp4`,
    videoUrl: `https://cdn/${shotId}.mp4`,
    history: [],
    ...extra,
  });

const frames = ['SH1', 'SH2', 'SH3', 'SH4'].map((s) => toRc3Frame(s, {}));

const build = (clips: Rc3Clip[]) =>
  rc3TimelineClips({ plan, clips, frames, storyboard, direction, script: run.script });

beforeEach(() => {
  vi.mocked(rc3Runs.isRc3ClipCurrent).mockReturnValue(true);
});

describe('rc3TimelineClips (#1017)', () => {
  it('keeps plan order and names each clip by shot id and draw key', () => {
    const cut = build([clip('SH2'), clip('SH1')]);
    expect(cut.timelineClips.map((c) => c.id)).toEqual(['SH1', 'SH2']);
    expect(cut.timelineClips[0]).toMatchObject({ label: '#1', s3ClipUrl: 'https://cdn/SH1.mp4', trimIn: 0, trimOut: 5 });
    expect(cut.videoKeyByShot).toEqual({ SH1: 'k/SH1.mp4', SH2: 'k/SH2.mp4' });
  });

  it('opens a glance at its planned time on screen, never before its last moment (Steps 6-7 audit, gap 6)', () => {
    const shots = (['SH1', 'SH2', 'SH4'] as const).map((shotId) => ({
      shotId, kind: shotId === 'SH1' ? 'dialogue' : 'action', renderSec: 4, onScreenSec: 2,
    }));
    const planned = { ...plan, duration: { shots } } as unknown as typeof plan;
    const ends = (clips: Rc3Clip[]) =>
      rc3TimelineClips({ plan: planned, clips, frames, storyboard, direction, script: run.script }).timelineClips.map((c) => c.trimOut);
    expect(ends([clip('SH1'), clip('SH2'), clip('SH4')])).toEqual([5, 2, 2]); // SH1 speaks
    const answers = [{ id: 'q1', answer: 'yes', seconds: 3.1 }, { id: 'q2', answer: 'no', seconds: 4.5 }];
    expect(ends([clip('SH2', { visualQa: { media: 'clip', model: 'm', level: 'ok', answers } })])).toEqual([3.6]);
    expect(ends([clip('SH2', { spokenLine: 'C_A\thi' })])).toEqual([5]);
    expect(ends([clip('SH2'), clip('SH4', { frameMode: 'chain', chainedFrom: 'SH2' })])).toEqual([5, 2]); // SH4 goes on from its last picture
    const history = [{ videoKey: 'k/old.mp4', videoUrl: 'https://cdn/old.mp4', taskId: null, costUsd: null, drawnAt: null }];
    expect(ends([clip('SH2', { chosenVideoKey: 'k/old.mp4', history })])).toEqual([5]); // nobody timed the older draw
    expect(build([clip('SH2')]).timelineClips[0].trimOut).toBe(5); // a plan without the times
  });

  it('uses the chosen older draw, with that draw’s own url and key', () => {
    const history = [{ videoKey: 'k/old.mp4', videoUrl: 'https://cdn/old.mp4', taskId: null, costUsd: null, drawnAt: null }];
    const cut = build([clip('SH1', { chosenVideoKey: 'k/old.mp4', history })]);
    expect(cut.timelineClips[0].s3ClipUrl).toBe('https://cdn/old.mp4');
    expect(cut.videoKeyByShot.SH1).toBe('k/old.mp4');
    expect(cut.notes.SH1).toEqual(['older_draw']);
  });

  it('falls back to the current draw when the chosen key is unknown', () => {
    const cut = build([clip('SH1', { chosenVideoKey: 'k/gone.mp4' })]);
    expect(cut.videoKeyByShot.SH1).toBe('k/SH1.mp4');
    expect(cut.notes.SH1).toBeUndefined();
  });

  it('leaves out clips that are not done, have no file, or are missing, and numbers them', () => {
    const cut = build([
      clip('SH1'),
      clip('SH2', { status: 'failed' }),
      clip('SH3', { status: 'generating' }),
    ]);
    expect(cut.timelineClips.map((c) => c.id)).toEqual(['SH1']);
    expect(cut.leftOut).toEqual([
      { shotId: 'SH2', number: 2 },
      { shotId: 'SH3', number: 3 },
      { shotId: 'SH4', number: 4 },
    ]);
  });

  it('leaves out a done clip whose chosen draw kept no file', () => {
    const history = [{ videoKey: 'k/old.mp4', videoUrl: null, taskId: null, costUsd: null, drawnAt: null }];
    const cut = build([clip('SH1', { chosenVideoKey: 'k/old.mp4', history })]);
    expect(cut.leftOut.map((l) => l.shotId)).toContain('SH1');
  });

  it('notes a clip whose frame, storyboard or prompt moved on, and still uses it', () => {
    vi.mocked(rc3Runs.isRc3ClipCurrent).mockReturnValue(false);
    const cut = build([clip('SH1')]);
    expect(cut.timelineClips).toHaveLength(1);
    expect(cut.notes.SH1).toEqual(['stale']);
  });

  it('hands the live sheet images, the direction and the script to the currency check (#1027 S12)', () => {
    const assetSources = { 'CHAR:A': { sheetType: 'prop', docId: 'p1', name: 'A', imageRef: 'https://cdn/new.png' } };
    const clips = [clip('SH1')];
    rc3TimelineClips({ plan, clips, frames, storyboard, direction, script: run.script, assetSources: assetSources as never });
    const live = vi.mocked(rc3Runs.isRc3ClipCurrent).mock.calls.at(-1)?.[4];
    expect(live).toEqual({ assetSources, direction: direction.direction, script: run.script, clips });
  });

  it('hands the speaker voices and the PD picks to the currency check (#1033 R7)', () => {
    const voices = { C_A: 'v1' };
    const picks = { C_A: 'v1' };
    rc3TimelineClips({ plan, clips: [clip('SH1')], frames, storyboard, direction, script: run.script, voices, picks });
    const live = vi.mocked(rc3Runs.isRc3ClipCurrent).mock.calls.at(-1)?.[4];
    expect(live).toMatchObject({ voices, picks });
  });

  it('notes a clip with no frame doc as stale', () => {
    const cut = rc3TimelineClips({
      plan,
      clips: [clip('SH1')],
      frames: [],
      storyboard,
      direction,
      script: run.script,
    });
    expect(cut.notes.SH1).toEqual(['stale']);
  });

  it('gives one cue per timed dialogue beat on a lip-synced draw', () => {
    const cut = build([
      clip('SH1', {
        lipsyncStatus: 'applied',
        dialogueTiming: [
          { beatId: 'B1', startSec: 0.5, endSec: 1.8 },
          { beatId: 'B3', startSec: 2.2, endSec: 3.4 },
        ],
      }),
    ]);
    expect(cut.timelineClips[0].captionCues).toEqual([
      { startSec: 0.5, endSec: 1.8, text: '안녕하세요.' },
      { startSec: 2.2, endSec: 3.4, text: '어디 가요?' },
    ]);
    expect(cut.timelineClips[0].caption).toBeUndefined();
  });

  it('joins the dialogue beats into one caption when the draw has no timing (pre-#1009)', () => {
    const cut = build([clip('SH1')]);
    expect(cut.timelineClips[0].caption).toBe('안녕하세요. 어디 가요?');
    expect(cut.timelineClips[0].captionCues).toBeUndefined();
  });

  it('uses the older draw’s own timing, and the joined caption when that entry has none', () => {
    const timed = {
      videoKey: 'k/a.mp4',
      videoUrl: 'https://cdn/a.mp4',
      taskId: null,
      costUsd: null,
      drawnAt: null,
      dialogueTiming: [{ beatId: 'B1', startSec: 1, endSec: 2 }],
    };
    const untimed = { ...timed, videoKey: 'k/b.mp4', videoUrl: 'https://cdn/b.mp4', dialogueTiming: undefined };
    const current = { dialogueTiming: [{ beatId: 'B3', startSec: 3, endSec: 4 }] };

    const a = build([clip('SH1', { ...current, chosenVideoKey: 'k/a.mp4', history: [timed, untimed] })]);
    expect(a.timelineClips[0].captionCues).toEqual([{ startSec: 1, endSec: 2, text: '안녕하세요.' }]);

    const b = build([clip('SH1', { ...current, chosenVideoKey: 'k/b.mp4', history: [timed, untimed] })]);
    expect(b.timelineClips[0].captionCues).toBeUndefined();
    expect(b.timelineClips[0].caption).toBe('안녕하세요. 어디 가요?');
  });

  it('adds no caption for narration, blank lines or a shot with no beats', () => {
    const cut = build([clip('SH2'), clip('SH3'), clip('SH4')]);
    for (const c of cut.timelineClips) {
      expect(c.caption).toBeUndefined();
      expect(c.captionCues).toBeUndefined();
    }
  });

  it('ignores timing for a beat the job does not speak, and unusable windows', () => {
    const cut = build([
      clip('SH1', {
        dialogueTiming: [
          { beatId: 'B2', startSec: 0, endSec: 1 },
          { beatId: 'B1', startSec: 2, endSec: 2 },
        ],
      }),
    ]);
    expect(cut.timelineClips[0].captionCues).toBeUndefined();
    expect(cut.timelineClips[0].caption).toBe('안녕하세요. 어디 가요?');
  });

  it('loads pre-#1009 docs: no timing, no lipsync fields, no duration', () => {
    const cut = build([clip('SH1', { durationSec: null })]);
    expect(cut.timelineClips[0].sourceDuration).toBe(5);
  });
});

describe('rc3TimelineClips: the voice of each draw (owner decision R3)', () => {
  const profile = {
    docId: 'vb1', characterKey: 'master:C_A', displayName: 'Narin', status: 'approved', version: 2,
    voice: { expressiveness: 'robust' },
  };
  const spoken = (version: number) => ({ speaker: 'C_A', profile: { docId: 'vb1', version, expressiveness: 'robust' } });
  const withProfiles = (clips: Rc3Clip[], voiceProfiles: unknown[] = [profile]) =>
    rc3TimelineClips({ plan, clips, frames, storyboard, direction, script: run.script, voiceProfiles: voiceProfiles as never });

  it('notes a draw spoken with an older voice, and still uses it', () => {
    const cut = withProfiles([clip('SH1', { dialogueAudio: 'voice', lipsyncVoice: spoken(1) })]);
    expect(cut.notes.SH1).toEqual(['old_voice']);
    expect(cut.oldVoices.SH1).toMatchObject({ name: 'Narin', was: 1, now: 2 });
    expect(cut.timelineClips.map((c) => c.id)).toEqual(['SH1']);
  });

  it('reads the voice of the draw the cut uses, an older one included', () => {
    const older = { videoKey: 'k/old.mp4', videoUrl: 'https://cdn/old.mp4', taskId: null, costUsd: 1, drawnAt: 't0',
                    lipsyncVoice: spoken(1) };
    const current = clip('SH1', { dialogueAudio: 'voice', lipsyncVoice: spoken(2), history: [older] });
    expect(withProfiles([current]).notes.SH1).toBeUndefined();
    expect(withProfiles([{ ...current, chosenVideoKey: 'k/old.mp4' }]).notes.SH1).toEqual(['older_draw', 'old_voice']);
  });

  it('says nothing for a draw whose line was not laid, an unknown voice, or without the Voice Bible', () => {
    expect(withProfiles([clip('SH1', { dialogueAudio: 'none', lipsyncVoice: spoken(1) })]).notes.SH1).toBeUndefined();
    expect(withProfiles([clip('SH1', { dialogueAudio: 'voice' })]).notes.SH1).toBeUndefined();
    expect(withProfiles([clip('SH1', { dialogueAudio: 'voice', lipsyncVoice: spoken(1) })], []).oldVoices).toEqual({});
    expect(build([clip('SH1', { dialogueAudio: 'voice', lipsyncVoice: spoken(1) })]).notes.SH1).toBeUndefined();
  });
});

describe('music in the cut (#1044)', () => {
  const tc = (id: string, extra: Partial<TimelineClip> = {}): TimelineClip => ({
    id,
    s3ClipUrl: 'u',
    label: id,
    accentColor: '#fff',
    sourceDuration: 8,
    trimIn: 0,
    trimOut: 8,
    ...extra,
  });
  const done = toRc3MusicTrack('t1', { status: 'completed', audioKey: 'k/t1.mp3', lengthSec: 20 });

  it('seeds musicMuted from the plan mutes, only on the shots named', () => {
    const cut = rc3TimelineClips({
      plan, clips: [clip('SH1'), clip('SH2')], frames, storyboard, direction, script: run.script,
      mutedShotIds: ['SH2'],
    });
    expect(cut.timelineClips.map((c) => c.musicMuted)).toEqual([undefined, true]);
  });

  it('without mutes the clips are as before (R11)', () => {
    expect(build([clip('SH1')]).timelineClips[0]).not.toHaveProperty('musicMuted');
  });

  it('the timeline length is each trim over its rate', () => {
    expect(rc3TimelineSeconds([tc('a', { trimIn: 1, trimOut: 5 }), tc('b', { playbackRate: 2 })])).toBe(8);
  });

  it('muted shots are shot ids: a split or a copy counts as its shot, once', () => {
    expect(
      rc3MutedShotIds([tc('SH2#a', { musicMuted: true }), tc('SH2#b', { musicMuted: true }), tc('SH1')])
    ).toEqual(['SH2']);
  });

  it('the cut carries the track id and mutes only with music on and a finished picked track', () => {
    const clips = [tc('SH1', { musicMuted: true })];
    expect(rc3CutMusic({ enabled: true, trackId: 't1', tracks: [done], clips })).toEqual({
      trackId: 't1',
      mutedShotIds: ['SH1'],
    });
    expect(rc3CutMusic({ enabled: false, trackId: 't1', tracks: [done], clips })).toBeUndefined();
    expect(rc3CutMusic({ enabled: true, trackId: null, tracks: [done], clips })).toBeUndefined();
    expect(rc3CutMusic({ enabled: true, trackId: 'gone', tracks: [done], clips })).toBeUndefined();
    const running = toRc3MusicTrack('t2', { status: 'running' });
    expect(rc3CutMusic({ enabled: true, trackId: 't2', tracks: [running], clips })).toBeUndefined();
  });
});
