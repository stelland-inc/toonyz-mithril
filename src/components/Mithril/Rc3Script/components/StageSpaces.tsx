"use client";

import { CircleHelp, DoorOpen, Loader2, MapPinOff, MoveRight, RotateCw, TriangleAlert } from "lucide-react";
import { cn } from "@/ui";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import type { StageBundle, StageStatus } from "../hooks/useStage";
import type { StageScene, StageShot } from "../utils/stagePlan";
import { sceneTransitions, shotSpaces, spaceOf, stepsOf, transitions } from "../utils/stageRooms";
import { doorWord, particles, thingsText, type StageName } from "../utils/stageWords";
import { shotLabel } from "../utils/shotLabels";
import { StageMap, castColour, castMark } from "./StageMap";

type T = (key: TranslationKey) => string;

const NOTES: Record<Exclude<StageStatus, "ok" | "loading">, TranslationKey> = {
  off: "rc3_stage_plan_off",
  error: "rc3_stage_plan_error",
  missing: "rc3_stage_plan_missing",
  unreadable: "rc3_stage_plan_unreadable",
};

/** Why there is no map. Positions are never filled in from anything else. */
export function StagePlanNote({ status, retry, className }: { status: Exclude<StageStatus, "ok">; retry: () => void; className?: string }) {
  const { t } = useLanguage();
  const Icon = status === "loading" ? Loader2 : status === "off" ? MapPinOff : TriangleAlert;
  return (
    <div
      role={status === "error" ? "alert" : "status"}
      className={cn("flex min-h-40 flex-col items-center justify-center gap-3 rounded-2xl border border-dashed border-line-strong bg-white/[0.015] px-5 py-8 text-center", className)}
      data-testid="stage-plan-note"
      data-status={status}
    >
      <Icon aria-hidden className={cn("size-6 text-ink-muted", status === "loading" && "animate-spin motion-reduce:animate-none")} />
      <p className="max-w-prose text-sm leading-relaxed text-ink-muted">{t(status === "loading" ? "rc3_stage_plan_loading" : NOTES[status])}</p>
      {status === "error" && (
        <Button variant="outline" size="sm" onClick={retry}>
          <RotateCw aria-hidden className="size-4" />
          {t("rc3_stage_plan_retry")}
        </Button>
      )}
    </div>
  );
}

/** Marks what the staging only proposes, next to what the plan verified. */
export function ProposedChip() {
  const { t } = useLanguage();
  return (
    <span className="inline-flex items-center rounded-full border border-line-strong px-2 py-0.5 text-[11px] font-medium text-ink-muted" title={t("rc3_stage_proposed_note")}>
      {t("rc3_stage_proposed")}
    </span>
  );
}

/** The title over one drawing. */
function SpaceHeading({ title, note, tone = "plain" }: { title: string; note?: string; tone?: "plain" | "unknown" }) {
  return (
    <figcaption className="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5 px-3.5 pb-2 pt-2.5">
      <span className={cn("inline-flex items-center gap-1.5 text-sm font-semibold", tone === "unknown" ? "text-status-draft" : "text-ink")}>
        {tone === "unknown" && <CircleHelp aria-hidden className="size-4 shrink-0" />}
        {title}
      </span>
      {note && <span className="text-xs leading-relaxed text-ink-muted">{note}</span>}
    </figcaption>
  );
}

/** What a drawing shows in words, for anyone who cannot see it. */
export function mapLabel(t: T, bundle: StageBundle, scene: StageScene, state: StageShot["start"], shotId: string, zones?: string[]): string {
  const { name, zone } = bundle.names;
  const people = scene.cast
    .filter((id) => state.actors[id]?.present && (!zones || zones.includes(state.actors[id].zone ?? "")))
    .map((id) => {
      const actor = state.actors[id];
      const parts = [`${name(id)}: ${zone(actor.zone)}`];
      parts.push(actor.facing ? interpolate(t("rc3_stage_facing_short"), { target: name(actor.facing) }) : t("rc3_stage_facing_unspecified"));
      parts.push(...thingsText(t, actor, name));
      return parts.join(", ");
    })
    .join("; ");
  const doors = scene.openings
    .filter((o) => !zones || o.between.some((id) => zones.includes(id)))
    .map((o) => `${name(o.id)}: ${doorWord(t, state.doors[o.id] ?? null)}`);
  return interpolate(t("rc3_stage_map_label"), { shot: shotLabel(t, shotId), people: [people || t("rc3_stage_nobody_here"), ...doors].join("; ") });
}

/**
 * The spaces of a shot: the scene's own room (or its areas, when no room is known) in one drawing with what lies beyond its
 * openings, and every other room apart, joined to nothing, because the plan does not say how they connect.
 */
