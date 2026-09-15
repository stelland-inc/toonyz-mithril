export interface SnapPoint {
  time: number;
  source: "playhead" | "grid";
}

export interface SnapResult {
  time: number;
  snapPoint: SnapPoint | null;
}

/** Picks the nearest snap point within `maxDistance`, or passes `target` through unchanged. */
export function resolveSnap({
  target,
  points,
  maxDistance,
}: {
  target: number;
  points: SnapPoint[];
  maxDistance: number;
}): SnapResult {
  let closest: SnapPoint | null = null;
  let closestDistance = Infinity;
  for (const point of points) {
    const distance = Math.abs(target - point.time);
    if (distance <= maxDistance && distance < closestDistance) {
      closestDistance = distance;
      closest = point;
    }
  }
  return { time: closest ? closest.time : target, snapPoint: closest };
}

/** Snap candidates for dragging a trim handle: whole-second ticks, plus the playhead's position if it's parked inside this clip. */
export function buildTrimSnapPoints({
  sourceDuration,
  playheadLocalSec,
}: {
  sourceDuration: number;
  playheadLocalSec: number | null;
}): SnapPoint[] {
  const points: SnapPoint[] = [];
  for (let s = 0; s <= Math.floor(sourceDuration); s++) {
    points.push({ time: s, source: "grid" });
  }
  if (playheadLocalSec !== null) {
    points.push({ time: playheadLocalSec, source: "playhead" });
  }
  return points;
}
