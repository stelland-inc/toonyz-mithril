import { useEffect, useState } from 'react';
import { getStep3Impact, type Step3Impact } from '@/lib/rc4/step3Impact';

/**
 * CC-14: CC-3's verdict on the Step 4 direction later steps use, for the Step 3 page. Read only while `enabled` (CC-3's
 * switch, with the records page) and with a direction; again when `refresh` changes (an approval or an answer was
 * taken), so the page says at once what the approval just did. Off, or without a direction, nothing is read and the
 * answer is null; a failed read is null too (the page then says nothing, never "up to date").
 */
export function useStep3Impact(
  projectId: string | null,
  runId: string | null,
  directionId: string | null,
  enabled: boolean,
  refresh: unknown
): Step3Impact | null {
  const [impact, setImpact] = useState<{ key: string; value: Step3Impact } | null>(null);
  const key = enabled && projectId && runId && directionId ? `${projectId}/${runId}/${directionId}` : null;

  useEffect(() => {
    if (!key || !projectId || !runId || !directionId) return;
    let live = true;
    getStep3Impact(projectId, runId, directionId)
      .then((value) => {
        if (live) setImpact({ key, value });
      })
      .catch(() => {
        if (live) setImpact(null);
      });
    return () => {
      live = false;
    };
  }, [key, projectId, runId, directionId, refresh]);

  // An answer for another direction (or from before the switch went off) is never shown.
  return key && impact?.key === key ? impact.value : null;
}
