/**
 * Step 4 StageBoard map: where the plan's areas, doors and furniture are drawn, seen from above. A schematic, never a
 * measured floor plan.
 *
 * Three kinds of drawing, and the page says which one it is:
 * - `room`: the scene's own room, when the plan knows its walls: each object on its wall, in its order (order 1 is the
 *   leftmost one facing that wall from inside), each area at its wall, the rest in the middle, and the space beyond an
 *   opening outside that opening's wall. Walls, order and openings are known; sizes and distances are not;
 * - `areas`: the areas of a place whose walls are not known, side by side, joined only by the openings the plan names.
 *   Their arrangement says nothing;
 * - `elsewhere`: one area that is not in this scene's layout, alone and joined to nothing.
 *
 * Pure geometry. Nobody is placed anywhere finer than an area.
 */
import type { Rc3BibleRoomReview, Rc3BibleWall } from '@/lib/rc3/rc3Bible';
import { usedZones, type StagePath } from './stageRooms';
import type { StageOpening, StageScene, StageState, StageZone } from './stagePlan';

/** The view's width for a whole room; a small drawing is narrower (`StageMapModel.width`). */
export const VIEW_WIDTH = 1000;

/** The page's own words for a room's areas and furniture. Words only: the geometry is always the plan's. */
export interface RoomLabels {
  roomId: string | null;
  version: number | null;
  zones: Record<string, string>;
  objects: Record<string, string>;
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
  /** Beyond an opening, outside the room. */
  outside: boolean;
  /** In the room, at a wall the plan does not know: it is drawn in the middle, and marked. */
  wallUnknown?: boolean;
  /** Where it is drawn says nothing about where it is in the room. */
  loose?: boolean;
}

export interface MapDoor {
  id: string;
  x: number;
  y: number;
  /** The wall it is in; null where the wall is not known. */
  wall: Rc3BibleWall | null;
  /** Drawn on the edge of this area, for an opening with no known wall: one on each area it joins. */
  edgeOf?: string;
  /** Across the line it stands on, or along the edge. */
  flat?: boolean;
}

export interface MapObject extends Box {
  id: string;
  label: string;
  wall: Rc3BibleWall;
}

