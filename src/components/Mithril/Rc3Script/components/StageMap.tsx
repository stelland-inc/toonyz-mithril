"use client";

import { useEffect, useId, useRef, useState } from "react";
import { cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { StageScene, StageShot, StageState } from "../utils/stagePlan";
import { TOKEN_RADIUS, VIEW_WIDTH, mapTokens, pointOf, type MapDoor, type StageMapModel } from "../utils/stageMap";
import { depthWord, doorWord, screenWord, type StageName } from "../utils/stageWords";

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
  /** With it, the moves people make in this shot are drawn from where they started. */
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

/** The leaf of a door that is open or ajar, swung into the room. */
function doorLeaf(door: MapDoor, state: string): { x1: number; y1: number; x2: number; y2: number } {
  const angle = state === "open" ? Math.PI / 2 : Math.PI / 5;
  const base = { N: 0, S: Math.PI, E: Math.PI / 2, W: -Math.PI / 2 }[door.wall ?? "N"];
  const hinge = doorLine(door);
  const length = 76;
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
    if (!el || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width > 0) setWidth(entry.contentRect.width);
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
}

/**
 * A scene from above. The room's walls, the areas, the doors and where people stand are what the staging and the approved
 * room layout state; inside an area nobody has an exact spot, and a camera has no position at all: only what it faces is
 * marked. Read only.
 */
export function StageMap({ scene, model, state, shot, moment = "start", name, zoneName, highlight = [], compact = false, label, testId }: StageMapProps) {
  const { t } = useLanguage();
  const id = useId().replace(/:/g, "");
  const { ref, width } = useDrawnWidth();
  // Sizes are in drawing units: smaller on screen means larger in the drawing.
  const scale = width / VIEW_WIDTH;
  const radius = Math.round(Math.min(46, Math.max(TOKEN_RADIUS, 15 / scale)));
  const words = (px: number, most: number) => Math.round(Math.min(most, Math.max(px / scale, 18)));
  const tokens = mapTokens(model, state, scene.cast, radius);
  const byId = new Map(tokens.map((token) => [token.id, token]));
  const target = shot ? pointOf(model, tokens, shot.camera.toward) : null;
  const zoneSize = words(13, 38);
  const zoneLines = zoneSize > 30 && model.hasPlan ? 2 : 1;
  const objectSize = words(11.5, 30);
  const { height } = model;
  // A move is drawn only when it ends somewhere else than it began, from the shot's own events.
  const ends = shot && moment === "start" ? mapTokens(model, shot.end, scene.cast, radius) : [];
  const moves =
    shot && moment === "start"
      ? scene.cast.flatMap((who) => {
          const from = byId.get(who);
          const to = ends.find((token) => token.id === who);
          return from && to && from.zone !== to.zone ? [{ who, from, to }] : [];
        })
      : [];
  const arriving = shot && moment === "start" ? ends.filter((token) => !byId.has(token.id)) : [];

  return (
    <svg
      ref={ref}
      viewBox={`0 0 ${VIEW_WIDTH} ${height}`}
      role="img"
      aria-label={label}
      className="block h-auto w-full select-none"
      data-testid={testId}
      data-plan={model.hasPlan ? "room" : "areas"}
    >
      <defs>
        <marker id={`${id}-arrow`} viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0 0L10 5L0 10z" fill="rgb(var(--m-ink))" />
        </marker>
        <pattern id={`${id}-grid`} width="40" height="40" patternUnits="userSpaceOnUse">
          <path d="M40 0H0V40" fill="none" stroke="rgb(255 255 255 / 0.035)" strokeWidth="1" />
        </pattern>
      </defs>
      <rect width={VIEW_WIDTH} height={height} rx="18" fill="rgb(var(--m-canvas) / 0.55)" />
      {model.room && (
        <>
          <rect x={model.room.x} y={model.room.y} width={model.room.w} height={model.room.h} rx="6" fill={`url(#${id}-grid)`} />
          <rect x={model.room.x} y={model.room.y} width={model.room.w} height={model.room.h} rx="6" fill="rgb(255 255 255 / 0.025)" stroke="rgb(var(--m-ink-muted))" strokeWidth="5" />
        </>
      )}

      {model.zones.map((zone) => (
        <g key={zone.id} data-zone={zone.id}>
          <rect
            x={zone.x}
            y={zone.y}
            width={zone.w}
            height={zone.h}
            rx={model.hasPlan ? 16 : 20}
            fill={zone.outside ? "rgb(255 255 255 / 0.02)" : "rgb(var(--m-brand) / 0.07)"}
            stroke={zone.outside ? "rgb(255 255 255 / 0.22)" : "rgb(var(--m-brand-strong) / 0.28)"}
            strokeWidth="1.5"
            strokeDasharray={zone.outside || !model.hasPlan ? "6 6" : undefined}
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
        const status = state.doors[door.id]?.state ?? null;
        const colour = status === "open" ? "rgb(var(--m-status-completed))" : status === "ajar" ? "rgb(var(--m-status-draft))" : "rgb(var(--m-ink))";
        const line = doorLine(door);
        return (
          <g key={door.id} data-door={door.id} data-state={status ?? "unknown"}>
            <title>{`${name(door.id)}: ${doorWord(t, status)}`}</title>
            {door.wall ? (
              <>
                <line {...line} stroke="rgb(var(--m-canvas))" strokeWidth="9" />
                {status === "closed" && <line {...line} stroke={colour} strokeWidth="6" />}
                {status === null && <line {...line} stroke={colour} strokeWidth="4" strokeDasharray="4 5" />}
                {(status === "open" || status === "ajar") && <line {...doorLeaf(door, status)} stroke={colour} strokeWidth="5" strokeLinecap="round" />}
              </>
            ) : (
              <rect x={door.x - 14} y={door.y - 34} width="28" height="68" rx="5" fill="rgb(var(--m-surface-overlay))" stroke={colour} strokeWidth="3" strokeDasharray={status === null ? "4 4" : undefined} />
            )}
            <text
              x={door.x}
              y={door.wall === "N" ? door.y - 14 : door.wall ? door.y + 66 : door.y + 64}
              textAnchor="middle"
              fontSize={words(12, 36)}
              fill={colour}
              fontWeight="600"
              dx={door.wall === "N" ? 84 : 0}
            >
              {doorWord(t, status)}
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

      {moves.map(({ who, from, to }) => {
        const dx = to.x - from.x;
        const dy = to.y - from.y;
        const length = Math.hypot(dx, dy) || 1;
        const start = { x: from.x + (dx / length) * (radius + 4), y: from.y + (dy / length) * (radius + 4) };
        const end = { x: to.x - (dx / length) * (radius + 8), y: to.y - (dy / length) * (radius + 8) };
        return (
          <g key={`move-${who}`} data-move={who}>
            <line x1={start.x} y1={start.y} x2={end.x} y2={end.y} stroke={castColour(scene.cast, who)} strokeWidth="4" strokeDasharray="9 7" markerEnd={`url(#${id}-arrow)`} />
            <circle cx={to.x} cy={to.y} r={radius - 3} fill="rgb(var(--m-canvas) / 0.7)" stroke={castColour(scene.cast, who)} strokeWidth="2.5" strokeDasharray="5 5" />
          </g>
        );
      })}
      {arriving.map((token) => (
        <g key={`arrive-${token.id}`} data-arrive={token.id}>
          <circle cx={token.x} cy={token.y} r={radius - 3} fill="rgb(var(--m-canvas) / 0.7)" stroke={castColour(scene.cast, token.id)} strokeWidth="2.5" strokeDasharray="5 5" />
          <text x={token.x} y={token.y} dy="0.36em" textAnchor="middle" fontSize="26" fill={castColour(scene.cast, token.id)} fontWeight="700">
            +
          </text>
        </g>
      ))}

      {tokens.map((token) => {
        const actor = state.actors[token.id];
        const facing = pointOf(model, tokens, actor.facing);
        const colour = castColour(scene.cast, token.id);
        const angle = facing && (facing.x !== token.x || facing.y !== token.y) ? Math.atan2(facing.y - token.y, facing.x - token.x) : null;
        const low = actor.posture === "lying" || actor.posture === "fallen";
        return (
          <g key={token.id} data-actor={token.id}>
            <title>{name(token.id)}</title>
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
          </g>
        );
      })}
      {/* Area names last, with an outline, so a person or a move never hides one. */}
      {model.zones.map((zone) => (
        <text
          key={`label-${zone.id}`}
          x={zone.x + zone.w / 2}
          y={zone.y + (model.hasPlan ? zoneSize + (zoneLines > 1 ? -6 : 2) : zoneSize + 16)}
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
export function StageFrame({ scene, shot, name, className, testId }: { scene: StageScene; shot: StageShot; name: StageName; className?: string; testId?: string }) {
  const { t } = useLanguage();
  const column: Record<string, number> = { left: 18, center: 50, right: 82 };
  const size: Record<string, number> = { fore: 34, mid: 25, back: 17 };
  const base: Record<string, number> = { fore: 64, mid: 52, back: 40 };
  const items = shot.frame.map((item) => ({ ...item, person: scene.cast.includes(item.id) }));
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
          const colour = item.person ? castColour(scene.cast, item.id) : "rgb(var(--m-ink-muted))";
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
                {item.person ? castMark(scene.cast, item.id, name) : "·"}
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
