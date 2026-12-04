"use client";

import { useEffect, useId, useRef, useState } from "react";
import { cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { StageScene, StagedShot, StageShot, StageState } from "../utils/stagePlan";
import { shotPaths } from "../utils/stageRooms";
import { TOKEN_RADIUS, drawPath, facingPoint, mapTokens, pointOf, type MapDoor, type StageMapModel } from "../utils/stageMap";
import { depthWord, doorWord, screenWord, thingsText, type StageName } from "../utils/stageWords";

/** One colour per person, in cast order; a token also carries a letter, so colour is never the only sign. */
const COLOURS = ["#7DD3FC", "#FDA4AF", "#86EFAC", "#FCD34D", "#C4B5FD", "#F0ABFC", "#5EEAD4", "#FDBA74"];

export function castColour(cast: string[], id: string): string {
  return COLOURS[Math.max(0, cast.indexOf(id)) % COLOURS.length];
}

/**
 * The letter on a token: the first of the name, or of its last word when two names start alike ("어린 나린" and
 * "어린 백은호"), or the person's number in the cast when those match too.
 */
export function castMark(cast: string[], id: string, name: StageName): string {
  const first = (who: string) => [...name(who).trim()][0] ?? "?";
  const last = (who: string) => [...(name(who).replace(/\(.*?\)/g, "").trim().split(/\s+/).pop() ?? "")][0] ?? "?";
  const alone = (pick: (who: string) => string) => cast.every((other) => other === id || pick(other) !== pick(id));
  const mark = alone(first) ? first(id) : alone(last) ? last(id) : String(cast.indexOf(id) + 1);
  return mark.toUpperCase();
}

interface StageMapProps {
  scene: StageScene;
  model: StageMapModel;
  /** The moment drawn. */
  state: StageState;
  /** With it, the moves people make in this shot are drawn from where they started: accepted ones only. */
  shot?: StageShot;
  /** `start`: the first frame, with the moves to come. `end`: after the shot. */
  moment?: "start" | "end";
  name: StageName;
  zoneName: StageName;
  /** People to ring, e.g. the ones who changed since the previous shot. */
  highlight?: string[];
  /** A smaller drawing: no furniture names, larger marks. */
  compact?: boolean;
  label: string;
  testId?: string;
}

function doorLine(door: MapDoor): { x1: number; y1: number; x2: number; y2: number } {
  const half = 44;
  return door.wall === "W" || door.wall === "E"
    ? { x1: door.x, y1: door.y - half, x2: door.x, y2: door.y + half }
    : { x1: door.x - half, y1: door.y, x2: door.x + half, y2: door.y };
}

/** Where a door's state is written: beside it, in the strip along its wall. */
function doorText(door: MapDoor, size: number, upright: boolean): { x: number; y: number; textAnchor: "start" | "middle" | "end" } {
  if (door.wall === "N") return { x: door.x + 54, y: door.y + size + 8, textAnchor: "start" };
  if (door.wall === "S") return { x: door.x + 54, y: door.y - 12, textAnchor: "start" };
  if (door.wall === "W") return { x: door.x + 8, y: door.y - 54, textAnchor: "start" };
  if (door.wall === "E") return { x: door.x - 8, y: door.y - 54, textAnchor: "end" };
  return upright ? { x: door.x, y: door.y + 38 + size, textAnchor: "middle" } : { x: door.x + 44, y: door.y + size * 0.36, textAnchor: "start" };
}

/** The room an edge door's words have: to the next door on that edge, or a little past the area. */
function edgeRoom(model: StageMapModel, door: MapDoor): number {
  const zone = model.zones.find((z) => z.id === door.edgeOf);
  const next = model.doors.filter((d) => d.edgeOf === door.edgeOf && d.x > door.x).map((d) => d.x - 34);
  return Math.max(40, Math.min(...next, (zone?.x ?? 0) + (zone?.w ?? 0) + 20) - door.x - 48);
}

/** The leaf of a door that is open or ajar, swung into the room. */
function doorLeaf(door: MapDoor, state: string): { x1: number; y1: number; x2: number; y2: number } {
  const angle = state === "open" ? Math.PI / 2.6 : Math.PI / 6;
  const base = { N: 0, S: Math.PI, E: Math.PI / 2, W: -Math.PI / 2 }[door.wall ?? "N"];
  const hinge = doorLine(door);
  const length = 58;
  const a = base + angle;
  const from = door.wall === "S" ? { x: hinge.x2, y: hinge.y2 } : door.wall === "W" ? { x: hinge.x2, y: hinge.y2 } : { x: hinge.x1, y: hinge.y1 };
  return { x1: from.x, y1: from.y, x2: from.x + Math.cos(a) * length, y2: from.y + Math.sin(a) * length };
}

const textWidth = (text: string, size: number) => [...text].reduce((sum, ch) => sum + (ch.charCodeAt(0) >= 0x1100 ? size * 0.98 : size * 0.56), 0);

/** A label in at most `lines` lines of the width it has (Korean letters are about as wide as tall); the last is cut short. */
function fit(text: string, width: number, size: number, lines = 1): string[] {
  const out: string[] = [];
  let line = "";
  for (const word of text.split(/\s+/)) {
    const next = line ? `${line} ${word}` : word;
    if (textWidth(next, size) <= width || !line) line = next;
    else {
      out.push(line);
      line = word;
    }
  }
  out.push(line);
  const kept = out.slice(0, lines);
  if (out.length > lines) kept[lines - 1] = out.slice(lines - 1).join(" ");
  return kept.map((value) => {
    if (textWidth(value, size) <= width) return value;
    let cut = "";
    for (const ch of value) {
      if (textWidth(`${cut}${ch}…`, size) > width) break;
      cut += ch;
    }
    return `${cut.trimEnd()}…`;
  });
}

/** How wide the drawing is on screen, so its marks and words stay readable on a phone. */
function useDrawnWidth() {
  const ref = useRef<SVGSVGElement>(null);
  const [width, setWidth] = useState(680);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const now = el.getBoundingClientRect().width;
    if (now > 0) setWidth(now);
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width > 0) setWidth(entry.contentRect.width);
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
}

