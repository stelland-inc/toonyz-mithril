import type { Rc3FinishedVideo } from '../../services/firestore/types';

/** #1186 spec section 4: piece i runs from cut i−1 (or 0) to cut i (or the end). */
export function pieces({ cuts, durationSec }: Pick<Rc3FinishedVideo, 'cuts' | 'durationSec'>) {
  return [...cuts, durationSec].map((end, i) => ({ start: cuts[i - 1] ?? 0, end }));
}

/** R11: the middle of the piece, or the chosen position (D16). */
export function pictureTime(piece: { start: number; end: number }, position = 0.5): number {
  return piece.start + position * (piece.end - piece.start);
}
