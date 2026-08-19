export interface ThumbnailClip {
  sceneIndex: number;
  clipIndex: number;
  sceneTitle: string;
  videoPrompt: string;
  imageBase64?: string | null;
  imageUrl?: string | null;
}

export interface ScoredCandidate extends ThumbnailClip {
  score: number;
}

// The Korean entries below are match terms scanned against `videoPrompt`, not UI copy:
// they are compared, never rendered, so translating them would silently stop the
// scorer from matching Korean prompts.
/* eslint-disable mithril/no-raw-hangul */
const TENSION_KEYWORDS = [
  // English
  'confronts', 'reveals', 'screams', 'runs', 'collapses', 'stares',
  'fights', 'falls', 'cries', 'shouts', 'breaks', 'explodes',
  'discovers', 'escapes', 'chases', 'attacks', 'grabs', 'trembles',
  'gasps', 'weeps', 'charges', 'stumbles', 'clutches', 'shatters',
  // Korean
  '울다', '싸우다', '달리다', '소리치다', '발견', '탈출', '죽다',
  '충격', '절망', '분노', '두려움', '위기', '대결', '폭발',
];

const CLOSE_UP_KEYWORDS = [
  'close-up', 'extreme close-up', 'close up', 'closeup', 'ECU', 'CU',
  '클로즈업', '얼굴', '표정',
];

const TRANSITION_KEYWORDS = [
  'fade in', 'fade out', 'dissolve', 'cut to black', 'transition',
  'establishing shot', '전환', '페이드',
];
/* eslint-enable mithril/no-raw-hangul */

function scoreClip(clip: ThumbnailClip, isLastInScene: boolean): number {
  let score = 0;
  const prompt = clip.videoPrompt.toLowerCase();

  if (isLastInScene) score += 2;
  if (clip.imageBase64 || clip.imageUrl) score += 3;

  for (const kw of TENSION_KEYWORDS) {
    if (prompt.includes(kw)) score += 1;
  }
  for (const kw of CLOSE_UP_KEYWORDS) {
    if (prompt.includes(kw.toLowerCase())) score += 2;
  }
  for (const kw of TRANSITION_KEYWORDS) {
    if (prompt.includes(kw.toLowerCase())) score -= 2;
  }

  return score;
}

/**
 * Returns the top N clips ranked by thumbnail potential.
 * Ensures candidates come from different scenes for visual diversity.
 */
export function scoreCandidates(clips: ThumbnailClip[], topN = 3): ScoredCandidate[] {
  if (clips.length === 0) return [];

  const referenceBackedClips = clips.filter((clip) => clip.imageBase64 || clip.imageUrl);
  const sourceClips = referenceBackedClips.length > 0 ? referenceBackedClips : clips;

  // Find the last clipIndex per scene
  const sceneLastIndex = new Map<number, number>();
  for (const clip of sourceClips) {
    const current = sceneLastIndex.get(clip.sceneIndex) ?? -1;
    if (clip.clipIndex > current) sceneLastIndex.set(clip.sceneIndex, clip.clipIndex);
  }

  const scored: ScoredCandidate[] = sourceClips.map((clip) => ({
    ...clip,
    score: scoreClip(clip, sceneLastIndex.get(clip.sceneIndex) === clip.clipIndex),
  }));

  scored.sort((a, b) => b.score - a.score);

  // Pick top N, preferring one per scene for diversity
  const result: ScoredCandidate[] = [];
  const usedScenes = new Set<number>();

  for (const candidate of scored) {
    if (result.length >= topN) break;
    if (!usedScenes.has(candidate.sceneIndex)) {
      result.push(candidate);
      usedScenes.add(candidate.sceneIndex);
    }
  }

  // Fill remaining slots if we didn't get enough diverse scenes
  for (const candidate of scored) {
    if (result.length >= topN) break;
    const alreadyAdded = result.some(
      (r) => r.sceneIndex === candidate.sceneIndex && r.clipIndex === candidate.clipIndex
    );
    if (!alreadyAdded) result.push(candidate);
  }

  return result;
}
