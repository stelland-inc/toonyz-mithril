'use client';

import { useEffect, useState } from 'react';

import { getIdConverter } from '../../services/firestore/idConverter';
import type { IdConverterEntity } from '../../services/firestore/types';

/**
 * Reads the project's IdConverter glossary once per project (#1013 D6). Used by the script step to
 * list the characters and places the glossary missed. A missing doc or a failed read gives `null`,
 * which the caller treats as "nothing to compare against" (no list, no warning).
 */
export function useRc3Glossary(projectId: string | null | undefined): IdConverterEntity[] | null {
  const [state, setState] = useState<{ projectId: string; glossary: IdConverterEntity[] | null } | null>(null);

  useEffect(() => {
    if (!projectId) return;
    let cancelled = false;
    getIdConverter(projectId)
      .then((doc) => {
        if (!cancelled) setState({ projectId, glossary: doc?.glossary ?? null });
      })
      .catch((err) => {
        console.error('[useRc3Glossary] could not read the glossary', err);
        if (!cancelled) setState({ projectId, glossary: null });
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  // A result from another project never leaks through while the new read is in flight.
  return projectId && state?.projectId === projectId ? state.glossary : null;
}
