import type { Rc3FinishedVideo } from '../../services/firestore/types';

/** #1186 spec section 4: piece i runs from cut i−1 (or 0) to cut i (or the end). */
export function pieces({ cuts, durationSec }: Pick<Rc3FinishedVideo, 'cuts' | 'durationSec'>) {
  return [...cuts, durationSec].map((end, i) => ({ start: cuts[i - 1] ?? 0, end }));
}

/** R11: 10% into the piece, clear of the cut itself, or the chosen position (D16). */
export function pictureTime(piece: { start: number; end: number }, position = 0.1): number {
  return piece.start + position * (piece.end - piece.start);
}

const MIN_PIECE_SEC = 0.5; // #1186 D8, as the backend's check_cuts

/** R16: why these cuts cannot be saved, or null. */
export function cutsProblem(cuts: number[], shots: number, durationSec: number): 'count' | 'short' | null {
  if (cuts.length !== shots - 1) return 'count';
  return pieces({ cuts, durationSec }).some((p) => !(p.end - p.start >= MIN_PIECE_SEC - 1e-6)) ? 'short' : null;
}
