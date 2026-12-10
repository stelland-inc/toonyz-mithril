"use client";

import { useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";

import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type {
  RoomPack,
  RoomPackKind,
  RoomPackOpening,
  RoomPackPlacement,
  RoomPackSetEntry,
  RoomPackStaging,
  RoomRecordSummary,
} from "@/lib/rc4/roomRecords";
import { boxAt, bounds, centreOf, compass, footprint, renumberedWalls, round, sizeOf, walls, type Pt } from "./planGeometry";
import { roomTitle } from "./roomWords";

/**
 * World builder (section 3): the room's metric plan, drawn from its place pack and edited on it. North is up; positions
 * are metres from the layout's corner. You move and turn furniture, drag the outline's corners (or add one on a wall),
 * draw a doorway on a wall and set its hinge, swing and destination, and place the Direction's story spots. Every save
 * is one entry written as your design; the room still needs your approval. Suggested entries are dashed, mounted
 * objects dotted, stale pictures amber.
 */

export type PlanSelection =
  | { kind: "objects"; id: string }
  | { kind: "openings"; id: string }
  | { kind: "zones"; id: string }
  | { kind: "views"; id: string }
  | { kind: "corner"; index: number };

type Mode = "select" | "outline" | "doorway" | "spot";

interface PlanEditorProps {
  pack: RoomPack;
  roomKey: string;
  names: Record<string, string>;
  records: RoomRecordSummary[];
  staging: RoomPackStaging | null;
  editable: boolean;
  selected: PlanSelection | null;
  onSelect: (selection: PlanSelection | null) => void;
  onSet: (kind: RoomPackKind, value: Record<string, unknown>, also?: RoomPackSetEntry[]) => void;
}

const strip = <T extends object>(entry: T): Omit<T, "origin" | "at"> => {
  const { origin: _o, at: _a, ...rest } = entry as T & { origin?: unknown; at?: unknown };
  return rest;
};

export function PlanEditor({ pack, roomKey, names, records, staging, editable, selected, onSelect, onSet }: PlanEditorProps) {
  const { t, language } = useLanguage();
  const svg = useRef<SVGSVGElement>(null);
  const [mode, setMode] = useState<Mode>("select");
  const [spotZone, setSpotZone] = useState("");
  const [drag, setDrag] = useState<{ what: "move" | "turn" | "corner" | "spot"; id: string; at: Pt } | null>(null);
  const [draft, setDraft] = useState<Record<string, { box?: number[]; rotation?: number; point?: number[] }>>({});
  const [cornerDraft, setCornerDraft] = useState<number[][] | null>(null);

  const polygon = cornerDraft ?? pack.room?.polygon ?? null;
  const designs = useMemo(() => Object.fromEntries((pack.designs ?? []).map((d) => [d.designId, d])), [pack.designs]);
  const stale = new Set(pack.staleViews ?? []);
  const all: Pt[] = [
    ...((polygon ?? []) as Pt[]),
    ...pack.views.map((v) => [v.pose.x, v.pose.y] as Pt),
    ...pack.objects.flatMap((o) => footprint(o.box, o.rotation)),
  ];
  const b = all.length ? bounds(all) : { minX: 0, minY: 0, maxX: 4, maxY: 4 };
  const pad = 0.8;
  const view = { x: b.minX - pad, y: -(b.maxY + pad), w: b.maxX - b.minX + 2 * pad, h: b.maxY - b.minY + 2 * pad };
  const P = (p: number[]) => `${p[0]},${-p[1]}`;
  const toMetres = (e: { clientX: number; clientY: number }): Pt => {
    const el = svg.current;
    const ctm = el && typeof el.getScreenCTM === "function" ? el.getScreenCTM() : null;
    if (!el || !ctm) return [0, 0];
    const pt = el.createSVGPoint();
    pt.x = e.clientX;
    pt.y = e.clientY;
    const local = pt.matrixTransform(ctm.inverse());
    return [round(local.x, 2), round(-local.y, 2)];
  };
  const placeName = (key: string) => {
    if (key === "outside") return t("rc4_pack_f_outside");
    const found = records.find((r) => r.roomKey === key);
    return found ? roomTitle(found, t, language) : t("rc4_pack_place_unknown");
  };

  const onPointerMove = (e: ReactPointerEvent<SVGSVGElement>) => {
    if (!drag) return;
    const at = toMetres(e);
    if (drag.what === "move") {
      const o = pack.objects.find((x) => x.objectId === drag.id);
      if (!o) return;
      const base = draft[drag.id]?.box ?? o.box;
      const { w, d } = sizeOf(base);
      const [cx, cy] = centreOf(o.box);
      setDraft({ ...draft, [drag.id]: { ...draft[drag.id], box: boxAt(cx + at[0] - drag.at[0], cy + at[1] - drag.at[1], w, d) } });
    } else if (drag.what === "turn") {
      const o = pack.objects.find((x) => x.objectId === drag.id);
      if (!o) return;
      const [cx, cy] = centreOf(draft[drag.id]?.box ?? o.box);
      const deg = (Math.atan2(at[0] - cx, at[1] - cy) * 180) / Math.PI;
      const snapped = ((Math.round(deg / 5) * 5) % 360 + 360) % 360;
      setDraft({ ...draft, [drag.id]: { ...draft[drag.id], rotation: snapped } });
    } else if (drag.what === "corner" && polygon) {
      const index = Number(drag.id);
      setCornerDraft(polygon.map((p, i) => (i === index ? [round(at[0], 2), round(at[1], 2)] : p)));
    } else if (drag.what === "spot") {
      setDraft({ ...draft, [`zone:${drag.id}`]: { point: [round(at[0], 2), round(at[1], 2)] } });
    }
  };
  const onPointerUp = () => {
    if (!drag) return;
    if (drag.what === "move" || drag.what === "turn") {
      const o = pack.objects.find((x) => x.objectId === drag.id);
      const change = draft[drag.id];
      if (o && change) onSet("objects", { ...strip(o), ...(change.box ? { box: change.box } : {}), ...(change.rotation !== undefined ? { rotation: change.rotation } : {}) });
    } else if (drag.what === "corner" && cornerDraft && pack.room) {
      onSet("room", { ...strip(pack.room), polygon: cornerDraft });
    } else if (drag.what === "spot") {
      const z = pack.zones.find((x) => x.zoneId === drag.id);
      const change = draft[`zone:${drag.id}`];
      if (z && change?.point) onSet("zones", { ...strip(z), point: change.point });
    }
    setDrag(null);
    setDraft({});
    setCornerDraft(null);
  };
  const onBackground = (e: ReactPointerEvent<SVGSVGElement>) => {
    if (!editable) return;
    if (mode === "spot" && spotZone) {
      // review M10: a spot's name is at most 80 characters (a long Direction description is cut), never its raw ID
      const words = staging?.zones.find((z) => z.zoneId === spotZone)?.label?.trim() || "";
      const chars = Array.from(words); // re-review N7: cut by characters, never inside one
      const label = !words || words === spotZone ? null : chars.length > 80 ? `${chars.slice(0, 79).join("")}…` : words;
      onSet("zones", { zoneId: spotZone, label, point: toMetres(e), lying: null, leadsTo: null });
      setMode("select");
    }
  };
  const addCorner = (index: number, at: Pt) => {
    if (!pack.room || !polygon) return;
    const next = [...polygon.slice(0, index + 1), [round(at[0], 2), round(at[1], 2)], ...polygon.slice(index + 1)];
    // review M5: the walls are numbered again, so each wall-mounted object keeps the wall it hangs on
    onSet("room", { ...strip(pack.room), polygon: next },
      renumberedWalls(pack.objects, next).map((o) => ({ kind: "objects" as const, value: { ...strip(o) } })));
  };
  const addDoorway = (index: number, at: Pt) => {
    if (!polygon) return;
    const w = walls(polygon)[index];
    const len = w.length || 1;
    const ux = (w.b[0] - w.a[0]) / len;
    const uy = (w.b[1] - w.a[1]) / len;
    // a 0.9 m opening centred where you clicked, on the wall; you set its real width, hinge and swing in the inspector
    const a: Pt = [round(at[0] - ux * 0.45, 2), round(at[1] - uy * 0.45, 2)];
    const c: Pt = [round(at[0] + ux * 0.45, 2), round(at[1] + uy * 0.45, 2)];
    const id = `door_${Date.now().toString(36)}`;
    onSet("openings", { openingId: id, objectId: null, kind: "door", label: t("rc4_wb_new_doorway"), span: [a, c],
      height: 2.0, hinge: a, swingInto: "here", leadsTo: "outside", stagingIds: [] });
    setMode("select");
    onSelect({ kind: "openings", id });
  };

  const leaf = (o: RoomPackOpening) => {
    if (o.kind !== "door" || !o.hinge || !polygon) return null;
    const hinge = o.hinge as Pt;
    const other = (Math.abs(o.span[0][0] - hinge[0]) < 1e-6 && Math.abs(o.span[0][1] - hinge[1]) < 1e-6 ? o.span[1] : o.span[0]) as Pt;
    const len = Math.hypot(other[0] - hinge[0], other[1] - hinge[1]);
    const nx = -(other[1] - hinge[1]) / (len || 1);
    const ny = (other[0] - hinge[0]) / (len || 1);
    const mid: Pt = [(hinge[0] + other[0]) / 2 + nx * 0.05, (hinge[1] + other[1]) / 2 + ny * 0.05];
    const insideIsPlus = pointInPolygon(mid, polygon);
    const intoHere = o.swingInto === "here";
    const sign = intoHere === insideIsPlus ? 1 : -1;
    const open: Pt = [hinge[0] + nx * len * sign, hinge[1] + ny * len * sign];
    return { hinge, other, open, len };
  };

  return (
    <div className="space-y-2" data-testid="plan-editor">
      {editable && (
        <div className="flex flex-wrap items-center gap-2 text-xs" role="toolbar" aria-label={t("rc4_wb_plan_tools")}>
          {(["select", "outline", "doorway", "spot"] as Mode[]).map((m) => (
            <Button key={m} size="sm" variant={mode === m ? "default" : "outline"} onClick={() => setMode(m)} data-testid={`plan-mode-${m}`}>
              {t(`rc4_wb_mode_${m}` as const)}
            </Button>
          ))}
          {mode === "spot" && (
            <select className="rounded border border-line bg-transparent p-1 text-ink" value={spotZone} onChange={(e) => setSpotZone(e.target.value)} data-testid="plan-spot-zone">
              <option value="">{staging?.direction ? t("rc4_wb_pick_spot") : t("rc4_wb_no_direction")}</option>
              {(staging?.zones ?? []).map((z) => (
                <option key={z.zoneId} value={z.zoneId}>{z.label}</option>
              ))}
            </select>
          )}
          <span className="text-ink-muted">{t(`rc4_wb_mode_hint_${mode}` as const)}</span>
        </div>
      )}
      {!polygon ? (
        <p className="text-sm text-ink-muted">{t("rc4_pack_no_layout")}</p>
      ) : (
        <svg
          ref={svg}
          viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`}
          className="w-full max-h-[520px] rounded-md border border-line bg-black/20 touch-none select-none"
          role="img"
          aria-label={t("rc4_wb_plan_label")}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerLeave={onPointerUp}
          onPointerDown={onBackground}
          data-testid="plan-svg"
        >
          <polygon points={polygon.map(P).join(" ")} fill="rgba(180,160,120,0.12)" stroke="currentColor" strokeWidth={0.03}
            strokeDasharray={pack.room?.origin === "suggested" ? "0.12 0.08" : undefined} className="text-ink" />
          {walls(polygon).map((w) => {
            // the label sits just outside its wall, so it never covers what stands inside
            const mid: Pt = [(w.a[0] + w.b[0]) / 2 + w.normal[0] * 0.28, (w.a[1] + w.b[1]) / 2 + w.normal[1] * 0.28];
            return (
              <g key={`wall-${w.index}`}>
                <line x1={w.a[0]} y1={-w.a[1]} x2={w.b[0]} y2={-w.b[1]} stroke="transparent" strokeWidth={0.3}
                  className={editable && (mode === "doorway" || mode === "outline") ? "cursor-crosshair" : undefined}
                  onPointerDown={(e) => {
                    if (!editable) return;
                    e.stopPropagation();
                    if (mode === "doorway") addDoorway(w.index, toMetres(e));
                    else if (mode === "outline") addCorner(w.index, toMetres(e));
                  }}
                  data-testid={`plan-wall-${w.index}`} />
                <text x={mid[0]} y={-mid[1]} fontSize={0.14} className="fill-ink-muted" textAnchor="middle" dominantBaseline="middle"
                  transform={w.facing === 'E' || w.facing === 'W' ? `rotate(-90 ${mid[0]} ${-mid[1]})` : undefined}>
                  {interpolate(t("rc4_wb_wall_label"), { n: String(w.index + 1), m: w.length.toFixed(2), side: w.facing })}
                </text>
              </g>
            );
          })}
          {pack.openings.map((o) => {
            const l = leaf(o);
            const isSel = selected?.kind === "openings" && selected.id === o.openingId;
            return (
              <g key={o.openingId} onPointerDown={(e) => { e.stopPropagation(); onSelect({ kind: "openings", id: o.openingId }); }}
                className="cursor-pointer" data-testid={`plan-opening-${o.openingId}`}>
                <line x1={o.span[0][0]} y1={-o.span[0][1]} x2={o.span[1][0]} y2={-o.span[1][1]} strokeWidth={isSel ? 0.12 : 0.09}
                  stroke={o.kind === "arch" ? "#7dd3fc" : "#f59e0b"} strokeDasharray={o.origin === "suggested" ? "0.1 0.06" : undefined} />
                {l && (
                  <>
                    <line x1={l.hinge[0]} y1={-l.hinge[1]} x2={l.open[0]} y2={-l.open[1]} stroke="#f59e0b" strokeWidth={0.03} />
                    <path d={`M ${P(l.other)} A ${l.len} ${l.len} 0 0 ${arcSweep(l.hinge, l.other, l.open)} ${P(l.open)}`}
                      fill="none" stroke="#f59e0b" strokeWidth={0.015} strokeDasharray="0.05 0.04" />
                    <circle cx={l.hinge[0]} cy={-l.hinge[1]} r={0.06} fill="#f59e0b" />
                  </>
                )}
                <text x={(o.span[0][0] + o.span[1][0]) / 2} y={-(o.span[0][1] + o.span[1][1]) / 2 - 0.18} fontSize={0.15} textAnchor="middle" className="fill-ink">
                  {o.label} → {placeName(o.leadsTo)}
                </text>
              </g>
            );
          })}
          {pack.objects.map((o) => {
            const box = draft[o.objectId]?.box ?? o.box;
            const rotation = draft[o.objectId]?.rotation ?? o.rotation ?? 0;
            const corners = footprint(box, rotation);
            const front: Pt = [(corners[2][0] + corners[3][0]) / 2, (corners[2][1] + corners[3][1]) / 2];
            const [cx, cy] = centreOf(box);
            const dirX = front[0] - cx;
            const dirY = front[1] - cy;
            const dl = Math.hypot(dirX, dirY) || 1;
            const handle: Pt = [front[0] + (dirX / dl) * 0.3, front[1] + (dirY / dl) * 0.3];
            const isSel = selected?.kind === "objects" && selected.id === o.objectId;
            const mounted = o.anchor === "wall" || o.anchor === "ceiling" || (o.z?.[0] ?? 0) > 0.05;
            const design = o.designId ? designs[o.designId] : undefined;
            return (
              <g key={o.objectId} data-testid={`plan-object-${o.objectId}`}>
                <polygon points={corners.map(P).join(" ")} className={isSel ? "fill-brand/40" : "fill-white/10"}
                  stroke={isSel ? "#a78bfa" : "currentColor"} strokeWidth={0.025}
                  strokeDasharray={o.origin === "suggested" ? "0.1 0.06" : mounted ? "0.03 0.04" : undefined}
                  onPointerDown={(e) => {
                    e.stopPropagation();
                    onSelect({ kind: "objects", id: o.objectId });
                    if (editable && mode === "select") setDrag({ what: "move", id: o.objectId, at: toMetres(e) });
                  }} />
                {o.rotation !== null && o.rotation !== undefined && (
                  // the front: a small arrow on the front edge, pointing the way the object faces
                  <polygon points={[
                    [front[0] + (dirY / dl) * 0.08, front[1] - (dirX / dl) * 0.08],
                    [front[0] - (dirY / dl) * 0.08, front[1] + (dirX / dl) * 0.08],
                    [front[0] + (dirX / dl) * 0.12, front[1] + (dirY / dl) * 0.12],
                  ].map(P).join(" ")} fill="#a78bfa" data-testid={`plan-front-${o.objectId}`} />
                )}
                <text x={cx} y={-cy} fontSize={0.15} textAnchor="middle" className="fill-ink pointer-events-none">
                  {names[o.objectId] ?? design?.name ?? t("rc4_room_not_stated")}
                </text>
                {isSel && editable && mode === "select" && (
                  <circle cx={handle[0]} cy={-handle[1]} r={0.09} fill="#a78bfa" className="cursor-grab"
                    onPointerDown={(e) => { e.stopPropagation(); setDrag({ what: "turn", id: o.objectId, at: toMetres(e) }); }}
                    data-testid={`plan-turn-${o.objectId}`} />
                )}
              </g>
            );
          })}
          {pack.zones.filter((z) => z.point).map((z) => {
            const point = draft[`zone:${z.zoneId}`]?.point ?? (z.point as number[]);
            const isSel = selected?.kind === "zones" && selected.id === z.zoneId;
            return (
              <g key={z.zoneId} data-testid={`plan-zone-${z.zoneId}`}
                onPointerDown={(e) => {
                  e.stopPropagation();
                  onSelect({ kind: "zones", id: z.zoneId });
                  if (editable && mode === "select") setDrag({ what: "spot", id: z.zoneId, at: toMetres(e) });
                }}>
                <circle cx={point[0]} cy={-point[1]} r={isSel ? 0.16 : 0.12} fill="#34d399" fillOpacity={0.6}
                  strokeDasharray={z.origin === "suggested" ? "0.05 0.04" : undefined} stroke="#34d399" strokeWidth={0.02} />
                <text x={point[0]} y={-point[1] + 0.32} fontSize={0.14} textAnchor="middle" className="fill-ink">{z.label ?? t("rc4_pack_spot_unnamed")}</text>
              </g>
            );
          })}
          {pack.views.map((v) => {
            const a = (v.pose.yaw * Math.PI) / 180;
            const half = ((v.pose.hfov / 2) * Math.PI) / 180;
            const r = 0.9;
            const left: Pt = [v.pose.x + Math.sin(a - half) * r, v.pose.y + Math.cos(a - half) * r];
            const right: Pt = [v.pose.x + Math.sin(a + half) * r, v.pose.y + Math.cos(a + half) * r];
            const colour = stale.has(v.viewId) ? "#f59e0b" : v.origin === "suggested" ? "#94a3b8" : "#60a5fa";
            const isSel = selected?.kind === "views" && selected.id === v.viewId;
            return (
              <g key={v.viewId} className="cursor-pointer" data-testid={`plan-view-${v.viewId}`}
                onPointerDown={(e) => { e.stopPropagation(); onSelect({ kind: "views", id: v.viewId }); }}>
                <polygon points={[[v.pose.x, v.pose.y], left, right].map(P).join(" ")} fill={colour} fillOpacity={isSel ? 0.35 : 0.15} stroke={colour} strokeWidth={0.015} />
                <circle cx={v.pose.x} cy={-v.pose.y} r={0.07} fill={colour} />
              </g>
            );
          })}
          {mode === "outline" && editable && polygon.map((p, i) => (
            <circle key={`corner-${i}`} cx={p[0]} cy={-p[1]} r={0.1} fill={selected?.kind === "corner" && selected.index === i ? "#a78bfa" : "#e2e8f0"}
              className="cursor-move" data-testid={`plan-corner-${i}`}
              onPointerDown={(e) => { e.stopPropagation(); onSelect({ kind: "corner", index: i }); setDrag({ what: "corner", id: String(i), at: toMetres(e) }); }} />
          ))}
          <text x={view.x + 0.15} y={view.y + 0.3} fontSize={0.2} className="fill-ink-muted">↑ N</text>
        </svg>
      )}
      <p className="text-xs text-ink-muted">{t("rc4_wb_plan_legend")}</p>
    </div>
  );
}

/** The arc's sweep flag from the closed leaf (other end) to the open leaf, turning about the hinge the short way. */
function arcSweep(hinge: Pt, from: Pt, to: Pt): 0 | 1 {
  const cross = (from[0] - hinge[0]) * (to[1] - hinge[1]) - (from[1] - hinge[1]) * (to[0] - hinge[0]);
  // the SVG y axis is flipped (north up), so a counter-clockwise turn in metres is clockwise on screen
  return cross > 0 ? 0 : 1;
}

export function pointInPolygon(p: Pt, poly: number[][]): boolean {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i, i += 1) {
    const [xi, yi] = poly[i];
    const [xj, yj] = poly[j];
    if ((yi > p[1]) !== (yj > p[1]) && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

export { compass, strip };
