import { useEffect, useState } from "react";
import type { WebnovelTrailerFrame } from "../types";
import { resolveHardScene, type HardSceneState } from "./hardSceneLookup";

/**
 * Resolve the hard-scene state of every frame (#971). Hashing is async, so the map fills in after
 * the first render. Disabled returns an empty map and does no work.
 */
export function useHardSceneStates(
  frames: WebnovelTrailerFrame[],
  globalProvider: string,
  enabled: boolean,
): Map<string, HardSceneState> {
  const [states, setStates] = useState<Map<string, HardSceneState>>(new Map());

  useEffect(() => {
    if (!enabled) {
      setStates((prev) => (prev.size ? new Map() : prev));
      return;
    }
    let cancelled = false;
    void Promise.all(
      frames.map(async (f) => [f.id, await resolveHardScene(f, f.videoApi || globalProvider, f.selectedVariant ?? "A")] as const),
    )
      .then((entries) => {
        if (!cancelled) setStates(new Map(entries));
      })
      .catch(() => {
        if (!cancelled) setStates(new Map());
      });
    return () => {
      cancelled = true;
    };
  }, [frames, globalProvider, enabled]);

  return states;
}
