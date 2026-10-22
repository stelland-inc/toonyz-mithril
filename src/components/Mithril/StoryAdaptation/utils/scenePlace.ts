import type {
  AdaptationPlaceContext,
  AdaptedScene,
  ScenePlaceSource,
} from "../../services/firestore/types";

/** What stage 35 knows about where a scene is set (#970).
 *  `unknown` = the draft carries no place data (generated with place continuity off, or before it
 *  existed, or the backend could not build the context); nothing is shown for it. */
export type ScenePlaceState = ScenePlaceSource | "unknown";

/** A scene the backend asked for a place: it stamped `placeSource`, even when it found none. */
function wasAskedForPlace(scene: Pick<AdaptedScene, "placeId" | "placeSource">): boolean {
  return scene.placeSource != null || scene.placeId != null;
}

/**
 * Where the scene's place comes from, recomputed from the scene's current `placeId` and the part's
 * `placeContext` so a director's pick clears the badge at once. Mirrors the backend
 * `classify_place` (`app/core/place_continuity.py`): named in this part's text, carried from the
 * previous part, an ID the source does not support (including a character ID), or none.
 */
export function scenePlaceState(
  scene: Pick<AdaptedScene, "placeId" | "placeSource">,
  placeContext: AdaptationPlaceContext | null | undefined,
): ScenePlaceState {
  if (!placeContext || !wasAskedForPlace(scene)) return "unknown";
  const placeId = scene.placeId?.trim();
  if (!placeId) return "none";
  if (placeContext.partPlaceIds.includes(placeId)) return "text";
  if (placeContext.carriedPlaceId && placeId === placeContext.carriedPlaceId) return "carried";
  return "outside";
}

/** The badge shows for a place the source does not support, or no place at all. */
export function scenePlaceNeedsAttention(state: ScenePlaceState): boolean {
  return state === "outside" || state === "none";
}

export interface PlaceOption {
  id: string;
  name: string;
  /** `carried` = the last place of the previous part; the rest are named in this part. */
  kind: "text" | "carried";
}

/** The places a director can choose: this part's own, then the carried one. A name falls back to the ID. */
export function placeOptions(placeContext: AdaptationPlaceContext | null | undefined): PlaceOption[] {
  if (!placeContext) return [];
  const nameOf = (id: string) => placeContext.placeNames[id] ?? id;
  const options: PlaceOption[] = placeContext.partPlaceIds.map((id) => ({ id, name: nameOf(id), kind: "text" }));
  const carried = placeContext.carriedPlaceId;
  if (carried && !placeContext.partPlaceIds.includes(carried)) {
    options.push({ id: carried, name: nameOf(carried), kind: "carried" });
  }
  return options;
}

/** The display name of a place ID: its glossary name, else the ID itself. */
export function placeName(placeId: string, placeContext: AdaptationPlaceContext | null | undefined): string {
  return placeContext?.placeNames[placeId] ?? placeId;
}

/** The scene fields a director's pick writes. `null` = "Not set". The source is stamped here too,
 *  so the saved scene agrees with what `scenePlaceState` computes. */
export function placePatch(
  placeId: string | null,
  placeContext: AdaptationPlaceContext | null | undefined,
): Pick<AdaptedScene, "placeId" | "placeSource"> {
  const state = scenePlaceState({ placeId, placeSource: "none" }, placeContext);
  return { placeId, placeSource: state === "unknown" ? "none" : state };
}
