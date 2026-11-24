"use client";

import { Eye, EyeOff, Hand, MoveRight } from "lucide-react";
import { cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { actorDiff, type ActorField, type StageActor, type StagePerformance, type StageScene, type StageShot } from "../utils/stagePlan";
import { spaceOf } from "../utils/stageRooms";
import { depthWord, nuanceWord, screenWord, stanceWords, thingsText, type StageName } from "../utils/stageWords";
import type { SceneNames } from "../utils/stageNames";
import { castColour, castMark } from "./StageMap";

const FIELD_KEYS: Record<ActorField, TranslationKey> = {
  presence: "rc3_stage_field_presence",
  zone: "rc3_stage_field_zone",
  posture: "rc3_stage_field_posture",
  facing: "rc3_stage_field_facing",
  holding: "rc3_stage_field_holding",
};

/** What a field was before, in words. */
export function fieldText(
  t: (key: TranslationKey) => string,
  field: ActorField,
  actor: StageActor,
  name: StageName,
  zone: StageName
): string {
  switch (field) {
    case "presence":
      return t(actor.present ? "rc3_stage_present" : "rc3_stage_absent");
    case "zone":
      return zone(actor.zone);
    case "posture":
      return stanceWords(t, actor, name);
    case "facing":
      return actor.facing ? name(actor.facing) : t("rc3_stage_unknown");
    default:
      return thingsText(t, actor, name).join(" · ") || t("rc3_stage_nothing");
  }
}

/** An area in words; one that is in another room says so. */
export function placeName(scene: StageScene, names: SceneNames): StageName {
  return (id) => (id && spaceOf(scene, id).kind === "elsewhere" ? names.space(id) : names.zone(id));
}

export function CastToken({ cast, id, name, className }: { cast: string[]; id: string; name: StageName; className?: string }) {
  return (
    <span
      aria-hidden
      className={cn("inline-flex size-7 shrink-0 items-center justify-center rounded-full text-xs font-bold text-[#14101f]", className)}
      style={{ background: castColour(cast, id) }}
    >
      {castMark(cast, id, name)}
    </span>
  );
}

/**
 * Everyone in the scene at one moment of a shot: the area, how they stand, what they face, what they hold, and whether
 * the camera sees them (a side of the picture, never a side of the room). What differs from the previous shot is marked
 * with what it was.
 */
export function StageCast({
  scene,
  shot,
  moment,
  previous,
  names,
  testId,
}: {
  scene: StageScene;
  shot: StageShot;
  moment: "start" | "end";
  /** The end of the shot before, to compare with; absent on a scene's first shot. */
  previous?: StageShot;
  names: SceneNames;
  testId?: string;
}) {
  const { t } = useLanguage();
  const { name } = names;
  const zone = placeName(scene, names);
  const state = moment === "end" ? shot.end : shot.start;
  // "Start" is compared with how the shot before began: what changed for the viewer between the two pictures.
  const compare = moment === "end" ? shot.start : previous?.start;
  const frame = new Map(shot.frame.map((f) => [f.id, f]));
  const here = scene.cast.filter((id) => state.actors[id]?.present);
  const away = scene.cast.filter((id) => state.actors[id] && !state.actors[id].present);

  return (
    <div className="space-y-2.5" data-testid={testId}>
      <ul className="space-y-2.5">
        {here.map((id) => {
          const actor = state.actors[id];
          const seen = frame.get(id);
          const performance = shot.performances.find((p) => p.id === id);
          const changed = compare ? actorDiff(compare.actors[id], actor) : [];
          const before = compare?.actors[id];
          const look = moment === "start" ? shot.seen[id] : undefined;
          const hints = [
            look?.behind ? interpolate(t("rc3_stage_behind_door"), { door: name(look.behind) }) : "",
            look?.view === "back" ? t("rc3_stage_view_back") : "",
          ].filter(Boolean);
          const line = (field: ActorField, value: string) => {
            const differs = changed.includes(field);
            return (
              <div key={field} className="grid grid-cols-[5rem_minmax(0,1fr)] items-baseline gap-x-3">
                <dt className="text-xs text-ink-muted">{t(FIELD_KEYS[field])}</dt>
                <dd className={cn("text-sm leading-snug", differs ? "font-semibold text-status-draft" : "text-ink")}>
                  {value}
                  {differs && before && before.present && (
                    <span className="mt-0.5 block text-xs font-normal text-ink-muted">
                      {interpolate(t(moment === "end" ? "rc3_stage_was_start" : "rc3_stage_was_previous"), { value: fieldText(t, field, before, name, zone) })}
                    </span>
                  )}
                </dd>
              </div>
            );
          };
          return (
            <li key={id} className="rounded-xl border border-line bg-white/[0.02] px-3.5 py-3" data-testid={`stage-cast-${id}`} data-changed={changed.join(",") || undefined}>
              <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
                <CastToken cast={scene.cast} id={id} name={name} />
                <span className="text-sm font-semibold text-ink">{name(id)}</span>
                <span className={cn("ml-auto inline-flex items-center gap-1.5 text-xs", seen ? "text-ink" : "text-ink-muted")}>
                  {seen ? <Eye aria-hidden className="size-3.5 text-brand-strong" /> : <EyeOff aria-hidden className="size-3.5" />}
                  {seen
                    ? interpolate(t("rc3_stage_on_screen"), { side: screenWord(t, seen.screen), depth: depthWord(t, seen.depth) })
                    : t("rc3_stage_off_screen")}
                </span>
              </div>
              {hints.length > 0 && <p className="mt-1.5 text-xs text-status-draft">{hints.join(" · ")}</p>}
              <dl className="mt-2.5 space-y-1.5">
                {changed.includes("presence") && line("presence", t("rc3_stage_present"))}
                {line("zone", zone(actor.zone))}
                {line("posture", stanceWords(t, actor, name))}
                {line("facing", actor.facing ? name(actor.facing) : t("rc3_stage_unknown"))}
                {(thingsText(t, actor, name).length > 0 || changed.includes("holding")) && line("holding", fieldText(t, "holding", actor, name, zone))}
                {performance && <PerformanceLine performance={performance} name={name} />}
              </dl>
            </li>
          );
        })}
      </ul>
      {here.length === 0 && <p className="text-sm text-ink-muted">{t("rc3_stage_nobody_here")}</p>}
      {away.length > 0 && (
        <p className="text-xs leading-relaxed text-ink-muted" data-testid={testId ? `${testId}-away` : undefined}>
          {interpolate(t("rc3_stage_away"), { names: away.map((id) => (moment === "start" && shot.seen[id]?.arriving ? `${name(id)} (${t("rc3_stage_arriving")})` : name(id))).join(", ") })}
        </p>
      )}
    </div>
  );
}

/** What someone feels in a shot, as the staging proposes it. */
export function PerformanceLine({ performance, name }: { performance: StagePerformance; name: StageName }) {
  const { t } = useLanguage();
  return (
    <div className="grid grid-cols-[5rem_minmax(0,1fr)] items-baseline gap-x-3 border-t border-line pt-2" data-testid={`stage-performance-${performance.id}`}>
      <dt className="text-xs text-ink-muted">{t("rc3_stage_field_feeling")}</dt>
      <dd className="text-sm leading-snug text-ink">
        {nuanceWord(t, performance.startNuance, performance.endNuance)}
        {performance.intensity !== null && (
          <span className="ml-2 inline-flex items-center gap-0.5 align-middle" title={interpolate(t("rc3_stage_intensity"), { value: String(performance.intensity) })}>
            <span className="sr-only">{interpolate(t("rc3_stage_intensity"), { value: String(performance.intensity) })}</span>
            {[1, 2, 3, 4, 5].map((step) => (
              <span key={step} aria-hidden className={cn("h-2.5 w-1 rounded-full", step <= performance.intensity! ? "bg-brand-strong" : "bg-white/[0.14]")} />
            ))}
          </span>
        )}
        {performance.gaze && <span className="mt-0.5 block text-xs text-ink-muted">{interpolate(t("rc3_stage_gaze"), { target: name(performance.gaze) })}</span>}
        {performance.intent && <span className="mt-0.5 block text-xs leading-relaxed text-ink-muted">{performance.intent}</span>}
      </dd>
    </div>
  );
}

/** One line of the changes list: an arrow for a move, a hand for contact or a thing, else a dot. */
export function ChangeIcon({ kind }: { kind: string }) {
  if (kind === "move" || kind === "enter" || kind === "exit" || kind === "reblock") return <MoveRight aria-hidden className="mt-0.5 size-4 shrink-0 text-brand-strong" />;
  if (kind === "contact" || kind === "item") return <Hand aria-hidden className="mt-0.5 size-4 shrink-0 text-ink-muted" />;
  return <span aria-hidden className="mt-2 size-1.5 shrink-0 rounded-full bg-ink-muted" />;
}