/** A line between two areas an opening joins, where the opening is in no known wall. */
export interface MapLink {
  door: string;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

export interface StageMapModel {
  kind: 'room' | 'areas' | 'elsewhere';
  width: number;
  height: number;
  room: Box | null;
  zones: MapZone[];
  doors: MapDoor[];
  links: MapLink[];
  objects: MapObject[];
  /** The same drawing for a narrow screen. */
  narrow: StageMapModel | null;
}

/** How the parts of a room are sized, on a wide and on a narrow drawing. Sizes on the map say nothing about real ones. */
const SIZES = {
  wide: { width: VIEW_WIDTH, band: 176, column: 208, middle: 232, out: 190, outBand: 128 },
  narrow: { width: 700, band: 190, column: 150, middle: 220, out: 160, outBand: 128 },
};
const EDGE = 24;
/** The strip along a wall where its furniture and doors are drawn. */
const STRIP = 54;
const GAP = 10;
const WALLS: Rc3BibleWall[] = ['N', 'E', 'S', 'W'];

const isWall = (value: unknown): value is Rc3BibleWall => WALLS.includes(value as Rc3BibleWall);

/** The words of a Bible review in `language`; null unless the room's current version is approved. */
export function roomLabels(review: Rc3BibleRoomReview | null, language: string): RoomLabels | null {
  const version = review?.currentVersion;
  if (review?.room?.approval?.state !== 'approved' || !version?.zones || version.zones.length === 0) return null;
  return {
    roomId: review.roomId || null,
    version: typeof version.version === 'number' ? version.version : null,
    zones: Object.fromEntries(
      version.zones.map((z) => {
        const labels = (z as { displayLabels?: Record<string, string> }).displayLabels ?? {};
        return [z.zoneId, labels[language] || z.label || ''];
      })
    ),
    objects: Object.fromEntries((version.objects ?? []).map((o) => [o.objectId, o.name || ''])),
  };
}

/** Whether these words are for the very layout the plan used: the same room, in the same version. */
export function labelsFit(labels: RoomLabels | null, scene: StageScene): labels is RoomLabels {
  return Boolean(labels && scene.roomId && labels.roomId === scene.roomId && labels.version !== null && labels.version === scene.layoutVersion);
}

/** Whether the plan knows enough walls to draw the room itself. */
export function hasWalls(scene: StageScene): boolean {
  return scene.source === 'room' && scene.zones.some((z) => !z.outside && z.wall);
}

/** Where along a wall (0 to 1, in drawing order) the `index`-th of `count` things stands. */
function along(wall: Rc3BibleWall, index: number, count: number): number {
  const at = (index + 0.5) / count;
  // Facing the wall from inside, order 1 is on the left: west on N, north on E, east on S, south on W.
  return wall === 'S' || wall === 'W' ? 1 - at : at;
}

function center(box: Box): { x: number; y: number } {
  return { x: box.x + box.w / 2, y: box.y + box.h / 2 };
}

function around(point: { x: number; y: number }, w: number, h: number): Box {
  return { x: point.x - w / 2, y: point.y - h / 2, w, h };
}

/**
 * The scene's room with its walls: furniture in a strip along each wall, the areas of a wall side by side in a band inside
 * it, the rest in the middle. The bands never overlap, whatever the room holds.
 */
function roomMap(scene: StageScene, shown: StageZone[], labelOf: (id: string) => string, size: (typeof SIZES)['wide']): StageMapModel {
  const flat = (wall: Rc3BibleWall) => wall === 'N' || wall === 'S';
  const inside = shown.filter((z) => !z.outside);
  const beyond = new Set(shown.filter((z) => z.outside).map((z) => z.id));
  const byWall = (wall: Rc3BibleWall) =>
    scene.objects.filter((o) => o.wall === wall).sort((a, b) => (a.order ?? 999) - (b.order ?? 999) || a.id.localeCompare(b.id));
  const spot = new Map<string, { wall: Rc3BibleWall; at: number }>();
  for (const wall of WALLS) {
    const items = byWall(wall);
    items.forEach((o, i) => spot.set(o.id, { wall, at: along(wall, i, items.length) }));
  }
  const doorSpots = new Map<string, { wall: Rc3BibleWall; at: number }>();
  for (const opening of scene.openings) {
    // Only a wall the plan itself gives the opening.
    const placed = spot.get(opening.id);
    if (placed) doorSpots.set(opening.id, placed);
  }
  const out = new Set<Rc3BibleWall>();
  for (const opening of scene.openings) {
    const placed = doorSpots.get(opening.id);
    if (placed && opening.between.some((side) => beyond.has(side))) out.add(placed.wall);
  }
  // The areas of each wall, in the order of what stands in them.
  const areas = (wall: Rc3BibleWall) =>
    inside
      .filter((z) => z.wall === wall)
      .map((zone) => {
        const spots = zone.anchors.map((id) => spot.get(id)).filter((x): x is { wall: Rc3BibleWall; at: number } => Boolean(x && x.wall === wall));
        return { zone, at: spots.length ? spots.reduce((sum, x) => sum + x.at, 0) / spots.length : 2 };
      })
      .sort((x, y) => x.at - y.at || x.zone.id.localeCompare(y.zone.id))
      .map(({ zone }) => zone);
  const [north, east, south, west] = WALLS.map(areas);
  const free = inside.filter((z) => !z.wall);

  const used = (wall: Rc3BibleWall) => byWall(wall).length > 0 || [...doorSpots.values()].some((d) => d.wall === wall);
  const strip = (wall: Rc3BibleWall) => (used(wall) ? STRIP : GAP);
  const x = EDGE + (out.has('W') ? size.out : 0);
  const y = EDGE + (out.has('N') ? size.outBand : 0);
  const w = size.width - x - EDGE - (out.has('E') ? size.out : 0);
  const top = north.length ? size.band + GAP : 0;
  const bottom = south.length ? size.band + GAP : 0;
  const rowHeight = 120;
  const tall = Math.max(size.middle, (west.length || 1) * rowHeight, (east.length || 1) * rowHeight);
  const room: Box = { x, y, w, h: strip('N') + top + tall + bottom + strip('S') };
  const inner: Box = { x: x + strip('W'), y: y + strip('N'), w: w - strip('W') - strip('E'), h: room.h - strip('N') - strip('S') };
  // The middle keeps its share of a narrow room.
  const sides = (west.length ? 1 : 0) + (east.length ? 1 : 0);
  const column = sides ? Math.min(size.column, (inner.w - (free.length || north.length || south.length ? 150 : 0)) / sides) : 0;
  const left = west.length ? column + GAP : 0;
  const right = east.length ? column + GAP : 0;
  const zones: MapZone[] = [];
  const share = (list: StageZone[], area: Box, across: boolean) =>
    list.forEach((zone, i) => {
      const step = ((across ? area.w : area.h) + GAP) / list.length;
      zones.push({
        id: zone.id,
        label: labelOf(zone.id),
        outside: false,
        wallUnknown: scene.gaps.includes(`ZONE_WITHOUT_WALL:${zone.id}`),
        loose: !zone.wall && (free.length > 1 || scene.gaps.includes(`ZONE_WITHOUT_WALL:${zone.id}`)),
        ...(across ? { x: area.x + i * step, y: area.y, w: step - GAP, h: area.h } : { x: area.x, y: area.y + i * step, w: area.w, h: step - GAP }),
      });
    });
  share(north, { x: inner.x, y: inner.y, w: inner.w, h: size.band }, true);
  share(south, { x: inner.x, y: inner.y + inner.h - size.band, w: inner.w, h: size.band }, true);
  const between = { y: inner.y + top, h: tall };
  share(west, { x: inner.x, w: column, ...between }, false);
  share(east, { x: inner.x + inner.w - column, w: column, ...between }, false);
  share(free, { x: inner.x + left, w: inner.w - left - right, ...between }, true);

  /** A point of a wall, `depth` inside the room. */
  const onWall = (wall: Rc3BibleWall, at: number, depth: number) => {
    if (wall === 'N') return { x: inner.x + at * inner.w, y: room.y + depth };
    if (wall === 'S') return { x: inner.x + at * inner.w, y: room.y + room.h - depth };
    if (wall === 'W') return { x: room.x + depth, y: inner.y + at * inner.h };
    return { x: room.x + room.w - depth, y: inner.y + at * inner.h };
  };
  const openingIds = new Set(scene.openings.map((o) => o.id));
  const objects: MapObject[] = scene.objects
    .filter((o) => spot.has(o.id) && !openingIds.has(o.id))
    .map((o) => {
      const { wall, at } = spot.get(o.id)!;
      const run = (flat(wall) ? inner.w : inner.h) / byWall(wall).length;
      const length = Math.max(60, Math.min(run * 0.8, 180));
      const depth = STRIP - 14;
      return { id: o.id, label: labelOf(o.id), wall, ...around(onWall(wall, at, STRIP / 2), flat(wall) ? length : depth, flat(wall) ? depth : length) };
    });
  const doors: MapDoor[] = [...doorSpots].map(([id, placed]) => ({ id, ...onWall(placed.wall, placed.at, 0), wall: placed.wall }));

  // The space beyond an opening: outside that opening's wall.
  const placed = new Set(zones.map((z) => z.id));
  const links: MapLink[] = [];
  let apart = 0;
  let below = EDGE + (out.has('S') ? size.outBand : 0);
  for (const opening of scene.openings) {
    const door = doors.find((d) => d.id === opening.id);
    for (const side of opening.between) {
      if (placed.has(side) || !beyond.has(side)) continue;
      placed.add(side);
      if (door?.wall) {
        const boxW = flat(door.wall) ? Math.min(260, room.w) : size.out - 24;
        const boxH = flat(door.wall) ? size.outBand - 22 : 168;
        const keep = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value));
        const p = {
          N: { x: door.x, y: room.y - 16 - boxH / 2 },
          S: { x: door.x, y: room.y + room.h + 16 + boxH / 2 },
          W: { x: room.x - 16 - boxW / 2, y: door.y },
          E: { x: room.x + room.w + 16 + boxW / 2, y: door.y },
        }[door.wall];
        zones.push({
          id: side,
          label: labelOf(side),
          outside: true,
          ...around({ x: flat(door.wall) ? keep(p.x, boxW / 2 + 8, size.width - boxW / 2 - 8) : p.x, y: flat(door.wall) ? p.y : keep(p.y, room.y + boxH / 2, room.y + room.h - boxH / 2) }, boxW, boxH),
        });
        continue;
      }
      // The opening joins them, but which wall it is in is not known: a box apart under the room, with the same door on it.
      const width = Math.min(260, size.width / 2 - 2 * EDGE);
      const base = room.y + room.h + (out.has('S') ? size.outBand : 0) + 46 + Math.floor(apart / 2) * 170;
      const box = { x: EDGE + (apart % 2) * (width + 40), y: base, w: width, h: 130 };
      apart += 1;
      below = base - room.y - room.h + box.h + EDGE;
      zones.push({ id: side, label: labelOf(side), outside: true, loose: true, ...box });
    }
  }
  // An opening in no known wall: on the edge of each area it joins.
  doors.push(...edgeDoors(scene.openings.filter((o) => !doorSpots.has(o.id)), zones));
  return { kind: 'room', width: size.width, height: room.y + room.h + below, room, zones, doors, links, objects, narrow: null };
}

