/**
 * Step 4 staging map: where a scene's areas, doors and furniture are drawn, seen from above.
 *
 * Two kinds of map, and the page says which one it is:
 * - with a room layout (the approved Background Bible version that names the same areas): each object on its wall, in its
 *   order (order 1 is the leftmost one facing that wall from inside), each area at its wall, the rest in the middle, and
 *   a space beyond a door outside that door's wall. Walls and order are known; sizes and distances are not;
 * - without one: the areas side by side, joined by the doors staging names. Their arrangement says nothing.
 *
 * Pure geometry in a 1000-wide view. Nobody is placed anywhere finer than an area.
 */
import type { Rc3BibleRoomReview, Rc3BibleWall } from '@/lib/rc3/rc3Bible';
import type { StageOpening, StageScene, StageState } from './stagePlan';

/** The view's width; its height depends on what is drawn (`StageMapModel.height`). */
export const VIEW_WIDTH = 1000;

export interface RoomZone {
  id: string;
  label: string;
  wall: Rc3BibleWall | null;
  anchors: string[];
}

export interface RoomObject {
  id: string;
  label: string;
  wall: Rc3BibleWall | null;
  order: number | null;
}

/** The part of an approved room layout the map uses. */
export interface RoomLayout {
  version: number | null;
  zones: RoomZone[];
  objects: RoomObject[];
}

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface MapZone extends Box {
  id: string;
  label: string;
  /** Beyond a door, outside the room. */
  outside: boolean;
}

export interface MapDoor {
  id: string;
  x: number;
  y: number;
  /** The wall it is in; null on a map without a floor plan. */
  wall: Rc3BibleWall | null;
}

export interface MapObject extends Box {
  id: string;
  label: string;
  wall: Rc3BibleWall;
}

export interface StageMapModel {
  hasPlan: boolean;
  height: number;
  room: Box | null;
  zones: MapZone[];
  doors: MapDoor[];
  objects: MapObject[];
}

const WALL_DEPTH = 46;
/** The room a floor plan is drawn in: as wide as the view allows, with room outside only the walls that lead out. */
function roomBox(out: Set<Rc3BibleWall>): Box {
  const left = out.has('W') ? 176 : 26;
  const right = out.has('E') ? 176 : 26;
  const top = out.has('N') ? 118 : 26;
  return { x: left, y: top, w: VIEW_WIDTH - left - right, h: 500 };
}
const WALLS: Rc3BibleWall[] = ['N', 'E', 'S', 'W'];

const isWall = (value: unknown): value is Rc3BibleWall => WALLS.includes(value as Rc3BibleWall);

/** The room layout of a Bible review, with labels in `language`; null unless the room's current version is approved. */
export function roomLayout(review: Rc3BibleRoomReview | null, language: string): RoomLayout | null {
  const version = review?.currentVersion;
  if (review?.room?.approval?.state !== 'approved' || !version?.zones || version.zones.length === 0) return null;
  return {
    version: typeof version.version === 'number' ? version.version : null,
    zones: version.zones.map((z) => {
      const labels = (z as { displayLabels?: Record<string, string> }).displayLabels ?? {};
      return { id: z.zoneId, label: labels[language] || z.label || z.zoneId, wall: isWall(z.wall) ? z.wall : null, anchors: z.anchors ?? [] };
    }),
    objects: (version.objects ?? []).map((o) => ({
      id: o.objectId,
      label: o.name || o.objectId,
      wall: isWall(o.against) ? o.against : null,
      order: typeof o.order === 'number' ? o.order : null,
    })),
  };
}

/** Whether a layout describes the room this scene was staged in: every area inside the room is one of its areas. */
export function layoutFits(layout: RoomLayout | null, scene: StageScene): layout is RoomLayout {
  if (!layout) return false;
  const known = new Set(layout.zones.map((z) => z.id));
  return scene.zones.length > 0 && scene.zones.every((z) => known.has(z.id) || isOutside(z.id, scene, known));
}

function isOutside(id: string, scene: StageScene, known: Set<string>): boolean {
  return !known.has(id) && scene.openings.some((o) => o.between.includes(id) && o.between.some((side) => known.has(side)));
}

/** Where along a wall (0 to 1, in drawing order) the `index`-th of `count` things stands. */
function along(wall: Rc3BibleWall, index: number, count: number): number {
  const at = (index + 0.5) / count;
  // Facing the wall from inside, order 1 is on the left: west on N, north on E, east on S, south on W.
  return wall === 'S' || wall === 'W' ? 1 - at : at;
}

const CORNER_X = 222;
const CORNER_Y = 152;

/** A point near a wall, `depth` inside the room. The corners are left free so two walls never share a spot. */
function nearWall(room: Box, wall: Rc3BibleWall, at: number, depth: number): { x: number; y: number } {
  const acrossX = room.x + CORNER_X + at * (room.w - CORNER_X * 2);
  const acrossY = room.y + CORNER_Y + at * (room.h - CORNER_Y - 44);
  if (wall === 'N') return { x: acrossX, y: room.y + depth };
  if (wall === 'S') return { x: acrossX, y: room.y + room.h - depth };
  if (wall === 'W') return { x: room.x + depth, y: acrossY };
  return { x: room.x + room.w - depth, y: acrossY };
}

