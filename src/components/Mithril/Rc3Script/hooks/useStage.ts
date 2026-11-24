'use client';

import { useMemo } from 'react';
import { useLanguage } from '@/contexts/LanguageContext';
import type { Rc3Direction, Rc3Run, Rc3SceneGraphEntry } from '../../services/firestore/types';
import { sceneOrder, stageScene, type StageScene, type StageShot } from '../utils/stagePlan';
import { layoutFits, stageMap, type RoomLayout, type StageMapModel } from '../utils/stageMap';
import { sceneNames, type SceneNames } from '../utils/stageNames';
import { objectWord } from '../utils/stageWords';
import { useStageRooms } from './useStageRoom';

export interface StageBundle {
  sceneId: string;
  entry: Rc3SceneGraphEntry;
  scene: StageScene;
  model: StageMapModel;
  names: SceneNames;
  layout: RoomLayout | null;
  /** The staged scene before this one, in script order. */
  before: StageScene | null;
}

export interface Stage {
  /** Scenes in script order; a scene that was never staged is in `failed`. */
  scenes: StageBundle[];
  failed: Array<{ sceneId: string; error: string | null }>;
  /** The staging belongs to an earlier version of these shots. */
  stale: boolean;
  /** Where a shot is staged, if it is. */
  find: (shotId: string) => { bundle: StageBundle; shot: StageShot; index: number } | null;
}

/** Everything the staging views need, from the stored graphs and the approved rooms. Null when nothing was staged. */
export function useStage(
  direction: Rc3Direction,
  run: Rc3Run,
  projectId: string | null,
  backgrounds: ReadonlyArray<{ id: string; matchedLocationId?: string | null }>,
  labels: Record<string, string>
): Stage | null {
  const { t, language } = useLanguage();
  const graphs = direction.sceneGraphs;
  const placeOf = useMemo(() => {
    const scenes = ((run.script as { scenes?: Array<{ scene_id?: string; location_ref?: string }> } | null)?.scenes ?? []) as Array<{ scene_id?: string; location_ref?: string }>;
    return new Map(scenes.filter((s) => s.scene_id && s.location_ref).map((s) => [s.scene_id!, s.location_ref!]));
  }, [run.script]);
  const places = useMemo(
    () => (graphs ? [...new Set(Object.keys(graphs).map((id) => placeOf.get(id)).filter((p): p is string => Boolean(p)))].sort() : []),
    [graphs, placeOf]
  );
  const rooms = useStageRooms(projectId, backgrounds, places, language);

  return useMemo(() => {
    if (!graphs || Object.keys(graphs).length === 0) return null;
    const scenes: StageBundle[] = [];
    const failed: Stage['failed'] = [];
    let before: StageScene | null = null;
    for (const sceneId of sceneOrder(direction, run.script)) {
      const entry = graphs[sceneId];
      const scene = stageScene(sceneId, entry);
      if (!scene) {
        failed.push({ sceneId, error: entry?.error ?? null });
        continue;
      }
      const read = rooms[placeOf.get(sceneId) ?? ''] ?? null;
      const room = read ? { ...read, objects: read.objects.map((o) => ({ ...o, label: objectWord(t, o.label) })) } : null;
      const layout = layoutFits(room, scene) ? room : null;
      const names = sceneNames(t, scene, layout, labels);
      scenes.push({ sceneId, entry, scene, layout, names, model: stageMap(scene, layout, (id) => names.zone(id)), before });
      before = scene;
    }
    return {
      scenes,
      failed,
      stale: direction.sceneGraphDigest !== direction.directionDigest,
      find: (shotId: string) => {
        for (const bundle of scenes) {
          const index = bundle.scene.shots.findIndex((s) => s.shotId === shotId);
          if (index >= 0) return { bundle, shot: bundle.scene.shots[index], index };
        }
        return null;
      },
    };
  }, [graphs, direction, run.script, rooms, placeOf, t, labels]);
}