/** Doors on the edges of the areas they join, along the bottom of each from the left, clear of a door between neighbours. */
function edgeDoors(openings: StageOpening[], zones: MapZone[]): MapDoor[] {
  const used = new Map<string, number>();
  const count = new Map<string, number>();
  for (const o of openings) for (const id of new Set(o.between)) count.set(id, (count.get(id) ?? 0) + 1);
  const first = 48;
  return openings.flatMap((o) =>
    [...new Set(o.between)].flatMap((id): MapDoor[] => {
      const zone = zones.find((z) => z.id === id);
      if (!zone) return [];
      const at = used.get(id) ?? 0;
      used.set(id, at + 1);
      return [{ id: o.id, x: zone.x + first + at * Math.min(130, (zone.w - 2 * first) / Math.max(1, (count.get(id) ?? 1) - 1)), y: zone.y + zone.h, wall: null, edgeOf: id, flat: true }];
    })
  );
}

/**
 * Areas whose walls are not known, side by side. Two neighbours an opening joins have it between them; an opening between
 * two areas that do not stand next to each other is drawn on the edge of each, so no door or line ever lies in an area it
 * has nothing to do with.
 */
function areasMap(scene: StageScene, shown: StageZone[], labelOf: (id: string) => string, narrow: boolean): StageMapModel {
  const ids = [...new Set(shown.map((z) => z.id))];
  // Areas joined by an opening stand next to each other where they can.
  const order: string[] = [];
  const visit = (id: string) => {
    if (order.includes(id)) return;
    order.push(id);
    for (const o of scene.openings) if (o.between.includes(id)) o.between.filter((side) => ids.includes(side)).forEach(visit);
  };
  ids.forEach(visit);
  const width = narrow ? 480 : VIEW_WIDTH;
  const columns = narrow ? 1 : order.length <= 3 ? Math.max(1, order.length) : Math.ceil(Math.sqrt(order.length));
  const rows = Math.ceil(order.length / columns);
  const gap = narrow ? 76 : 96;
  const w = (width - 60 - gap * (columns - 1)) / columns;
  const h = narrow ? 180 : rows === 1 ? 330 : 250;
  const outside = new Set(shown.filter((z) => z.outside).map((z) => z.id));
  const cell = new Map(order.map((id, i) => [id, { column: i % columns, row: Math.floor(i / columns) }]));
  const zones: MapZone[] = order.map((id) => {
    const { column, row } = cell.get(id)!;
    return { id, label: labelOf(id), outside: outside.has(id), loose: true, x: 30 + column * (w + gap), y: 30 + row * (h + gap), w, h };
  });
  const box = new Map(zones.map((z) => [z.id, z]));
  const doors: MapDoor[] = [];
  const links: MapLink[] = [];
  const apart: StageOpening[] = [];
  const pairs = new Map<string, StageOpening[]>();
  for (const o of scene.openings) {
    const sides = [...new Set(o.between)].filter((id) => box.has(id));
    const [a, b] = sides.map((id) => cell.get(id)!);
    const next = sides.length === 2 && new Set(o.between).size === 2 && Math.abs(a.column - b.column) + Math.abs(a.row - b.row) === 1;
    if (!next) apart.push(o);
    else {
      const key = [...sides].sort().join('|');
      pairs.set(key, [...(pairs.get(key) ?? []), o]);
    }
  }
  for (const list of pairs.values()) {
    const [a, b] = list[0].between.map((id) => box.get(id)!);
    const across = Math.abs(a.x - b.x) > 1;
    const [first, second] = (across ? a.x < b.x : a.y < b.y) ? [a, b] : [b, a];
    list.forEach((o, i) => {
      const side = (i - (list.length - 1) / 2) * (across ? 110 : 120);
      const link = across
        ? { x1: first.x + first.w, y1: first.y + h / 2 + side, x2: second.x, y2: second.y + h / 2 + side }
        : { x1: first.x + w / 2 + side, y1: first.y + first.h, x2: second.x + w / 2 + side, y2: second.y };
      links.push({ door: o.id, ...link });
      doors.push({ id: o.id, x: (link.x1 + link.x2) / 2, y: (link.y1 + link.y2) / 2, wall: null, flat: !across });
    });
  }
  doors.push(...edgeDoors(apart, zones));
  const edges = doors.some((d) => d.edgeOf) ? 24 : 0;
  return { kind: 'areas', width, height: 60 + edges + rows * h + (rows - 1) * gap, room: null, zones, doors, links, objects: [], narrow: null };
}

