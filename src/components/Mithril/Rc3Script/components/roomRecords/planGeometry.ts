/**
 * World builder: the place pack's geometry as the plan draws it, the same rules as the backend
 * (`app/core/rc4_place_pack.py`): a placement's `box` is its design's footprint unturned (width along x, depth along y,
 * its front toward +y = north), centred where it stands; `rotation` (degrees, clockwise, 0 = north) turns it about
 * that centre. Coordinates are metres; y grows to the north.
 */

export type Pt = [number, number];

export function centreOf(box: number[]): Pt {
  return [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2];
}

export function sizeOf(box: number[]): { w: number; d: number } {
  return { w: box[2] - box[0], d: box[3] - box[1] };
}

/** The four floor corners (back-left, back-right, front-right, front-left): corners 0-1 are the back edge. */
export function footprint(box: number[], rotation: number | null | undefined): Pt[] {
  const [cx, cy] = centreOf(box);
  const { w, d } = sizeOf(box);
  const a = ((rotation ?? 0) * Math.PI) / 180;
  return ([[-w / 2, -d / 2], [w / 2, -d / 2], [w / 2, d / 2], [-w / 2, d / 2]] as Pt[]).map(([lx, ly]) => [
    cx + lx * Math.cos(a) + ly * Math.sin(a),
    cy - lx * Math.sin(a) + ly * Math.cos(a),
  ]);
}

/** A box of size w × d centred on (x, y). */
export function boxAt(x: number, y: number, w: number, d: number): number[] {
  return [round(x - w / 2), round(y - d / 2), round(x + w / 2), round(y + d / 2)];
}

export function round(v: number, places = 3): number {
  const f = 10 ** places;
  return Math.round(v * f) / f;
}

export function bounds(points: Pt[]): { minX: number; minY: number; maxX: number; maxY: number } {
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  return { minX: Math.min(...xs), minY: Math.min(...ys), maxX: Math.max(...xs), maxY: Math.max(...ys) };
}

/** The polygon's area in square metres (shoelace). */
export function area(poly: number[][]): number {
  let s = 0;
  for (let i = 0; i < poly.length; i += 1) {
    const [x0, y0] = poly[i];
    const [x1, y1] = poly[(i + 1) % poly.length];
    s += x0 * y1 - x1 * y0;
  }
  return Math.abs(s) / 2;
}

/** Each wall (edge) of the outline: its number, ends, length and the compass side it faces from inside the room. */
export function walls(poly: number[][]): { index: number; a: Pt; b: Pt; length: number; facing: 'N' | 'E' | 'S' | 'W'; normal: Pt }[] {
  const clockwise = signedArea(poly) < 0;
  return poly.map((p, i) => {
    const q = poly[(i + 1) % poly.length];
    const dx = q[0] - p[0];
    const dy = q[1] - p[1];
    // the outward normal: to the right of the edge for a counter-clockwise outline, to the left otherwise
    const nx = clockwise ? -dy : dy;
    const ny = clockwise ? dx : -dx;
    const facing = Math.abs(nx) > Math.abs(ny) ? (nx > 0 ? 'E' : 'W') : ny > 0 ? 'N' : 'S';
    const len = Math.hypot(nx, ny) || 1;
    return { index: i, a: [p[0], p[1]] as Pt, b: [q[0], q[1]] as Pt, length: Math.hypot(dx, dy), facing, normal: [nx / len, ny / len] as Pt };
  });
}

function signedArea(poly: number[][]): number {
  let s = 0;
  for (let i = 0; i < poly.length; i += 1) {
    const [x0, y0] = poly[i];
    const [x1, y1] = poly[(i + 1) % poly.length];
    s += x0 * y1 - x1 * y0;
  }
  return s / 2;
}

export function compass(yaw: number): string {
  const names = ['north', 'north-east', 'east', 'south-east', 'south', 'south-west', 'west', 'north-west'];
  return names[Math.floor((((yaw % 360) + 360) % 360 + 22.5) / 45) % 8];
}

/** The distance from a point to a wall segment (metres). */
export function segmentDistance(p: Pt, a: Pt, b: Pt): number {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
}

/** The number of the wall of `poly` nearest `p` (the wall a mounted object hangs on). */
export function nearestWall(poly: number[][], p: Pt): number {
  let best = 0;
  let bestD = Infinity;
  walls(poly).forEach((w) => {
    const d = segmentDistance(p, w.a, w.b);
    if (d < bestD - 1e-9) {
      best = w.index;
      bestD = d;
    }
  });
  return best;
}

/**
 * Review M5: after a corner is added or removed the walls are numbered again, so each wall-mounted placement is moved
 * to the wall of the new outline nearest it. Returns the placements whose number changes (written in the same change
 * as the outline).
 */
export function renumberedWalls<O extends { box: number[]; anchor?: string | null; wall?: number | null }>(objects: O[], next: number[][]): O[] {
  const out: O[] = [];
  for (const o of objects) {
    if (o.anchor !== "wall" || o.wall === null || o.wall === undefined) continue;
    const wall = nearestWall(next, centreOf(o.box));
    if (wall !== o.wall) out.push({ ...o, wall });
  }
  return out;
}

/** The two ends of wall `index` of `poly`. */
export function wallEnds(poly: number[][], index: number): [Pt, Pt] {
  const a = poly[index];
  const b = poly[(index + 1) % poly.length];
  return [[a[0], a[1]], [b[0], b[1]]];
}

/** Re-review L-b: the server's wall rule (`wall_errors`): some corner of a turned footprint within `reach` (15 cm) of
 * wall `index`. */
export function touchesWall(poly: number[][], corners: Pt[], index: number, reach = 0.15): boolean {
  const [a, b] = wallEnds(poly, index);
  return corners.some((c) => segmentDistance(c, a, b) <= reach);
}
