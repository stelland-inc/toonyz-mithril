import type { IdConverterEntity, Rc3Run } from "../../services/firestore/types";
import { spellId } from "./entityLabels";

/** Reading an RC3 script's scenes, places and scene headings (#1070). */

export interface ScreenplayBeat {
  beat_id: string;
  kind: string;
  text: string;
  actor_refs: string[];
  /** The paragraphs the beat was written from (`P0001`). */
  source_refs: string[];
  delivery: string;
}

export interface ScreenplayScene {
  scene_id: string;
  location_ref: string;
  time_context: string;
  purpose: string;
  estimated_duration_sec?: number;
  beats: ScreenplayBeat[];
}

const str = (value: unknown): string => (typeof value === "string" ? value : "");

const isObject = (value: unknown): value is Record<string, unknown> => Boolean(value) && typeof value === "object";

export function scenesOf(script: Rc3Run["script"] | undefined): ScreenplayScene[] {
  const scenes = (script as { scenes?: unknown } | null | undefined)?.scenes;
  if (!Array.isArray(scenes)) return [];
  return scenes.filter(isObject).map((scene) => ({
    scene_id: str(scene.scene_id),
    location_ref: str(scene.location_ref),
    time_context: str(scene.time_context),
    purpose: str(scene.purpose),
    estimated_duration_sec: typeof scene.estimated_duration_sec === "number" ? scene.estimated_duration_sec : undefined,
    beats: (Array.isArray(scene.beats) ? scene.beats : []).filter(isObject).map((beat) => ({
      beat_id: str(beat.beat_id),
      kind: str(beat.kind),
      text: str(beat.text),
      actor_refs: Array.isArray(beat.actor_refs) ? beat.actor_refs.map(String) : [],
      source_refs: Array.isArray(beat.source_refs) ? beat.source_refs.map(String) : [],
      delivery: str(beat.delivery),
    })),
  }));
}

/** Glossary names of places (and every other variant), by ID. */
export function placeNames(glossary: IdConverterEntity[] | null | undefined): Map<string, string> {
  const names = new Map<string, string>();
  for (const entity of glossary ?? []) {
    for (const variant of entity?.variants ?? []) {
      const id = str(variant?.id);
      if (id && str(entity.name) && !names.has(id)) names.set(id, str(entity.name));
    }
  }
  return names;
}

/** "place — time". A place the glossary does not name is spelled from its ID ("L_OLD_STATION" → "Old Station"). */
export function sceneSlug(scene: Pick<ScreenplayScene, "location_ref" | "time_context">, places: Map<string, string>): string {
  const place = scene.location_ref ? places.get(scene.location_ref) ?? spellId(scene.location_ref) : "";
  return [place, scene.time_context].filter(Boolean).join(" — ");
}