/**
 * The main drawing of a scene: its room, or its areas. A space beyond an opening is drawn when someone is in it, passes it
 * or the camera faces it at some point of the scene, so the drawing stays the same from shot to shot.
 */
export function stageMap(scene: StageScene, labelOf: (id: string) => string): StageMapModel {
  const used = usedZones(scene);
  const opens = (id: string) => scene.openings.some((o) => o.between.includes(id));
  const shown = scene.zones.filter((z) => !z.outside || (used.has(z.id) && opens(z.id)));
  if (hasWalls(scene)) return { ...roomMap(scene, shown, labelOf, SIZES.wide), narrow: roomMap(scene, shown, labelOf, SIZES.narrow) };
  // A place with no room model may name an area only as the side of an opening.
  if (scene.source === 'areas') {
    const ids = new Set(shown.map((z) => z.id));
    for (const o of scene.openings) for (const side of o.between) if (!ids.has(side)) {
      ids.add(side);
      shown.push({ id: side, label: '', outside: false, wall: null, anchors: [] });
    }
  }
  return { ...areasMap(scene, shown, labelOf, false), narrow: shown.length > 1 ? areasMap(scene, shown, labelOf, true) : null };
}

/** One area that is not in the scene's layout, drawn alone. */
export function elsewhereMap(zone: string, labelOf: (id: string) => string): StageMapModel {
  const box: MapZone = { id: zone, label: labelOf(zone), outside: false, x: 20, y: 20, w: 380, h: 200 };
  return { kind: 'elsewhere', width: 420, height: 240, room: null, zones: [box], doors: [], links: [], objects: [], narrow: null };
}

