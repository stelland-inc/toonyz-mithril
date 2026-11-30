'use client';

import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import type { RoomObject, RoomPage, RoomWallId } from '@/lib/rc4/roomRecords';
import { codeOf, objectName, openingKind, PLAN_WALL_KEY, roomTitle } from './roomWords';

/**
 * S3-302: a schematic plan of the room seen from above, north wall at the top (east right, south bottom, west left).
 * Each wall's objects are drawn along it, as seen from inside facing that wall (its left to its right): an object with
 * a known place on the wall sits in its third(s); the others are spread evenly in their order. A door or doorway is a
 * gap in the wall (a door with its swing arc), a window a double line on the wall, anything else a small labelled box
 * just inside. Suggested things are dashed, decided ones solid. Objects not on a wall are listed beside the plan.
 */

const MIN = 40;
const MAX = 200;
const SIZE = MAX - MIN;
const HALF_GAP = 0.08; // of a wall's length

const THIRD_CENTRE: Record<string, number> = { left: 1 / 6, centre: 1 / 2, right: 5 / 6 };

/** A point on a wall at `t` (0 at the left of the wall seen from inside, 1 at its right), `inset` towards the room. */
function along(wall: RoomWallId, t: number, inset = 0): [number, number] {
  switch (wall) {
    case 'N':
      return [MIN + t * SIZE, MIN + inset];
    case 'E':
      return [MAX - inset, MIN + t * SIZE];
    case 'S':
      return [MAX - t * SIZE, MAX - inset];
    case 'W':
      return [MIN + inset, MAX - t * SIZE];
  }
}

/** Where each object of a wall sits along it (0..1). */
export function wallPositions(objects: RoomObject[]): Map<string, number> {
  const out = new Map<string, number>();
  const free: RoomObject[] = [];
  for (const object of objects) {
    const slot = codeOf(object.slot);
    const thirds = slot ? slot.split(' ').filter((part) => part in THIRD_CENTRE) : [];
    if (thirds.length) {
      const first = THIRD_CENTRE[thirds[0]];
      const last = THIRD_CENTRE[thirds[thirds.length - 1]];
      out.set(object.objectId, (first + last) / 2);
    } else {
      free.push(object);
    }
  }
  const order = (object: RoomObject) => Number(codeOf(object.order) ?? Number.POSITIVE_INFINITY);
  const sorted = free
    .map((object, index) => ({ object, index }))
    .sort((a, b) => order(a.object) - order(b.object) || a.index - b.index);
  sorted.forEach(({ object }, i) => out.set(object.objectId, (i + 1) / (sorted.length + 1)));
  return out;
}

const dash = (object: RoomObject) => (object.decided ? undefined : '3 2');
const short = (text: string) => (text.length > 12 ? `${text.slice(0, 11)}…` : text);