/**
 * A scene from above, as a schematic. The walls, the areas, the doors and where people are come from the verified plan;
 * inside an area nobody has an exact spot, and a camera has no position at all: only what it faces is marked. A line of
 * movement is drawn only for an accepted move between areas the plan connects. Read only.
 */
export function StageMap({ scene, model: wide, state, shot, moment = "start", name, zoneName, highlight = [], compact = false, label, testId }: StageMapProps) {
  const { t } = useLanguage();
  const id = useId().replace(/:/g, "");
  const { ref, width } = useDrawnWidth();
  // Areas side by side become one column where the drawing is narrow.
  const model = wide.narrow && width < (compact ? 330 : 520) ? wide.narrow : wide;
  const { height, width: viewWidth } = model;
  // Sizes are in drawing units: smaller on screen means larger in the drawing.
  const scale = width / viewWidth;
  const radius = Math.round(Math.min(46, Math.max(TOKEN_RADIUS, 15 / scale)));
  const words = (px: number, most: number) => Math.round(Math.min(most, Math.max(px / scale, 18)));
  const tokens = mapTokens(model, state, scene.cast, radius, shot && (moment === "start" ? shot.end : shot.start));
  const byId = new Map(tokens.map((token) => [token.id, token]));
  const target = shot ? pointOf(model, tokens, shot.camera.toward) : null;
  const zoneSize = words(13, 38);
  const zoneLines = model.kind === "room" ? 2 : 1;
  const objectSize = words(11.5, 30);
  const noteSize = words(11.5, 32);
  const walls = model.kind === "room";
  const before = Boolean(shot && moment === "start");
  const ends = shot && before ? mapTokens(model, shot.end, scene.cast, radius, state) : [];
  const moves = shot && before ? shotPaths(scene, shot) : [];
  const paths = moves.map((path) => drawPath(model, path, tokens, ends));
  // Notes at the foot of an area: someone leaves or comes in, or changes place with no way the plan shows.
  const notes = new Map<string, Array<{ who: string; text: string; kind: "depart" | "arrive" | "leave" | "enter" }>>();
  const note = (zone: string | null, who: string, text: string, kind: "depart" | "arrive" | "leave" | "enter") => {
    if (zone) notes.set(zone, [...(notes.get(zone) ?? []), { who, text: `${castMark(scene.cast, who, name)} ${text}`, kind }]);
  };
  for (const path of moves) {
    for (const jump of path.unknown) {
      note(jump.from, path.actor, `→ ${zoneName(jump.to)}`, "depart");
      note(jump.to, path.actor, `← ${zoneName(jump.from)}`, "arrive");
    }
    for (const zone of path.leaves) note(zone, path.actor, `→ ${t("rc3_stage_leaves")}`, "leave");
    for (const zone of path.enters) note(zone, path.actor, `← ${t("rc3_stage_enters")}`, "enter");
  }

  return (
    <svg
      ref={ref}
      viewBox={`0 0 ${viewWidth} ${height}`}
      role="img"
      aria-label={label}
      className="block h-auto w-full select-none"
      data-testid={testId}
      data-plan={model.kind}
    >
      <defs>
        <marker id={`${id}-arrow`} viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0 0L10 5L0 10z" fill="rgb(var(--m-ink))" />
        </marker>
        <pattern id={`${id}-grid`} width="40" height="40" patternUnits="userSpaceOnUse">
          <path d="M40 0H0V40" fill="none" stroke="rgb(255 255 255 / 0.035)" strokeWidth="1" />
        </pattern>
      </defs>
      <rect width={viewWidth} height={height} rx="18" fill="rgb(var(--m-canvas) / 0.55)" />
      {model.room && (
        <>
          <rect x={model.room.x} y={model.room.y} width={model.room.w} height={model.room.h} rx="6" fill={`url(#${id}-grid)`} />
          <rect x={model.room.x} y={model.room.y} width={model.room.w} height={model.room.h} rx="6" fill="rgb(255 255 255 / 0.025)" stroke="rgb(var(--m-ink-muted))" strokeWidth="5" />
        </>
      )}

      {model.links.map((link) => (
        <line
          key={`link-${link.door}`}
          data-link={link.door}
          x1={link.x1}
          y1={link.y1}
          x2={link.x2}
          y2={link.y2}
          stroke="rgb(var(--m-ink-muted) / 0.55)"
          strokeWidth="6"
          strokeLinecap="round"
        />
      ))}

      {model.zones.map((zone) => (
        <g key={zone.id} data-zone={zone.id}>
          {/* A line between two areas runs between their edges, not across them. */}
          {!walls && <rect x={zone.x} y={zone.y} width={zone.w} height={zone.h} rx="20" fill="rgb(var(--m-canvas))" />}
          <rect
            x={zone.x}
            y={zone.y}
            width={zone.w}
            height={zone.h}
            rx={walls ? 16 : 20}
            fill={zone.outside ? "rgb(255 255 255 / 0.02)" : "rgb(var(--m-brand) / 0.07)"}
            stroke={zone.outside ? "rgb(255 255 255 / 0.22)" : "rgb(var(--m-brand-strong) / 0.28)"}
            strokeWidth="1.5"
            strokeDasharray={zone.outside || !walls || zone.wallUnknown ? "6 6" : undefined}
          />
        </g>
      ))}

      {model.objects.map((object) => (
        <g key={object.id} data-object={object.id}>
          <rect x={object.x} y={object.y} width={object.w} height={object.h} rx="6" fill="rgb(var(--m-surface-overlay))" stroke="rgb(255 255 255 / 0.16)" />
          {!compact && scale > 0.42 && (
            <text
              x={object.x + object.w / 2}
              y={object.y + object.h / 2}
              dy="0.35em"
              textAnchor="middle"
              fontSize={objectSize}
              fill="rgb(var(--m-ink-muted))"
              transform={object.wall === "W" || object.wall === "E" ? `rotate(${object.wall === "W" ? -90 : 90} ${object.x + object.w / 2} ${object.y + object.h / 2})` : undefined}
            >
              {fit(object.label, (object.wall === "N" || object.wall === "S" ? object.w : object.h) - 8, objectSize)[0]}
              <title>{object.label}</title>
            </text>
          )}
        </g>
      ))}

      {model.doors.map((door) => {
        const status = state.doors[door.id] ?? null;
        const colour = status === "open" ? "rgb(var(--m-status-completed))" : status === "ajar" ? "rgb(var(--m-status-draft))" : "rgb(var(--m-ink))";
        const line = doorLine(door);
        const upright = !door.flat;
        return (
          <g key={`${door.id}-${door.edgeOf ?? ""}`} data-door={door.id} data-state={status ?? "unknown"} data-edge={door.edgeOf}>
            <title>{`${name(door.id)}: ${doorWord(t, status)}`}</title>
            {door.wall ? (
              <>
                <line {...line} stroke="rgb(var(--m-canvas))" strokeWidth="9" />
                {status === "closed" && <line {...line} stroke={colour} strokeWidth="6" />}
                {status === null && <line {...line} stroke={colour} strokeWidth="4" strokeDasharray="4 5" />}
                {(status === "open" || status === "ajar") && <line {...doorLeaf(door, status)} stroke={colour} strokeWidth="5" strokeLinecap="round" />}
              </>
            ) : (
              <rect x={door.x - (upright ? 14 : 34)} y={door.y - (upright ? 34 : 14)} width={upright ? 28 : 68} height={upright ? 68 : 28} rx="5" fill="rgb(var(--m-surface-overlay))" stroke={colour} strokeWidth="3" strokeDasharray={status === null ? "4 4" : undefined} />
            )}
            <text
              {...doorText(door, words(12, 34), upright)}
              fontSize={words(12, 34)}
              fill={colour}
              fontWeight="600"
              stroke="rgb(var(--m-canvas))"
              strokeWidth="5"
              strokeLinejoin="round"
              paintOrder="stroke"
            >
              {/* Drawn twice, a door says which one it is. */}
              {door.edgeOf ? fit(`${name(door.id)}: ${doorWord(t, status)}`, edgeRoom(model, door), words(12, 34))[0] : doorWord(t, status)}
            </text>
          </g>
        );
      })}

      {target && shot && (
        <g data-testid={testId ? `${testId}-camera-target` : undefined} pointerEvents="none">
          <circle cx={target.x} cy={target.y} r={radius + 10} fill="none" stroke="rgb(var(--m-brand-strong))" strokeWidth="2.5" strokeDasharray="10 7" />
          {[0, 90, 180, 270].map((turn) => (
            <line
              key={turn}
              x1={target.x}
              y1={target.y - radius - 4}
              x2={target.x}
              y2={target.y - radius - 17}
              stroke="rgb(var(--m-brand-strong))"
              strokeWidth="3"
              transform={`rotate(${turn} ${target.x} ${target.y})`}
            />
          ))}
        </g>
      )}

      {paths.map((path) => (
        <g key={`path-${path.actor}`} data-move={path.actor}>
          {path.lines.map((line, index) => {
            const toward = (from: { x: number; y: number }, to: { x: number; y: number }, by: number) => {
              const length = Math.hypot(to.x - from.x, to.y - from.y) || 1;
              const move = Math.min(by, length / 2 - 1);
              return { x: from.x + ((to.x - from.x) / length) * move, y: from.y + ((to.y - from.y) / length) * move };
            };
            const { points } = line;
            const last = points.length - 1;
            const onDoor = (p: { x: number; y: number }) => model.doors.some((d) => d.x === p.x && d.y === p.y);
            const start = onDoor(points[0]) ? points[0] : toward(points[0], points[1], radius + 4);
            const end = onDoor(points[last]) ? points[last] : toward(points[last], points[last - 1], radius + 8);
            const drawn = [start, ...points.slice(1, last), end];
            const middle = last === 1 ? { x: (start.x + end.x) / 2, y: (start.y + end.y) / 2 } : points[1];
            return (
              <g key={index} data-leg={line.step + 1} data-through={line.door ?? undefined}>
                <polyline
                  points={drawn.map((p) => `${p.x},${p.y}`).join(" ")}
                  fill="none"
                  stroke={castColour(scene.cast, path.actor)}
                  strokeWidth="4"
                  strokeDasharray="9 7"
                  strokeLinejoin="round"
                  markerEnd={`url(#${id}-arrow)`}
                />
                {path.lines.some((other) => other.step !== line.step) && (
                  <text x={middle.x} y={middle.y - 10} textAnchor="middle" fontSize={noteSize} fontWeight="700" fill={castColour(scene.cast, path.actor)} stroke="rgb(var(--m-canvas))" strokeWidth="5" paintOrder="stroke">
                    {line.step + 1}
                  </text>
                )}
              </g>
            );
          })}
        </g>
      ))}
      {paths.map(
        ({ actor, landing }) =>
          landing && (
            <g key={`landing-${actor}`} data-landing={actor} data-in={landing.in || undefined}>
              <circle cx={landing.x} cy={landing.y} r={radius - 3} fill="rgb(var(--m-canvas) / 0.7)" stroke={castColour(scene.cast, actor)} strokeWidth="2.5" strokeDasharray="5 5" />
              {landing.in && (
                <text x={landing.x} y={landing.y} dy="0.36em" textAnchor="middle" fontSize={radius * 0.84} fill={castColour(scene.cast, actor)} fontWeight="700">
                  +
                </text>
              )}
            </g>
          )
      )}

      {tokens.map((token) => {
        const actor = state.actors[token.id];
        const facing = facingPoint(model, scene.openings, tokens, token, actor.facing);
        const colour = castColour(scene.cast, token.id);
        const angle = facing && (facing.x !== token.x || facing.y !== token.y) ? Math.atan2(facing.y - token.y, facing.x - token.x) : null;
        const low = actor.posture === "lying" || actor.posture === "fallen";
        return (
          <g key={token.id} data-actor={token.id}>
            <title>
              {[name(token.id), actor.facing ? interpolate(t("rc3_stage_facing_short"), { target: name(actor.facing) }) : t("rc3_stage_facing_unspecified"), ...thingsText(t, actor, name)].join(" · ")}
            </title>
            {highlight.includes(token.id) && <circle cx={token.x} cy={token.y} r={radius + 7} fill="none" stroke="rgb(var(--m-status-draft))" strokeWidth="3" />}
            {angle !== null && (
              <path
                d="M0 -13L21 0L0 13z"
                fill={colour}
                transform={`translate(${token.x + Math.cos(angle) * (radius - 2)} ${token.y + Math.sin(angle) * (radius - 2)}) rotate(${(angle * 180) / Math.PI})`}
                data-facing={token.id}
              />
            )}
            <circle cx={token.x} cy={token.y} r={radius} fill={colour} stroke="rgb(var(--m-canvas))" strokeWidth="3" opacity={low ? 0.82 : 1} />
            <text x={token.x} y={token.y} dy="0.36em" textAnchor="middle" fontSize={radius * 0.84} fontWeight="700" fill="#14101f">
              {castMark(scene.cast, token.id, name)}
            </text>
            {actor.holding.length > 0 && (
              <rect
                data-holding={token.id}
                x={-radius * 0.26}
                y={-radius * 0.26}
                width={radius * 0.52}
                height={radius * 0.52}
                rx="2"
                fill="rgb(var(--m-ink))"
                stroke="rgb(var(--m-canvas))"
                strokeWidth="3"
                transform={`translate(${token.x + radius * 0.74} ${token.y + radius * 0.74}) rotate(45)`}
              />
            )}
          </g>
        );
      })}
      {model.zones.flatMap((zone) =>
        (notes.get(zone.id) ?? []).map((line, index, all) => (
          <text
            key={`note-${zone.id}-${index}`}
            data-note={line.kind}
            data-note-actor={line.who}
            x={zone.x + zone.w / 2}
            y={zone.y + zone.h - 10 - (all.length - 1 - index) * (noteSize + 4)}
            textAnchor="middle"
            fontSize={noteSize}
            fontWeight="600"
            fill={castColour(scene.cast, line.who)}
            stroke="rgb(var(--m-canvas))"
            strokeWidth="5"
            strokeLinejoin="round"
            paintOrder="stroke"
            pointerEvents="none"
          >
            <title>{line.text}</title>
            {fit(line.text, Math.max(zone.w - 8, 120), noteSize)[0]}
          </text>
        ))
      )}
      {/* Area names last, with an outline, so a person or a move never hides one. */}
      {model.zones.map((zone) => (
        <text
          key={`label-${zone.id}`}
          x={zone.x + zone.w / 2}
          y={zone.y + (walls ? zoneSize + 2 : zoneSize + 16)}
          textAnchor="middle"
          fontSize={zoneSize}
          fill="rgb(var(--m-ink))"
          fontWeight="500"
          stroke="rgb(var(--m-canvas))"
          strokeWidth="6"
          strokeLinejoin="round"
          paintOrder="stroke"
          pointerEvents="none"
        >
          <title>{zoneName(zone.id)}</title>
          {fit(zoneName(zone.id), zone.w - 8, zoneSize, zoneLines).map((line, i) => (
            <tspan key={i} x={zone.x + zone.w / 2} dy={i === 0 ? 0 : zoneSize * 1.02}>
              {line}
            </tspan>
          ))}
        </text>
      ))}
    </svg>
  );
}

