import type { StoryAdaptationJobUpdate } from "../hooks/useStoryAdaptationOrchestrator";

type AdaptationResult = NonNullable<StoryAdaptationJobUpdate["result"]>;

export interface SummaryMetrics {
  sceneCount: number;
  totalClips: number;
  estDurationSeconds: number;
  estTotalDurationLabel: string;
  hookTypeDist: Record<string, number>;
  directionArchetypeDist: Record<string, number>;
}

export interface SummaryDiff {
  left: SummaryMetrics;
  right: SummaryMetrics;
  deltas: {
    sceneCount: number;
    totalClips: number;
    estDurationSeconds: number;
  };
}

/**
 * Scene shape used here is intentionally loose: older adaptation data may lack
 * `clips` or `directionArchetype`, so everything is read null-safely.
 */
interface LooseScene {
  hookType?: string;
  directionArchetype?: string;
  clips?: Array<{ estimatedDurationSeconds?: number }>;
}

function computeMetrics(result: AdaptationResult | null | undefined): SummaryMetrics {
  const scenes = (result?.adaptedScenes ?? []) as LooseScene[];

  const hookTypeDist: Record<string, number> = {};
  const directionArchetypeDist: Record<string, number> = {};
  let totalClips = 0;
  let estDurationSeconds = 0;

  scenes.forEach((scene) => {
    const clips = scene.clips ?? [];
    totalClips += clips.length;
    clips.forEach((clip) => {
      estDurationSeconds += clip.estimatedDurationSeconds ?? 0;
    });

    if (scene.hookType) {
      hookTypeDist[scene.hookType] = (hookTypeDist[scene.hookType] ?? 0) + 1;
    }
    if (scene.directionArchetype) {
      directionArchetypeDist[scene.directionArchetype] =
        (directionArchetypeDist[scene.directionArchetype] ?? 0) + 1;
    }
  });

  return {
    sceneCount: scenes.length,
    totalClips,
    estDurationSeconds,
    estTotalDurationLabel: result?.estimatedTotalDuration ?? "",
    hookTypeDist,
    directionArchetypeDist,
  };
}

export function computeSummaryDiff(
  left: AdaptationResult | null | undefined,
  right: AdaptationResult | null | undefined
): SummaryDiff {
  const leftMetrics = computeMetrics(left);
  const rightMetrics = computeMetrics(right);

  return {
    left: leftMetrics,
    right: rightMetrics,
    deltas: {
      sceneCount: rightMetrics.sceneCount - leftMetrics.sceneCount,
      totalClips: rightMetrics.totalClips - leftMetrics.totalClips,
      estDurationSeconds:
        rightMetrics.estDurationSeconds - leftMetrics.estDurationSeconds,
    },
  };
}
