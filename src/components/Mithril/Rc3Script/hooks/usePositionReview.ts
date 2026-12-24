import { useCallback, useEffect, useRef, useState } from "react";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import { readPositionReview, type PositionReview } from "@/lib/rc3/positionReview";
import type { Rc3Direction } from "../../services/firestore/types";

export interface PositionReviewRead {
  /** Off on this server, or a direction that is not finished: nothing is read and nothing is shown. */
  enabled: boolean;
  review: PositionReview | null;
  failed: boolean;
  /** The server's review after an answer. */
  setReview: (review: PositionReview) => void;
  reload: () => void;
}

/** Stage 4A: the position questions of the direction as it is now; read again when its words, its blocking or its answers change. */
export function usePositionReview(projectId: string, runId: string, direction: Rc3Direction): PositionReviewRead {
  const enabled = Boolean(useRc3Config()?.positionReview) && direction.status === "ready" && Boolean(direction.direction);
  const of = `${projectId}/${runId}/${direction.id}/${direction.directionDigest ?? ""}`;
  const blocking = direction.sceneGraphs; // a new object with every change of the document
  const answers = direction.positionReview?.digest;
  const turn = useRef(0); // the latest read or answer: an older read never replaces it
  const shown = useRef(of); // the version the page is at: the reply to an answer about an earlier one is not its review
  const [read, setRead] = useState<{ of: string; review: PositionReview | null; failed: boolean } | null>(null);
  const [again, setAgain] = useState(0);
  useEffect(() => {
    shown.current = of;
    if (!enabled) return;
    const mine = ++turn.current;
    const live = () => turn.current === mine;
    readPositionReview({ projectId, runId, directionId: direction.id })
      .then((review) => live() && setRead({ of, review, failed: false }))
      // what was read before stays, with whatever is being written on it
      .catch(() => live() && setRead((last) => ({ of, review: last?.of === of ? last.review : null, failed: true })));
  }, [enabled, of, blocking, answers, again, projectId, runId, direction.id]);
  const now = enabled && read?.of === of ? read : null; // never another version's questions
  return {
    enabled,
    review: now?.review ?? null,
    failed: now?.failed ?? false,
    setReview: useCallback(
      (review: PositionReview) => {
        if (shown.current !== of) return;
        turn.current += 1;
        setRead({ of, review, failed: false });
      },
      [of]
    ),
    reload: useCallback(() => setAgain((n) => n + 1), []),
  };
}
