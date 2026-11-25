'use client';

import { useMemo } from 'react';
import { useLanguage } from '@/contexts/LanguageContext';
import type { Rc3BlockingFinding } from '@/lib/rc3/rc3Blocking';
import type { Rc3Direction, Rc3Run, Rc3SceneGraphEntry } from '../../services/firestore/types';
import { sceneOrder, stagedScene, verifiedScene, type StagedScene, type StagedShot, type StageScene } from '../utils/stagePlan';
import { elsewhereMap, labelsFit, stageMap, type StageMapModel } from '../utils/stageMap';
import { sceneNames, type SceneNames } from '../utils/stageNames';
import { objectWord } from '../utils/stageWords';
import { useBlockingPlan, type BlockingPlanState } from './useBlockingPlan';
import { useStageRooms } from './useStageRoom';

/**
 * Why a scene's positions can or cannot be shown:
 * - `ok`: the verified plan has them;
 * - `loading`, `error`: there is no plan (yet);
 * - `missing`: the plan does not cover this scene;
 * - `unreadable`: the server could not work this scene's state out.
 */
export type StageStatus = 'ok' | 'loading' | 'error' | 'missing' | 'unreadable';

export interface StageBundle {
  sceneId: string;
  entry: Rc3SceneGraphEntry;
  /** What the staging wrote, without any position. Always there. */
  staged: StagedScene;
  status: StageStatus;
  /** The scene's verified state; null unless `status` is `ok`. There is no fallback. */
  scene: StageScene | null;
  /** The drawing of its room or areas; null without a verified state. */
  model: StageMapModel | null;
  /** The drawing of an area that is in another room. */
  elsewhere: (zone: string) => StageMapModel;
  names: SceneNames;
  /** What the plan's checks found in this scene. */
  findings: Rc3BlockingFinding[];
  /** The staged scenes before and after this one, in script order. */
  before: StageBundle | null;
  after: StageBundle | null;
  /** The staging, and so the plan, is from before the direction last changed. */
  stale: boolean;
  /** Reads the plan again, after a failed read. */
  retry: () => void;
}

export interface Stage {
  /** Scenes in script order; a scene that was never staged, or could not be, is in `failed`. */
  scenes: StageBundle[];
  failed: string[];
  plan: BlockingPlanState['status'];
  retry: () => void;
  /** The staging belongs to an earlier version of these shots. */
  stale: boolean;
  /** Where a shot is staged, if it is. */
  find: (shotId: string) => { bundle: StageBundle; shot: StagedShot; index: number } | null;
  /** The staged scene a shot belongs to, also when the shot itself was never staged. */
  sceneOf: (shotId: string) => StageBundle | null;
}

/** Everything the StageBoard needs: the verified plan, and the staging's own words for what is not a position. Null when nothing was staged. */
export function useStage(
  direction: Rc3Direction,
  run: Rc3Run,
  projectId: string | null,
  backgrounds: ReadonlyArray<{ id: string; matchedLocationId?: string | null }>,
  labels: Record<string, string>
): Stage | null {
  const { t, language } = useLanguage();
  const graphs = direction.sceneGraphs;
  const { status, plan, retry } = useBlockingPlan(direction, run.id, projectId);
  const places = useMemo(
    () => [...new Set((plan?.scenes ?? []).map((s) => (s.layout?.roomId ? s.layout.place : null)).filter((p): p is string => Boolean(p)))].sort(),
    [plan]
  );
  const rooms = useStageRooms(projectId, backgrounds, places, language);

  return useMemo(() => {
    if (!graphs || Object.keys(graphs).length === 0) return null;
    const stale = direction.sceneGraphDigest !== direction.directionDigest || plan?.current === false;
    const scenes: StageBundle[] = [];
    const failed: string[] = [];
    for (const sceneId of sceneOrder(direction, run.script)) {
      const entry = graphs[sceneId];
      const staged = stagedScene(sceneId, entry);
      if (!staged) {
        failed.push(sceneId);
        continue;
      }
      const planned = plan?.scenes.find((s) => s.sceneId === sceneId);
      const scene = verifiedScene(planned, staged);
      const at: StageStatus = status === 'loading' || status === 'error' ? status : scene ? 'ok' : planned ? 'unreadable' : 'missing';
      const read = scene?.place ? (rooms[scene.place] ?? null) : null;
      const names = sceneNames(t, staged, scene, scene && labelsFit(read, scene) ? read : null, labels, (label) => objectWord(t, label));
      const label = (id: string) => (scene?.objects.some((o) => o.id === id) ? names.name(id) : names.zone(id));
      const bundle: StageBundle = {
        sceneId,
        entry,
        staged,
        status: at,
        scene,
        model: scene ? stageMap(scene, label) : null,
        elsewhere: (zone) => elsewhereMap(zone, names.zone),
        names,
        findings: (plan?.findings ?? []).filter((f) => f.sceneId === sceneId),
        before: scenes[scenes.length - 1] ?? null,
        after: null,
        stale,
        retry,
      };
      if (bundle.before) bundle.before.after = bundle;
      scenes.push(bundle);
    }
    // A scene the plan knows was never staged, of which the page has nothing at all.
    for (const f of plan?.findings ?? []) if (f.code === 'SCENE_NOT_STAGED' && !failed.includes(f.sceneId) && !scenes.some((x) => x.sceneId === f.sceneId)) failed.push(f.sceneId);
    const sceneIds = new Map((direction.direction?.shots ?? []).map((shot) => [shot.shot_id, shot.scene_id]));
    for (const f of plan?.findings ?? []) if (f.shotId && !sceneIds.has(f.shotId)) sceneIds.set(f.shotId, f.sceneId);
    return {
      scenes,
      failed,
      plan: status,
      retry,
      stale,
      find: (shotId: string) => {
        for (const bundle of scenes) {
          const index = bundle.staged.shots.findIndex((s) => s.shotId === shotId);
          if (index >= 0) return { bundle, shot: bundle.staged.shots[index], index };
        }
        return null;
      },
      sceneOf: (shotId: string) => scenes.find((b) => b.staged.shots.some((x) => x.shotId === shotId)) ?? scenes.find((b) => b.sceneId === sceneIds.get(shotId)) ?? null,
    };
  }, [graphs, direction, run.script, rooms, plan, status, retry, t, labels]);
}
