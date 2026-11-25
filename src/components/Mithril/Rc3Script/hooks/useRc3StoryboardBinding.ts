import { useCallback, useState } from 'react';

/**
 * R0.3 of the room audit (owner decisions D3, D4): repair one storyboard frame's background.
 *
 * A plain synchronous POST to the binding proxy, like the frame text edit: the backend checks the
 * change, writes the storyboard doc, and the storyboard subscription brings the result back.
 */

export type Rc3BindingAction = 'use_scene_background' | 'mark_no_background';

export type Rc3BindingResult =
  | { success: true; storyboardDigest: string }
  | { success: false; code: string };

interface UseRc3StoryboardBindingOptions {
  projectId: string | null;
  runId: string | null;
  directionId: string | null;
  storyboardId: string | null;
  /** `storyboard.storyboardDigest` the PD is looking at: the optimistic lock. */
  baseDigest: string | null;
}

export function useRc3StoryboardBinding({
  projectId,
  runId,
  directionId,
  storyboardId,
  baseDigest,
}: UseRc3StoryboardBindingOptions) {
  const [pendingShotId, setPendingShotId] = useState<string | null>(null);
  const [errorCode, setErrorCode] = useState<string | null>(null);

  const bind = useCallback(
    async (shotId: string, action: Rc3BindingAction, reason?: string): Promise<Rc3BindingResult> => {
      if (!projectId || !runId || !directionId || !storyboardId || !baseDigest) {
        return { success: false, code: 'storyboard_not_editable' };
      }
      setPendingShotId(shotId);
      setErrorCode(null);
      try {
        const response = await fetch('/api/rc3-storyboard/orchestrator/binding', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ projectId, runId, directionId, storyboardId, baseDigest, shotId, action, reason }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
          const code: string = typeof data.code === 'string' ? data.code : 'binding_failed';
          setErrorCode(code);
          return { success: false, code };
        }
        return { success: true, storyboardDigest: data.storyboardDigest };
      } catch {
        setErrorCode('network_error');
        return { success: false, code: 'network_error' };
      } finally {
        setPendingShotId(null);
      }
    },
    [projectId, runId, directionId, storyboardId, baseDigest]
  );

  return { bind, pendingShotId, errorCode };
}