export function StageRooms({
  bundle,
  scene,
  shot,
  moment,
  highlight = [],
  compact = false,
  moves = true,
  testId,
}: {
  bundle: StageBundle;
  scene: StageScene;
  shot: StageShot;
  moment: "start" | "end";
  highlight?: string[];
  compact?: boolean;
  /** Draw the shot's movement. */
  moves?: boolean;
  testId?: string;
}) {
  const { t } = useLanguage();
  const { names, model } = bundle;
  if (!model) return null;
  const state = moment === "end" ? shot.end : shot.start;
  const others = shotSpaces(scene, shot).filter((space) => space.kind === "elsewhere");
  const common = { scene, state, shot: moves ? shot : undefined, moment, name: names.name, zoneName: names.zone, highlight, compact };
  return (
    <div className="grid items-start gap-3" data-testid={testId ? `${testId}-rooms` : undefined}>
      <figure className={cn("m-0 min-w-0 overflow-hidden border border-line", compact ? "rounded-xl" : "rounded-2xl")} data-space="main" data-kind={model.kind}>
        <SpaceHeading title={names.room} note={model.kind === "room" ? undefined : t(scene.source === "room" ? "rc3_stage_room_no_walls" : "rc3_stage_room_areas")} />
        <StageMap {...common} model={model} label={mapLabel(t, bundle, scene, state, shot.shotId, model.zones.map((z) => z.id))} testId={testId} />
      </figure>
      {others.length > 0 && (
        <div className={cn("grid min-w-0 gap-3", !compact && "sm:grid-cols-2")}>
          {others.map((space) => (
            <figure
              key={space.key}
              className={cn("m-0 min-w-0 overflow-hidden border border-dashed border-status-draft/40", compact ? "rounded-xl" : "rounded-2xl")}
              data-space={space.key}
              data-kind="elsewhere"
            >
              <SpaceHeading title={names.space(space.zone)} note={compact ? undefined : t("rc3_stage_room_elsewhere_note")} tone="unknown" />
              <StageMap
                {...common}
                model={bundle.elsewhere(space.zone!)}
                label={mapLabel(t, bundle, scene, state, shot.shotId, [space.zone!])}
                testId={testId ? `${testId}-elsewhere-${space.zone}` : undefined}
              />
            </figure>
          ))}
        </div>
      )}
    </div>
  );
}

function People({ scene, ids, name }: { scene: StageScene; ids: string[]; name: StageName }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-x-2.5 gap-y-1">
      {ids.map((id) => (
        <span key={id} className="inline-flex items-center gap-1.5">
          <span aria-hidden className="inline-flex size-5 shrink-0 items-center justify-center rounded-full text-[11px] font-bold text-[#14101f]" style={{ background: castColour(scene.cast, id) }}>
            {castMark(scene.cast, id, name)}
          </span>
          {name(id)}
        </span>
      ))}
    </span>
  );
}

