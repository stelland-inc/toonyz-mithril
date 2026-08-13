"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { getIdConverter, isBackgroundGlossaryStale } from "../services/firestore/idConverter";
import { getBackgrounds } from "../services/firestore/bgSheet";
import type { BackgroundDocument, IdConverterDocument } from "../services/firestore/types";

type StalenessInput = Pick<BackgroundDocument, "glossaryVersion" | "matchedLocationId">;

/**
 * Glossary version + LOCATION churn diff for the current project (#771 B2-c),
 * paired with the stored `glossaryVersion` of each background sheet.
 *
 * The version is exposed through a getter over a ref rather than as state
 * because its consumers are async write callbacks (`updateBackgroundAngleImage`
 * and friends) that would otherwise capture a stale value from the render they
 * were created in.
 *
 * The per-background stamps come from Firestore rather than the stage-result
 * metadata: `matchedLocationId` and `glossaryVersion` live on the background
 * document only, and the metadata blob the asset lists render from never
 * carried them.
 */
export function useGlossaryStaleness(projectId: string | null | undefined) {
  const [glossaryDoc, setGlossaryDoc] = useState<IdConverterDocument | null>(null);
  const [backgroundsById, setBackgroundsById] = useState<Map<string, StalenessInput>>(new Map());
  const versionRef = useRef<number | undefined>(undefined);

  useEffect(() => {
    if (!projectId) {
      setGlossaryDoc(null);
      setBackgroundsById(new Map());
      versionRef.current = undefined;
      return;
    }

    let cancelled = false;
    Promise.all([getIdConverter(projectId), getBackgrounds(projectId)])
      .then(([idConverter, backgrounds]) => {
        if (cancelled) return;
        setGlossaryDoc(idConverter);
        versionRef.current = idConverter?.glossaryVersion;
        setBackgroundsById(
          new Map(
            backgrounds.map((bg) => [
              bg.id,
              { glossaryVersion: bg.glossaryVersion, matchedLocationId: bg.matchedLocationId },
            ])
          )
        );
      })
      .catch((error) => {
        // Advisory badge only — a failed read means "no badge", never a broken stage.
        console.error("[useGlossaryStaleness] read failed", error);
      });

    return () => {
      cancelled = true;
    };
  }, [projectId]);

  const isBackgroundStale = useCallback(
    (bgId: string): boolean => {
      const background = backgroundsById.get(bgId);
      if (!background) return false;
      return isBackgroundGlossaryStale(glossaryDoc, background);
    },
    [glossaryDoc, backgroundsById]
  );

  const getGlossaryVersion = useCallback(() => versionRef.current, []);

  return { isBackgroundStale, getGlossaryVersion };
}
