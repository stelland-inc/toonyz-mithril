"use client";

import { useEffect, useState } from "react";
import { ChevronRight, PencilLine, Star, TriangleAlert, Wand2 } from "lucide-react";
import { NativeSelect, cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { Rc3Direction, Rc3Shot } from "../../services/firestore/types";
import { isRc3ShotEdited } from "../utils/direction";
import { tensionPercent } from "../utils/directionReading";
import { sceneLabel, shotLabel, shotShortLabel } from "../utils/shotLabels";

export interface ShotGroup {
  sceneId: string;
  shots: Rc3Shot[];
}

/** The shots by scene, in shot order. */
export function shotGroups(shots: Rc3Shot[]): ShotGroup[] {
  const groups: ShotGroup[] = [];
  for (const shot of shots) {
    const last = groups[groups.length - 1];
    if (last && last.sceneId === shot.scene_id) last.shots.push(shot);
    else groups.push({ sceneId: shot.scene_id, shots: [shot] });
  }
  return groups;
}

interface ShotNavigatorProps {
  direction: Rc3Direction;
  activeShotId: string | null;
  onOpen: (shotId: string) => void;
  /** Shots with something to look at, and how much. */
  alerts: (shotId: string) => number;
  /** Shots the second pass changed. */
  touched: Set<string>;
}

/**
 * Scenes and their shots. From 1024 px a list beside the shot, pinned below the toolbar; on smaller screens a scene and a
 * shot picker in one row, so the shot itself starts near the top.
 */
export function ShotNavigator({ direction, activeShotId, onOpen, alerts, touched }: ShotNavigatorProps) {
  const { t } = useLanguage();
  const shots = direction.direction?.shots ?? [];
  const groups = shotGroups(shots);
  const keyBeats = new Set((direction.reading?.must_land ?? []).map((m) => m.beat_id));
  const tension = new Map((direction.reading?.scenes ?? []).map((s) => [s.scene_id, s.tension]));

  // One scene open at a time, the open shot's own unless the producer looks into another; the rest are one line each, so
  // the list is short enough to need no scroll of its own.
  const activeGroup = groups.findIndex((g) => g.shots.some((shot) => shot.shot_id === activeShotId));
  const [picked, setPicked] = useState<number | null>(null);
  useEffect(() => setPicked(null), [activeGroup]);
  const openGroup = picked ?? Math.max(0, activeGroup);

  return (
    <nav
      aria-label={t("rc3_direction_shots")}
      className="min-w-0 lg:rounded-2xl lg:border lg:border-line lg:bg-surface-raised/30 lg:p-2"
    >
      <div className="grid grid-cols-2 gap-2 lg:hidden">
        <NativeSelect
          size="sm"
          aria-label={t("rc3_direction_shot_scene")}
          value={groups.find((g) => g.shots.some((s) => s.shot_id === activeShotId))?.sceneId ?? ""}
          onChange={(event) => {
            const group = groups.find((g) => g.sceneId === event.target.value);
            if (group) onOpen(group.shots[0].shot_id);
          }}
        >
          {groups.map((group, i) => (
            <option key={`${group.sceneId}-${i}`} value={group.sceneId}>
              {sceneLabel(t, group.sceneId)}
            </option>
          ))}
        </NativeSelect>
        <NativeSelect size="sm" aria-label={t("rc3_direction_shots")} value={activeShotId ?? ""} onChange={(event) => onOpen(event.target.value)}>
          {shots.map((shot) => (
            <option key={shot.shot_id} value={shot.shot_id}>
              {shotLabel(t, shot.shot_id)}
            </option>
          ))}
        </NativeSelect>
      </div>

      <ol className="hidden space-y-1 lg:block">
        {groups.map((group, i) => {
          const value = tension.get(group.sceneId);
          const open = i === openGroup;
          const toLook = group.shots.filter((shot) => alerts(shot.shot_id) > 0).length;
          return (
            <li key={`${group.sceneId}-${i}`} data-testid={`nav-scene-${group.sceneId}`}>
              <h3 className="min-w-0">
                <button
                  type="button"
                  aria-expanded={open}
                  title={group.sceneId}
                  onClick={() => setPicked(open ? -1 : i)}
                  className="flex w-full items-center gap-2 rounded-xl px-2.5 py-2 text-left outline-none transition-colors hover:bg-white/[0.05] focus-visible:ring-2 focus-visible:ring-brand-strong/60"
                >
                  <ChevronRight aria-hidden className={cn("size-3.5 shrink-0 text-ink-subtle transition-transform duration-200", open && "rotate-90")} />
                  <span className={cn("min-w-0 flex-1 truncate text-[13px] font-semibold", i === activeGroup ? "text-ink" : "text-ink-muted")}>{sceneLabel(t, group.sceneId)}</span>
                  {toLook > 0 && !open && <TriangleAlert aria-hidden className="size-3.5 shrink-0 text-status-draft" />}
                  {value != null && open && (
                    <span className="h-1 w-9 shrink-0 overflow-hidden rounded-full bg-white/[0.1]" title={interpolate(t("rc3_reading_tension_one"), { value: String(value) })}>
                      <span className="block h-full rounded-full bg-brand-strong" style={{ width: `${tensionPercent(value)}%` }} />
                    </span>
                  )}
                  <span aria-hidden data-text={String(group.shots.length)} className="shrink-0 text-[11px] tabular-nums text-ink-subtle before:content-[attr(data-text)]" />
                </button>
              </h3>
              <ul className={cn("space-y-0.5 pb-2", !open && "hidden")}>
                {group.shots.map((shot) => {
                  const active = shot.shot_id === activeShotId;
                  const count = alerts(shot.shot_id);
                  const key = shot.primary_beat_ids.some((beat) => keyBeats.has(beat));
                  const edited = isRc3ShotEdited(direction, shot.shot_id);
                  return (
                    <li key={shot.shot_id}>
                      <button
                        type="button"
                        aria-pressed={active}
                        aria-label={shotLabel(t, shot.shot_id)}
                        title={shot.shot_id}
                        onClick={() => onOpen(shot.shot_id)}
                        className={cn(
                          "group flex w-full items-start gap-2.5 rounded-xl px-2.5 py-2 text-left outline-none transition-colors duration-150 focus-visible:ring-2 focus-visible:ring-brand-strong/60",
                          active ? "bg-brand/15 ring-1 ring-inset ring-brand-strong/40" : "hover:bg-white/[0.05]"
                        )}
                      >
                        {/* Drawn from attributes so each label stays a single text in the page. */}
                        <span
                          aria-hidden
                          data-text={shotShortLabel(shot.shot_id)}
                          className={cn("mt-px w-8 shrink-0 text-[13px] font-semibold tabular-nums before:content-[attr(data-text)]", active ? "text-brand-strong" : "text-ink-muted")}
                        />
                        <span aria-hidden className="min-w-0 flex-1">
                          <span
                            data-text={shot.purpose}
                            className={cn("line-clamp-2 text-[13px] leading-snug before:content-[attr(data-text)]", active ? "text-ink" : "text-ink-muted group-hover:text-ink")}
                          />
                          {(count > 0 || key || edited || touched.has(shot.shot_id)) && (
                            <span className="mt-1.5 flex items-center gap-2 [&_svg]:size-3.5">
                              {key && <Star className="text-brand-strong" />}
                              {touched.has(shot.shot_id) && <Wand2 className="text-brand-strong" />}
                              {edited && <PencilLine className="text-brand-strong" />}
                              {count > 0 && <TriangleAlert className="text-status-draft" />}
                            </span>
                          )}
                        </span>
                        {(count > 0 || key || edited || touched.has(shot.shot_id)) && (
                          <span className="sr-only">
                            {[
                              key && t("rc3_nav_key"),
                              touched.has(shot.shot_id) && t("rc3_nav_touched"),
                              edited && t("rc3_nav_edited"),
                              count > 0 && interpolate(t("rc3_stage_alerts"), { count: String(count) }),
                            ]
                              .filter(Boolean)
                              .join(", ")}
                          </span>
                        )}
                      </button>
                    </li>
                  );
                })}
              </ul>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/** What the small marks in the shot list mean; only the ones in use. */
export function NavigatorLegend({ direction, touched, hasAlerts }: { direction: Rc3Direction; touched: Set<string>; hasAlerts: boolean }) {
  const { t } = useLanguage();
  const items = [
    (direction.reading?.must_land?.length ?? 0) > 0 && { icon: Star, label: t("rc3_nav_key") },
    touched.size > 0 && { icon: Wand2, label: t("rc3_nav_touched") },
    direction.edited && { icon: PencilLine, label: t("rc3_nav_edited") },
    hasAlerts && { icon: TriangleAlert, label: t("rc3_nav_alerts"), warn: true },
  ].filter((item): item is { icon: typeof Star; label: string; warn?: boolean } => Boolean(item));
  if (items.length === 0) return null;
  return (
    <ul className="hidden flex-wrap gap-x-4 gap-y-1 px-1 text-xs text-ink-muted lg:flex" data-testid="nav-legend">
      {items.map(({ icon: Icon, label, warn }) => (
        <li key={label} className="inline-flex items-center gap-1.5">
          <Icon aria-hidden className={cn("size-3.5", warn ? "text-status-draft" : "text-brand-strong")} />
          {label}
        </li>
      ))}
    </ul>
  );
}