/** The spaces a shot involves and who is in each, and every move from one space to another: what the drawings show, in words. */
export function StageSpaceList({ bundle, scene, shot, moment, testId }: { bundle: StageBundle; scene: StageScene; shot: StageShot; moment: "start" | "end"; testId?: string }) {
  const { t } = useLanguage();
  const { name, space } = bundle.names;
  const spaces = shotSpaces(scene, shot);
  const moves = transitions(scene, shot);
  const first = scene.shots[0] === shot;
  const since = first ? sceneTransitions(bundle.before?.scene ?? null, scene) : [];
  const doors = scene.openings.filter((o) => o.id in shot.start.doors);
  if (spaces.length < 2 && moves.length === 0 && since.length === 0 && doors.length === 0) return null;
  // A room also says which of its areas.
  const at = (from: StageBundle["names"], id: string, of: StageScene) =>
    spaceOf(of, id).kind === "room" ? interpolate(t("rc3_stage_space_area"), { space: from.space(id), area: from.zone(id) }) : from.space(id);
  return (
    <div className="space-y-3 rounded-xl border border-line bg-white/[0.02] px-3.5 py-3" data-testid={testId}>
      {spaces.length > 1 && (
        <section className="space-y-1.5">
          <h6 className="text-xs font-medium text-ink-muted">{t("rc3_stage_spaces_title")}</h6>
          <ul className="space-y-1.5 text-sm text-ink">
            {spaces.map((s) => {
              const here = moment === "end" ? s.end : s.start;
              return (
                <li key={s.key} className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1" data-space={s.key} data-kind={s.kind}>
                  <span className={cn("font-medium", s.kind === "elsewhere" && "text-status-draft")}>{s.kind === "room" ? bundle.names.room : space(s.zone)}</span>
                  {here.length > 0 ? <People scene={scene} ids={here} name={name} /> : <span className="text-xs text-ink-muted">{t("rc3_stage_space_empty")}</span>}
                </li>
              );
            })}
          </ul>
        </section>
      )}
      {doors.length > 0 && (
        <p className="text-sm text-ink" data-testid={testId ? `${testId}-doors` : undefined}>
          {doors.map((o) => `${name(o.id)}: ${doorWord(t, (moment === "end" ? shot.end : shot.start).doors[o.id] ?? null)}`).join(" · ")}
        </p>
      )}
      {since.length > 0 && (
        <TransitionList
          title={t("rc3_stage_since_scene")}
          testId={testId ? `${testId}-since` : undefined}
          items={since.map((move) => ({
            key: move.actor,
            known: false,
            text: interpolate(t("rc3_stage_transition_scene"), { who: name(move.actor), from: at(bundle.before!.names, move.from, bundle.before!.scene!), to: at(bundle.names, move.to, scene) }),
          }))}
        />
      )}
      {moves.length > 0 && (
        <TransitionList
          title={t("rc3_stage_transitions_title")}
          testId={testId ? `${testId}-moves` : undefined}
          items={moves.map((move, index) => ({
            key: `${move.actor}-${index}`,
            known: Boolean(move.via),
            text: interpolate(t(move.via ? "rc3_stage_transition_door" : move.atCut ? "rc3_stage_transition_cut" : "rc3_stage_transition_unknown"), {
              who: name(move.actor),
              from: at(bundle.names, move.from, scene),
              to: at(bundle.names, move.to, scene),
              door: move.via ? name(move.via) : "",
            }),
          }))}
        />
      )}
    </div>
  );
}

function TransitionList({ title, items, testId }: { title: string; items: Array<{ key: string; text: string; known: boolean }>; testId?: string }) {
  return (
    <section className="space-y-1.5" data-testid={testId}>
      <h6 className="text-xs font-medium text-ink-muted">{title}</h6>
      <ol className="space-y-1.5 text-sm leading-relaxed text-ink">
        {items.map((item) => (
          <li key={item.key} className="flex items-start gap-2" data-known={item.known ? "true" : "false"}>
            {item.known ? <DoorOpen aria-hidden className="mt-0.5 size-4 shrink-0 text-brand-strong" /> : <MoveRight aria-hidden className="mt-0.5 size-4 shrink-0 text-status-draft" />}
            <span className="min-w-0">{particles(item.text)}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}

/** What the marks on a map mean. */
export function StageLegend({ scene, shot, moment }: { scene: StageScene; shot: StageShot; moment: "start" | "end" }) {
  const { t } = useLanguage();
  const state = moment === "end" ? shot.end : shot.start;
  const people = Object.values(state.actors).filter((a) => a.present);
  const items: Array<[TranslationKey, React.ReactNode]> = [];
  if (people.some((a) => a.facing)) items.push(["rc3_stage_legend_facing", <path key="f" d="M3 2L13 8L3 14z" fill="currentColor" />]);
  if (moment === "start" && transitionsOrMoves(shot)) {
    items.push(["rc3_stage_legend_move", <path key="m" d="M1 8H11M11 8L8 5M11 8L8 11" fill="none" stroke="currentColor" strokeWidth="1.6" strokeDasharray="3 2" />]);
    items.push(["rc3_stage_legend_end", <circle key="e" cx="8" cy="8" r="5.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeDasharray="3 2" />]);
  }
  if (people.some((a) => a.holding.length > 0)) items.push(["rc3_stage_legend_holding", <rect key="h" x="5" y="5" width="6" height="6" rx="1" fill="currentColor" transform="rotate(45 8 8)" />]);
  if (shot.camera.toward) items.push(["rc3_stage_legend_camera", <circle key="c" cx="8" cy="8" r="6" fill="none" stroke="rgb(var(--m-brand-strong))" strokeWidth="1.8" strokeDasharray="3.5 2.5" />]);
  if (items.length === 0) return null;
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1.5 text-xs text-ink-muted" aria-label={t("rc3_stage_legend")} data-testid="stage-legend">
      {items.map(([key, mark]) => (
        <li key={key} className="inline-flex items-center gap-1.5">
          <svg aria-hidden viewBox="0 0 16 16" className="size-4 shrink-0 text-ink">
            {mark}
          </svg>
          {t(key)}
        </li>
      ))}
    </ul>
  );
}

const transitionsOrMoves = (shot: StageShot) => stepsOf(shot).some((step) => !step.atCut && step.to);
