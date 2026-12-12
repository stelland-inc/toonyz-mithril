import { useCallback, useEffect, useState } from 'react';
import { listPicturePins, pinStatePicture, PicturePinError, type PicturePin } from '@/lib/rc4/picturePins';

/** CC-1: the project's picture pins on the character page, and the owner's pin action. Off: nothing is read. */
export interface UsePicturePins {
  pins: PicturePin[];
  /** `recordKey/stateKey` of the pin being made. */
  busy: string | null;
  /** The last pin that failed: its `recordKey/stateKey` and the server's code. */
  failure: { target: string; code: string } | null;
  /** Pin the picture the owner sees (`imageRef`) for the approved version the page shows (`version`). */
  pin: (recordKey: string, stateKey: string, imageRef: string, version: number) => Promise<boolean>;
}

export const pinTarget = (recordKey: string, stateKey: string) => `${recordKey}/${stateKey}`;

export function usePicturePins(projectId: string | null, enabled: boolean): UsePicturePins {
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

  const pin = useCallback(
    async (recordKey: string, stateKey: string, imageRef: string, version: number) => {
      if (!enabled || !projectId) return false;
      const target = pinTarget(recordKey, stateKey);
      setBusy(target);
      setFailure(null);
      try {
        await pinStatePicture(projectId, recordKey, stateKey, imageRef, version);
        await reload();
        return true;
      } catch (error) {
        setFailure({ target, code: error instanceof PicturePinError ? error.code ?? 'failed' : 'failed' });
        return false;
      } finally {
        setBusy(null);
      }
    },
    [enabled, projectId, reload]
  );

  return { pins, busy, failure, pin };
}