function center(box: Box): { x: number; y: number } {
  return { x: box.x + box.w / 2, y: box.y + box.h / 2 };
}

function around(point: { x: number; y: number }, w: number, h: number): Box {
  return { x: point.x - w / 2, y: point.y - h / 2, w, h };
}

/** The map of a scene in its approved room. */
function planMap(scene: StageScene, layout: RoomLayout, labelOf: (id: string) => string): StageMapModel {
  const byWall = (wall: Rc3BibleWall) =>
    layout.objects.filter((o) => o.wall === wall).sort((a, b) => (a.order ?? 999) - (b.order ?? 999) || a.id.localeCompare(b.id));
  const spot = new Map<string, { wall: Rc3BibleWall; at: number }>();
  for (const wall of WALLS) {
    const items = byWall(wall);
    items.forEach((o, i) => spot.set(o.id, { wall, at: along(wall, i, items.length) }));
  }
  const known = new Set(layout.zones.map((z) => z.id));
  const doorSpots = new Map<string, { wall: Rc3BibleWall; at: number }>();
  for (const opening of scene.openings) {
    const placed = spot.get(opening.id) ?? anchorSpot(opening, layout, spot);
    if (placed) doorSpots.set(opening.id, placed);
  }
  const out = new Set<Rc3BibleWall>();
  for (const opening of scene.openings) {
    const placed = doorSpots.get(opening.id);
    if (placed && opening.between.some((side) => !known.has(side))) out.add(placed.wall);
  }
  const room = roomBox(out);
  const runX = room.w - CORNER_X * 2;
  const runY = room.h - CORNER_Y - 44;
  const flat = (wall: Rc3BibleWall) => wall === 'N' || wall === 'S';
  const openingIds = new Set(scene.openings.map((o) => o.id));

  const objects: MapObject[] = layout.objects
    .filter((o) => spot.has(o.id) && !openingIds.has(o.id))
    .map((o) => {
      const { wall, at } = spot.get(o.id)!;
      const run = ((flat(wall) ? runX : runY) / byWall(wall).length) * 0.84;
      const size = Math.max(72, Math.min(run, flat(wall) ? 168 : 132));
      const p = nearWall(room, wall, at, WALL_DEPTH / 2 + 6);
      return { id: o.id, label: o.label, wall, ...around(p, flat(wall) ? size : WALL_DEPTH, flat(wall) ? WALL_DEPTH : size) };
    });

  const doors: MapDoor[] = [...doorSpots].map(([id, placed]) => ({ id, ...nearWall(room, placed.wall, placed.at, 0), wall: placed.wall }));

  const zones: MapZone[] = [];
  for (const wall of WALLS) {
    const here = layout.zones
      .filter((z) => z.wall === wall)
      .map((z) => {
        const spots = z.anchors.map((id) => spot.get(id)).filter((s): s is { wall: Rc3BibleWall; at: number } => Boolean(s && s.wall === wall));
        return { zone: z, at: spots.length ? spots.reduce((sum, s) => sum + s.at, 0) / spots.length : null };
      })
      .sort((a, b) => (a.at ?? 2) - (b.at ?? 2) || a.zone.id.localeCompare(b.zone.id));
    here.forEach(({ zone, at }, i) => {
      const place = at ?? (i + 0.5) / here.length;
      const w = flat(wall) ? Math.min(176, (runX / here.length) * 0.95) : 160;
      const h = flat(wall) ? 128 : Math.min(132, (runY / here.length) * 0.95);
      zones.push({ id: zone.id, label: zone.label, outside: false, ...around(nearWall(room, wall, place, flat(wall) ? 130 : 144), w, h) });
    });
  }
  const free = layout.zones.filter((z) => !z.wall);
  free.forEach((zone, i) => {
    const width = Math.min(260, 420 / free.length);
    const x = room.x + room.w / 2 + (i - (free.length - 1) / 2) * (width + 14);
    zones.push({ id: zone.id, label: zone.label, outside: false, ...around({ x, y: room.y + room.h * 0.66 }, width, 170) });
  });
  // A space beyond a door: outside that door's wall.
  const placed = new Set(zones.map((z) => z.id));
  for (const opening of scene.openings) {
    const door = doors.find((d) => d.id === opening.id);
    for (const side of opening.between) {
      if (placed.has(side) || !door?.wall) continue;
      placed.add(side);
      const p = {
        N: { x: door.x, y: room.y - 64 },
        S: { x: door.x, y: room.y + room.h + 64 },
        W: { x: room.x - 92, y: door.y },
        E: { x: room.x + room.w + 92, y: door.y },
      }[door.wall];
      zones.push({ id: side, label: labelOf(side), outside: true, ...around(p, flat(door.wall) ? 250 : 152, flat(door.wall) ? 96 : 132) });
    }
  }
  return { hasPlan: true, height: room.y + room.h + (out.has('S') ? 122 : 26), room, zones, doors, objects };
}

