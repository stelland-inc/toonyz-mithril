'use client';

import { useCallback, useEffect, useState } from 'react';

import { getStyleProfile, saveStyleProfile } from '../../services/firestore/propDesigner';
import type { StyleProfile } from '../../services/firestore/types';

export interface UseRc3StyleProfile {
  profile: StyleProfile | null;
  /** Save the anchors and rules, stamp the style text as `styleKeyword`, then re-read (#1002). */
  save: (anchors: string[], styleRules: string, styleKeyword: string) => Promise<void>;
  /** #1209: read again after a write made elsewhere. */
  reload: () => Promise<void>;
}

/**
 * The project's style profile, shared with Prop Designer (`propDesigner/settings.styleProfile`).
 * Read once per project: the draws read it on the server, so no live listener (#1002 D3).
 */
export function useRc3StyleProfile(projectId: string | null): UseRc3StyleProfile {
  const [profile, setProfile] = useState<StyleProfile | null>(null);

  useEffect(() => {
    setProfile(null);
    if (!projectId) return;
    let cancelled = false;
    getStyleProfile(projectId)
      .then((p) => {
        if (!cancelled) setProfile(p);
      })
      .catch(() => {
        if (!cancelled) setProfile(null);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  const save = useCallback(
    async (anchors: string[], styleRules: string, styleKeyword: string) => {
      if (!projectId) return;
      await saveStyleProfile(projectId, { anchors, styleRules, styleKeyword });
      setProfile(await getStyleProfile(projectId));
    },
    [projectId]
  );

  const reload = useCallback(async () => {
    if (projectId) setProfile(await getStyleProfile(projectId));
  }, [projectId]);

  return { profile, save, reload };
}