export interface MapToken {
  id: string;
  x: number;
  y: number;
  zone: string;
}

export const TOKEN_RADIUS = 30;

/**
 * The people present, spread inside their area in cast order. Someone whose area is not on the map is left out. `along` is
 * the shot's other moment: people keep one spot per area through a shot, and nobody lands on somebody already there.
 */
export function mapTokens(model: StageMapModel, state: StageState, cast: string[], radius: number = TOKEN_RADIUS, along?: StageState): MapToken[] {
  const out: MapToken[] = [];
  const inZone = (s: StageState | undefined, id: string, zone: string) => Boolean(s?.actors[id]?.present && s.actors[id].zone === zone);
  for (const zone of model.zones) {
    const spots = cast.filter((id) => inZone(state, id, zone.id) || inZone(along, id, zone.id));
    const columns = Math.max(1, Math.min(spots.length, Math.floor(zone.w / (radius * 2 + 8)) || 1));
    const rows = Math.ceil(spots.length / columns);
    spots.forEach((id, i) => {
      if (!inZone(state, id, zone.id)) return;
      const row = Math.floor(i / columns);
      const inRow = Math.min(columns, spots.length - row * columns);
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

/**
 * Where to point for someone's facing, or null when the drawing cannot tell a direction. Their own area, or a place whose
 * spot on the drawing says nothing (no known wall, or areas with no floor plan), has no direction: only somebody in the same
 * area, or what an opening between neighbours joins, does. An arrow across anything else would be a made-up direction.
 */
export function facingPoint(model: StageMapModel, openings: StageOpening[], tokens: MapToken[], own: MapToken, facing: string | null): { x: number; y: number } | null {
  if (!facing || facing === own.id) return null;
  const token = tokens.find((x) => x.id === facing);
  if (token && token.zone === own.zone) return { x: token.x, y: token.y };
  const zone = token?.zone ?? (model.zones.some((z) => z.id === facing) ? facing : null);
  if (zone === own.zone) return null;
  const loose = (id: string) => Boolean(model.zones.find((z) => z.id === id)?.loose);
  const through = openings.filter((o) => o.between.includes(own.zone) && (o.id === facing || (zone !== null && o.between.includes(zone))));
  const linked = model.doors.find((d) => !d.edgeOf && through.some((o) => o.id === d.id));
  if (loose(own.zone) || (zone !== null && loose(zone))) {
    // Only straight through the opening that joins the two.
    return linked ? { x: linked.x, y: linked.y } : null;
  }
  if (model.doors.some((d) => d.id === facing && d.edgeOf)) return null;
  return pointOf(model, tokens, facing);
}

export interface DrawnPath {
  actor: string;
  /** Each connected move, as the points its line goes through. A door drawn on two edges makes two lines of one move. */
  lines: Array<{ points: Array<{ x: number; y: number }>; door: string | null; step: number }>;
  /** Where on this drawing they end up: a ring there. `in`: they came into the scene. */
  landing: { x: number; y: number; in: boolean } | null;
}

/** Someone's path on one drawing. Lines only where the plan connects the two areas. */
export function drawPath(model: StageMapModel, path: StagePath, start: MapToken[], end: MapToken[]): DrawnPath {
  const box = new Map(model.zones.map((z) => [z.id, z]));
  const own = (tokens: MapToken[], zone: string) => tokens.find((t) => t.id === path.actor && t.zone === zone);
  const point = (tokens: MapToken[], zone: string) => {
    const token = own(tokens, zone);
    if (token) return { x: token.x, y: token.y };
    const z = box.get(zone);
    return z ? { x: z.x + z.w / 2, y: z.y + z.h / 2 + 18 } : null;
  };
  const lines: DrawnPath['lines'] = [];
  const walked = new Set<string>();
  path.legs.forEach((leg, step) => {
    let a = point(start, leg.from);
    let b = point(end, leg.to);
    if (!a || !b) return;
    const back = walked.has(`${leg.to}|${leg.from}`) || walked.has(`${leg.from}|${leg.to}`);
    walked.add(`${leg.from}|${leg.to}`);
    if (back) {
      // The same way again: beside the first line, so both are seen.
      const length = Math.hypot(b.x - a.x, b.y - a.y) || 1;
      const off = { x: (Math.abs(b.y - a.y) / length) * 22, y: (Math.abs(b.x - a.x) / length) * 22 };
      a = { x: a.x + off.x, y: a.y + off.y };
      b = { x: b.x + off.x, y: b.y + off.y };
    }
    if (!leg.via) {
      lines.push({ points: [a, b], door: null, step });
      return;
    }
    const doors = model.doors.filter((d) => d.id === leg.via);
    const whole = doors.find((d) => !d.edgeOf);
    if (whole) {
      lines.push({ points: [a, { x: whole.x, y: whole.y }, b], door: whole.id, step });
      return;
    }
    // On two edges: up to the one, and on from the other. A door this drawing does not show leads nowhere on it.
    const near = doors.find((d) => d.edgeOf === leg.from);
    const far = doors.find((d) => d.edgeOf === leg.to);
    if (!near || !far) return;
    lines.push({ points: [a, { x: near.x, y: near.y }], door: near.id, step }, { points: [{ x: far.x, y: far.y }, b], door: far.id, step });
  });
  const last = end.find((t) => t.id === path.actor);
  const first = start.find((t) => t.id === path.actor);
  const here = last && (first?.zone !== last.zone || path.enters.length > 0 || path.leaves.length > 0);
  return { actor: path.actor, lines, landing: here ? { x: last.x, y: last.y, in: path.enters.length > 0 } : null };
}

/** Whether the plan states the order of everything along every wall. */
export function orderKnown(scene: StageScene): boolean {
  return WALLS.every((wall) => {
    const here = scene.objects.filter((o) => o.wall === wall);
    return here.length < 2 || (here.every((o) => o.order !== null) && new Set(here.map((o) => o.order)).size === here.length);
  });
}
