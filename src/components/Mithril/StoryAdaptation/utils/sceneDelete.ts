import type { DirectionValidationMessage } from "../../services/firestore/types";

/** Index-keyed side data that must be remapped when a scene is removed from
 *  `adaptedScenes` (#735). Mirrors the remap `handleReorderScene` does for a move —
 *  without it, badges and expansion state silently point at the wrong scene. */

/** Drop the deleted scene's validation messages and shift the ones above it down. */
export function remapValidationAfterDelete(
  messages: DirectionValidationMessage[] | undefined,
  deletedIndex: number
): DirectionValidationMessage[] | undefined {
  return messages
    ?.filter((msg) => msg.sceneIndex !== deletedIndex)
    .map((msg) => ({
      ...msg,
      sceneIndex: msg.sceneIndex > deletedIndex ? msg.sceneIndex - 1 : msg.sceneIndex,
    }));
}

/** Keep the detail panel on the same scene after a delete; close it when the open
 *  scene was the one deleted. */
export function remapOpenSceneAfterDelete(
  openSceneIndex: number | null,
  deletedIndex: number
): number | null {
  if (openSceneIndex === null) return null;
  if (openSceneIndex === deletedIndex) return null;
  return openSceneIndex > deletedIndex ? openSceneIndex - 1 : openSceneIndex;
}
