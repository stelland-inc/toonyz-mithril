'use client';

import { useEffect, useState } from 'react';
import { subscribeToRc3VoiceBible, type Rc3VoiceProfile } from '../../services/firestore/rc3VoiceBible';

/** One empty list, so a caller that memoises on the result does not recompute on every render. */
const NONE: Rc3VoiceProfile[] = [];

/**
 * Owner decision R3 (2026-11-18): the Voice Bible's profiles as they are now, to tell a clip spoken with an older
 * voice. Read only while `enabled` (some clip carries a Voice Bible record), so a project without one reads
 * nothing. A read that fails leaves the list empty: the page then shows no voice note, and nothing else changes.
 */
export function useRc3VoiceProfiles(
  projectId: string | null | undefined,
  seriesId: string | null | undefined,
  enabled: boolean
): Rc3VoiceProfile[] {
  const [profiles, setProfiles] = useState<Rc3VoiceProfile[]>(NONE);
  useEffect(() => {
    if (!enabled || !projectId) return;
    return subscribeToRc3VoiceBible(projectId, seriesId ?? null, setProfiles, () => setProfiles(NONE));
  }, [enabled, projectId, seriesId]);
  return enabled ? profiles : NONE;
}