function WallDrawing({ wall, objects, language }: { wall: RoomWallId; objects: RoomObject[]; language: string }) {
  const positions = wallPositions(objects);
  const gaps = objects
    .filter((object) => {
      const kind = openingKind(object);
      return kind === 'door' || kind === 'doorway';
    })
    .map((object) => positions.get(object.objectId) ?? 0.5)
    .map((t) => [Math.max(0, t - HALF_GAP), Math.min(1, t + HALF_GAP)] as const)
    .sort((a, b) => a[0] - b[0]);
  // The wall line, broken at each door and doorway.
  const segments: Array<[number, number]> = [];
  let from = 0;
  for (const [start, end] of gaps) {
    if (start > from) segments.push([from, start]);
    from = Math.max(from, end);
  }
  if (from < 1) segments.push([from, 1]);

  return (
    <g data-wall={wall}>
      {segments.map(([a, b], i) => {
        const [x1, y1] = along(wall, a);
        const [x2, y2] = along(wall, b);
        return <line key={i} x1={x1} y1={y1} x2={x2} y2={y2} stroke="currentColor" strokeWidth={3} />;
      })}
      {objects.map((object) => {
        const t = positions.get(object.objectId) ?? 0.5;
        const kind = openingKind(object);
        const name = objectName(object, language);
        if (kind === 'door' || kind === 'doorway') {
          if (kind === 'doorway') {
            return (
              <g key={object.objectId} data-object={object.objectId}>
                <title>{name}</title>
              </g>
            );
          }
          // A quarter-circle swing into the room, hinged at the gap's left end (every wall is the north one turned).
          const [hx, hy] = along(wall, t - HALF_GAP);
          const [ex, ey] = along(wall, t + HALF_GAP);
          const [ox, oy] = along(wall, t - HALF_GAP, HALF_GAP * 2 * SIZE);
          const r = HALF_GAP * 2 * SIZE;
          return (
            <g key={object.objectId} data-object={object.objectId}>
              <title>{name}</title>
              <line x1={hx} y1={hy} x2={ox} y2={oy} stroke="currentColor" strokeWidth={1} strokeDasharray={dash(object)} />
              <path
                d={`M ${ox} ${oy} A ${r} ${r} 0 0 0 ${ex} ${ey}`}
                fill="none"
                stroke="currentColor"
                strokeWidth={1}
                strokeDasharray={dash(object)}
              />
            </g>
          );
        }
        if (kind === 'window') {
          const [ax, ay] = along(wall, t - HALF_GAP, -2.5);
          const [bx, by] = along(wall, t + HALF_GAP, -2.5);
          const [cx, cy] = along(wall, t - HALF_GAP, 2.5);
          const [dx, dy] = along(wall, t + HALF_GAP, 2.5);
          return (
            <g key={object.objectId} data-object={object.objectId}>
              <title>{name}</title>
              <line x1={ax} y1={ay} x2={bx} y2={by} stroke="currentColor" strokeWidth={1.5} strokeDasharray={dash(object)} />
              <line x1={cx} y1={cy} x2={dx} y2={dy} stroke="currentColor" strokeWidth={1.5} strokeDasharray={dash(object)} />
            </g>
          );
        }
        const [x, y] = along(wall, t, 14);
        return (
          <g key={object.objectId} data-object={object.objectId}>
            <title>{name}</title>
            <rect
              x={x - 18}
              y={y - 6}
              width={36}
              height={12}
              rx={2}
              fill="none"
              stroke="currentColor"
              strokeWidth={1}
              strokeDasharray={dash(object)}
            />
            <text x={x} y={y + 2.5} fontSize={6.5} textAnchor="middle" fill="currentColor">
              {short(name)}
            </text>
          </g>
        );
      })}
    </g>
  );
}

export function RoomPlan({ page }: { page: RoomPage }) {
  const { t, language } = useLanguage();
  const label = interpolate(t('rc4_room_plan_label'), { name: roomTitle(page, t, language) });
  const compass: Array<[RoomWallId, number, number]> = [
    ['N', 120, 22],
    ['E', 222, 122],
    ['S', 120, 226],
    ['W', 18, 122],
  ];
  return (
    <div className="space-y-2" data-testid="room-plan">
      <svg viewBox="0 0 240 240" role="img" aria-label={label} className="w-full max-w-[280px] text-ink">
        <title>{label}</title>
        {compass.map(([wall, x, y]) => (
          <text key={wall} x={x} y={y} fontSize={9} textAnchor="middle" fill="currentColor" opacity={0.7}>
            {t(PLAN_WALL_KEY[wall])}
          </text>
        ))}
        {page.walls.map((wall) => (
          <WallDrawing key={wall.wallId} wall={wall.wallId} objects={wall.objects} language={language} />
        ))}
      </svg>
      <p className="text-ink-muted">{t('rc4_room_plan_legend')}</p>
      {page.unplaced.length > 0 && (
        <div data-testid="room-plan-unplaced">
          <p className="font-bold text-ink">{t('rc4_room_unplaced_title')}</p>
          <ul className="list-disc pl-4 text-ink-muted">
            {page.unplaced.map((object) => (
              <li key={object.objectId}>{objectName(object, language)}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
