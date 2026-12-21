import { useCallback, useEffect, useState } from 'react';
import { isPaidGuardRefusal } from '@/lib/paid/paidGuard';
import {
  cutPinCrops,
  decidePinCrops,
  listPicturePins,
  pinStatePicture,
  PicturePinError,
  sendWholePicture,
  type PicturePin,
} from '@/lib/rc4/picturePins';

/** CC-1: the project's picture pins on the character page, and the owner's pin action. Off: nothing is read. */
export interface UsePicturePins {
  pins: PicturePin[];
  /** CC-2: whether the owner cuts and approves the crops of pinned pictures here (the approved crops switch). */
  cropsOn: boolean;
  /** `recordKey/stateKey` of the pin being made. */
  busy: string | null;
  /** The last pin that failed: its `recordKey/stateKey` and the server's code. */
  failure: { target: string; code: string } | null;
  /** Pin the picture the owner sees (`imageRef`) for the approved version the page shows (`version`). */
  pin: (recordKey: string, stateKey: string, imageRef: string, version: number) => Promise<boolean>;
  /** CC-2: cut the pinned picture's crops (`imageRef`: the pinned picture the owner sees; `force`: cut again). */
  cutCrops: (recordKey: string, stateKey: string, imageRef: string, force: boolean) => Promise<boolean>;
  /** CC-2: approve or reject the cut the owner sees (`cutId`). */
  decideCrops: (recordKey: string, stateKey: string, cutId: string, decision: 'approved' | 'rejected') => Promise<boolean>;
  /** CC-2 phase review M-2: send the pinned picture the owner sees (`imageRef`) whole for this look, no crops. */
  sendWhole: (recordKey: string, stateKey: string, imageRef: string) => Promise<boolean>;
}

export const pinTarget = (recordKey: string, stateKey: string) => `${recordKey}/${stateKey}`;

export function usePicturePins(projectId: string | null, enabled: boolean, cropsEnabled = false): UsePicturePins {
  const [pins, setPins] = useState<PicturePin[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [failure, setFailure] = useState<UsePicturePins['failure']>(null);

  const reload = useCallback(async () => {
    if (!enabled || !projectId) return;
    try {
      setPins((await listPicturePins(projectId)).pins ?? []);
    } catch {
      setPins([]);
    }
  }, [enabled, projectId]);

  useEffect(() => {
    void reload();
  }, [reload]);

  const act = useCallback(
    async (recordKey: string, stateKey: string, run: (project: string) => Promise<unknown>) => {
      if (!enabled || !projectId) return false;
      const target = pinTarget(recordKey, stateKey);
      setBusy(target);
      setFailure(null);
      try {
        await run(projectId);
        await reload();
        return true;
      } catch (error) {
        const code = error instanceof PicturePinError ? error.code ?? 'failed' : 'failed';
        // "Not now" in the paid dialog, or the same cut already sent: nothing failed (the Activity panel says which).
        if (!isPaidGuardRefusal(code)) setFailure({ target, code });
        return false;
      } finally {
        setBusy(null);
      }
    },
    [enabled, projectId, reload]
  );

  const pin = useCallback(
    (recordKey: string, stateKey: string, imageRef: string, version: number) =>
      act(recordKey, stateKey, (project) => pinStatePicture(project, recordKey, stateKey, imageRef, version)),
    [act]
  );

  const cutCrops = useCallback(
    (recordKey: string, stateKey: string, imageRef: string, force: boolean) =>
      act(recordKey, stateKey, (project) => cutPinCrops(project, recordKey, stateKey, imageRef, force)),
    [act]
  );

  const decideCrops = useCallback(
    (recordKey: string, stateKey: string, cutId: string, decision: 'approved' | 'rejected') =>
      act(recordKey, stateKey, (project) => decidePinCrops(project, recordKey, stateKey, cutId, decision)),
    [act]
  );

  const sendWhole = useCallback(
    (recordKey: string, stateKey: string, imageRef: string) =>
      act(recordKey, stateKey, (project) => sendWholePicture(project, recordKey, stateKey, imageRef)),
    [act]
  );

  return { pins, cropsOn: enabled && cropsEnabled, busy, failure, pin, cutCrops, decideCrops, sendWhole };
}
