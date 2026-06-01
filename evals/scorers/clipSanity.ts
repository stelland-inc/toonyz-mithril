import type { ScorerResult } from './types';

function parseSeconds(s: string): number | null {
  const simple = s.match(/^(\d+(?:\.\d+)?)s?$/);
  if (simple) return parseFloat(simple[1]);
  const mmss = s.match(/^(\d+):(\d{2})(?::(\d{2}))?$/);
  if (mmss) return parseInt(mmss[1]) * 60 + parseInt(mmss[2]) + (mmss[3] ? parseInt(mmss[3]) : 0);
  return null;
}

export function scoreClipSanity(output: unknown): ScorerResult {
  const sb = output as { scenes?: { sceneTitle?: string; clips?: Record<string, unknown>[] }[] };
  const scenes = sb?.scenes ?? [];

  if (scenes.length === 0) {
    return { score: 0, breakdown: { sceneCount: 0, totalClips: 0, timingIssues: 0 }, notes: ['No scenes'] };
  }

  const notes: string[] = [];
  let totalClips = 0;
  let timingIssues = 0;
  let emptySceneTitles = 0;

  for (const scene of scenes) {
    if (!scene.sceneTitle?.trim()) emptySceneTitles++;
    const clips = scene.clips ?? [];
    if (clips.length === 0) notes.push(`Scene "${scene.sceneTitle ?? '(untitled)'}" has no clips`);
    totalClips += clips.length;

    let prevAccum = -Infinity;
    for (const clip of clips) {
      const c = clip as Record<string, unknown>;
      const length = parseSeconds(String(c.length ?? ''));
      const accum = parseSeconds(String(c.accumulatedTime ?? ''));

      if (length !== null && length <= 0) {
        timingIssues++;
        notes.push(`Non-positive clip length: "${c.length}"`);
      }
      if (accum !== null) {
        if (accum < prevAccum) {
          timingIssues++;
          notes.push(`accumulatedTime decreased: "${c.accumulatedTime}"`);
        }
        prevAccum = accum;
      }
    }
  }

  const penaltyCount = notes.length + timingIssues + emptySceneTitles;
  const score = Math.max(0, 1 - penaltyCount * 0.1);
  return {
    score,
    breakdown: { sceneCount: scenes.length, totalClips, timingIssues, emptySceneTitles },
    notes,
  };
}
