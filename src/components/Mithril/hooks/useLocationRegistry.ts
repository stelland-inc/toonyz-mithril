"use client";

import { useCallback, useEffect, useRef } from "react";
import { useProject } from "@/contexts/ProjectContext";
import {
  getLocationRegistry,
  resolveLocationSlug,
  LocationRegistryDocument,
} from "../services/firestore/locationRegistry";

/**
 * Resolves a background's `locationNumber` back to the L_ glossary slug that
 * earned it, via the series-scoped registry (#769), so BgSheet writes can
 * populate `matchedLocationId` on the dominant creation path (#770 B5-a).
 *
 * Fetched once per series and cached in a ref — the registry only grows
 * (new locations append), and refetching on every angle-image completion
 * would mean one read per generated image.
 *
 * Resolves to `undefined` — never `null` — when nothing can be resolved (no
 * `seriesId`, no registry yet, a number that predates it, or a failed read).
 * `undefined` means "leave the stored field alone": the analyze path already
 * writes a glossary-matched `matchedLocationId`, and writing null over it
 * would destroy the reuse lookup (`getBackgroundsByLocationId`). Only the
 * B5-d backfill writes an explicit null, and only as a deliberate flag.
 */
export function useLocationRegistry() {
  const { currentProject } = useProject();
  const seriesId = currentProject?.seriesId;

  const cacheRef = useRef<{ seriesId: string; registry: LocationRegistryDocument | null } | null>(
    null
  );
  const fetchingRef = useRef<Promise<LocationRegistryDocument | null> | null>(null);

  useEffect(() => {
    // Series changed (e.g. navigated to a different project) — drop the stale cache.
    if (cacheRef.current && cacheRef.current.seriesId !== seriesId) {
      cacheRef.current = null;
      fetchingRef.current = null;
    }
  }, [seriesId]);

  const load = useCallback(async (): Promise<LocationRegistryDocument | null> => {
    if (!seriesId) return null;
    if (cacheRef.current && cacheRef.current.seriesId === seriesId) {
      return cacheRef.current.registry;
    }
    if (!fetchingRef.current) {
      // Swallow read failures into null rather than letting a rejected promise
      // stick in the ref — a poisoned ref would reject every later lookup, and
      // the callers chain the Firestore write off this resolve, so the
      // background doc would silently stop being saved.
      fetchingRef.current = getLocationRegistry(seriesId).catch((error) => {
        console.error("[useLocationRegistry] registry read failed", error);
        return null;
      });
    }
    const registry = await fetchingRef.current;
    cacheRef.current = { seriesId, registry };
    return registry;
  }, [seriesId]);

  /**
   * Resolve a stored `locationNumber` to its L_ slug, or `undefined` when it
   * can't be resolved — see the note above on why this is never null.
   */
  const resolveMatchedLocationId = useCallback(
    async (locationNumber: string | undefined): Promise<string | undefined> => {
      if (!locationNumber) return undefined;
      const registry = await load();
      return resolveLocationSlug(registry, locationNumber) ?? undefined;
    },
    [load]
  );

  return { resolveMatchedLocationId };
}