/**
 * The picture, not the room: which side of the frame each person is on and how near the lens, as staging wrote it. Kept
 * apart from the map so left-on-screen is never read as left-in-the-room.
 */
export function StageFrame({ cast, shot, name, className, testId }: { cast: string[]; shot: StagedShot; name: StageName; className?: string; testId?: string }) {
  const { t } = useLanguage();
  const column: Record<string, number> = { left: 18, center: 50, right: 82 };
  const size: Record<string, number> = { fore: 34, mid: 25, back: 17 };
  const base: Record<string, number> = { fore: 64, mid: 52, back: 40 };
  const items = shot.frame.map((item) => ({ ...item, person: cast.includes(item.id) }));
  // People on the same side at the same depth are drawn next to each other.
  const seen = new Map<string, number>();
  return (
    <div
      role="img"
      aria-label={
        items.length === 0
          ? t("rc3_stage_frame_empty")
          : interpolate(t("rc3_stage_frame_label"), { people: items.map((i) => `${name(i.id)} (${screenWord(t, i.screen)}, ${depthWord(t, i.depth)})`).join("; ") })
      }
      className={cn("relative aspect-video w-full overflow-hidden rounded-xl border border-line-strong bg-black/50", className)}
      data-testid={testId}
    >
      <span aria-hidden className="absolute inset-y-0 left-1/3 w-px bg-white/[0.08]" />
      <span aria-hidden className="absolute inset-y-0 left-2/3 w-px bg-white/[0.08]" />
      {[...items]
        .sort((a, b) => (base[a.depth] ?? 60) - (base[b.depth] ?? 60))
        .map((item) => {
          const key = `${item.screen}|${item.depth}`;
          const nth = seen.get(key) ?? 0;
          seen.set(key, nth + 1);
          const colour = item.person ? castColour(cast, item.id) : "rgb(var(--m-ink-muted))";
          return (
            <span
              key={item.id}
              aria-hidden
              className="absolute flex -translate-x-1/2 -translate-y-1/2 flex-col items-center"
              style={{ left: `${(column[item.screen] ?? 50) + nth * 13}%`, top: `${base[item.depth] ?? 62}%` }}
              data-frame={item.id}
              data-screen={item.screen}
            >
              <span
                className="flex items-center justify-center rounded-full font-bold text-[#14101f]"
                style={{ width: `${(size[item.depth] ?? 24) * 1.5}px`, height: `${(size[item.depth] ?? 24) * 1.5}px`, background: colour, fontSize: `${Math.max(11, (size[item.depth] ?? 24) * 0.52)}px` }}
              >
                {item.person ? castMark(cast, item.id, name) : "·"}
              </span>
              <span className="mt-1 max-w-24 truncate whitespace-nowrap text-xs font-medium text-ink">{name(item.id)}</span>
            </span>
          );
        })}
      <span aria-hidden className="absolute inset-x-0 bottom-0 grid grid-cols-3 pb-1.5 text-center text-xs text-ink-muted">
        <span>{screenWord(t, "left")}</span>
        <span>{screenWord(t, "center")}</span>
        <span>{screenWord(t, "right")}</span>
      </span>
      {items.length === 0 && <span className="absolute inset-0 flex items-center justify-center px-4 text-center text-xs text-ink-muted">{t("rc3_stage_frame_empty")}</span>}
    </div>
  );
}