/** A door the layout does not list as an object: at the wall of the area beside it. */
function anchorSpot(opening: StageOpening, layout: RoomLayout, spot: Map<string, { wall: Rc3BibleWall; at: number }>) {
  const zone = layout.zones.find((z) => z.wall && opening.between.includes(z.id));
  if (!zone?.wall) return null;
  const anchored = zone.anchors.map((a) => spot.get(a)).find(Boolean);
  return anchored ?? { wall: zone.wall, at: 0.5 };
}

/** The areas of a scene with no floor plan: side by side, doors between the two areas they join. */
function looseMap(scene: StageScene, labelOf: (id: string) => string): StageMapModel {
  const ids = scene.zones.map((z) => z.id);
  for (const o of scene.openings) for (const side of o.between) if (!ids.includes(side)) ids.push(side);
  // Areas joined by a door stand next to each other.
  const order: string[] = [];
  const visit = (id: string) => {
    if (order.includes(id)) return;
    order.push(id);
    for (const o of scene.openings) if (o.between.includes(id)) o.between.filter((side) => ids.includes(side)).forEach(visit);
  };
  ids.forEach(visit);
  const columns = order.length <= 3 ? Math.max(1, order.length) : Math.ceil(Math.sqrt(order.length));
  const rows = Math.ceil(order.length / columns);
  const gap = 64;
  const w = (VIEW_WIDTH - 60 - gap * (columns - 1)) / columns;
  const h = rows === 1 ? 330 : 250;
  const named = new Set(scene.zones.map((z) => z.id));
  const zones: MapZone[] = order.map((id, i) => ({
    id,
    label: labelOf(id),
    outside: !named.has(id),
    x: 30 + (i % columns) * (w + gap),
    y: 30 + Math.floor(i / columns) * (h + gap),
    w,
    h,
  }));
  const box = new Map(zones.map((z) => [z.id, z]));
  const doors: MapDoor[] = scene.openings.flatMap((o) => {
    const sides = o.between.map((id) => box.get(id)).filter((z): z is MapZone => Boolean(z));
    if (sides.length === 0) return [];
    if (sides.length === 1) return [{ id: o.id, x: sides[0].x + sides[0].w, y: sides[0].y + sides[0].h / 2, wall: null }];
    const a = center(sides[0]);
    const b = center(sides[1]);
    return [{ id: o.id, x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, wall: null }];
  });
  return { hasPlan: false, height: 60 + rows * h + (rows - 1) * gap, room: null, zones, doors, objects: [] };
}

export function stageMap(scene: StageScene, layout: RoomLayout | null, labelOf: (id: string) => string): StageMapModel {
  return layoutFits(layout, scene) ? planMap(scene, layout, labelOf) : looseMap(scene, labelOf);
}

export interface MapToken {
  id: string;
  x: number;
  y: number;
  zone: string;
}

export const TOKEN_RADIUS = 30;

/** The people present, spread inside their area in cast order. Someone whose area is not on the map is left out. */
export function mapTokens(model: StageMapModel, state: StageState, cast: string[], radius: number = TOKEN_RADIUS): MapToken[] {
  const out: MapToken[] = [];
  for (const zone of model.zones) {
    const here = cast.filter((id) => state.actors[id]?.present && state.actors[id].zone === zone.id);
    const columns = Math.max(1, Math.min(here.length, Math.floor(zone.w / (radius * 2 + 8)) || 1));
    const rows = Math.ceil(here.length / columns);
    here.forEach((id, i) => {
      const row = Math.floor(i / columns);
      const inRow = Math.min(columns, here.length - row * columns);
      // Wide areas spread people out; it is still only "somewhere in this area".
      const step = Math.max(radius * 2 + 10, Math.min(zone.w / Math.max(inRow, 2), 230));
      const x = zone.x + zone.w / 2 + ((i % columns) - (inRow - 1) / 2) * step;
      // The label sits at the top of the area; people stand below it.
      const y = zone.y + zone.h / 2 + 18 + (row - (rows - 1) / 2) * (radius * 2 + 6);
      out.push({ id, x, y, zone: zone.id });
    });
  }
  return out;
}

/** The point something with this id has on the map: a person, a door, an object or an area. Null for free words. */
export function pointOf(model: StageMapModel, tokens: MapToken[], id: string | null): { x: number; y: number } | null {
  if (!id) return null;
  const token = tokens.find((t) => t.id === id);
  if (token) return { x: token.x, y: token.y };
  const door = model.doors.find((d) => d.id === id);
  if (door) return { x: door.x, y: door.y };
  const object = model.objects.find((o) => o.id === id);
  if (object) return center(object);
  const zone = model.zones.find((z) => z.id === id);
  return zone ? center(zone) : null;
}

/** The people present whose area the map does not show (or staging did not state). */
export function unplaced(model: StageMapModel, state: StageState, cast: string[]): string[] {
  const known = new Set(model.zones.map((z) => z.id));
  return cast.filter((id) => state.actors[id]?.present && !known.has(state.actors[id].zone ?? ''));
}
