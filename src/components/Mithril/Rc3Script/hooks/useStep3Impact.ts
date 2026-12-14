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
  const target = enabled && projectId && runId && directionId ? `${projectId}/${runId}/${directionId}` : null;
  // Review H-1: the answer belongs to one direction and one refresh. After an approval (a new `refresh`) the earlier
  // answer is not shown while the new one is read: right after an approval it may be wrong.
  const key = target ? `${target}#${String(refresh)}` : null;

  useEffect(() => {
    if (!key || !projectId || !runId || !directionId) return;
    let live = true;
    getStep3Impact(projectId, runId, directionId)
      .then((value) => {
        if (live) setImpact({ key, value });
      })
      // A failed read says nothing: the key above already hides any earlier answer (a read runs only for a new key).
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [key, projectId, runId, directionId]);

  // An answer for another direction or an earlier refresh (or from before the switch went off) is never shown.
  return key && impact?.key === key ? impact.value : null;
}
