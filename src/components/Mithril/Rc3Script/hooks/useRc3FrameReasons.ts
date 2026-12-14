"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Rc3Frame, Rc3ShotReasons } from "../../services/firestore/types";

export const RC3_FRAME_REASONS_DEBOUNCE_MS = 1000;

export interface Rc3FrameReasonsApi {
  /** The reasons of the frame's current picture; undefined until the server has said. */
  of: (frame: Pick<Rc3Frame, "shotId" | "imageKey"> | undefined) => Rc3ShotReasons | undefined;
  /** Take newer reasons for some pictures: an approval's 409 `reasons_changed` answer, or none once it is saved. */
  update: (frames: Array<Pick<Rc3ShotReasons, "shotId" | "imageKey" | "reasons">>) => void;
}

/** What of a frame can change what the server says about it. */
function signatureOf(frames: Rc3Frame[]): string {
  return JSON.stringify(
    frames.map((f) => [
      f.shotId,
      f.status,
      f.imageKey,
      f.visualQa?.checkedAt ?? null,
      f.approval?.imageKey ?? null,
      f.approval?.approvedAt?.seconds ?? null,
    ])
  );
}

/**
 * #1120 D7: the server's reasons for each shot's frame, read when the storyboard opens and again after its frames
 * change (debounced). The page never works them out itself. A failed read keeps the last good answer.
 */
export function useRc3FrameReasons(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  frames: Rc3Frame[],
  enabled: boolean
): Rc3FrameReasonsApi {
  const [answer, setAnswer] = useState<{ storyboardId: string; shots: Rc3ShotReasons[] } | null>(null);
  const signature = useMemo(() => signatureOf(frames), [frames]);
  const hasFrames = frames.length > 0;
  const readFor = useRef<string | null>(null);
  const latest = useRef(0);

  useEffect(() => {
    if (!enabled || !hasFrames) return;
    // The first read of a storyboard is at once; later ones wait for the frames to settle.
    const delay = readFor.current === storyboardId ? RC3_FRAME_REASONS_DEBOUNCE_MS : 0;
    const timer = setTimeout(async () => {
      readFor.current = storyboardId;
      const request = ++latest.current;
      try {
        const response = await fetch("/api/rc3-approvals/frames/reasons", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ projectId, runId, directionId, storyboardId }),
        });
        if (!response.ok) return;
        const data = (await response.json()) as { frames?: Rc3ShotReasons[] };
        if (request === latest.current && data.frames) setAnswer({ storyboardId, shots: data.frames });
      } catch (error) {
        console.warn("Could not read the RC3 frame reasons:", error);
      }
    }, delay);
    return () => clearTimeout(timer);
  }, [enabled, hasFrames, signature, projectId, runId, directionId, storyboardId]);

  const shots = enabled && answer?.storyboardId === storyboardId ? answer.shots : undefined;

  const of = useCallback<Rc3FrameReasonsApi["of"]>(
    (frame) => shots?.find((s) => s.shotId === frame?.shotId && s.imageKey === frame.imageKey),
    [shots]
  );

  const update = useCallback<Rc3FrameReasonsApi["update"]>((changed) => {
    latest.current += 1; // a read already on its way is older than this
    setAnswer((current) => {
      const known = current?.storyboardId === storyboardId ? current.shots : [];
      const newer: Rc3ShotReasons[] = changed.map((c) => ({ ...c, status: "review", acknowledged: [] }));
      return {
        storyboardId,
        shots: [...known.filter((shot) => !changed.some((c) => c.shotId === shot.shotId)), ...newer],
      };
    });
  }, [storyboardId]);

  return useMemo(() => ({ of, update }), [of, update]);
}
