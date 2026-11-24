"use client";

import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, Table2, TriangleAlert } from "lucide-react";
import { IconButton, cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { sceneStartMode } from "@/lib/rc3/sceneStart";
import type { Stage, StageBundle } from "../hooks/useStage";
import { actorDiff, framedButAbsent, screenFlips, type StageShot } from "../utils/stagePlan";
import { stanceWords, transitionWord } from "../utils/stageWords";
import { sceneLabel, shotLabel, shotShortLabel } from "../utils/shotLabels";
import { SceneStartLine } from "./SceneStartLine";
import { CastToken } from "./StageCast";
import { StageMap } from "./StageMap";
import { StageChanges, StageHeading, StageShotPanel, mapLabel } from "./StageShotPanel";

/** How many things a shot's staging asks the producer to look at. */
export function stageShotAlerts(bundle: StageBundle, index: number): number {
  const shot = bundle.scene.shots[index];
  const checks = bundle.entry.stateValidation ? 0 : bundle.entry.violations.filter((v) => v.shot_id === shot.shotId).length;
  return checks + framedButAbsent(shot).length + screenFlips(bundle.scene.shots[index - 1], shot).length;
}

/** The shot before or after, small, with what changes in it. */
function NeighbourCard({ bundle, index, side, onOpen }: { bundle: StageBundle; index: number; side: "previous" | "next"; onOpen: (shotId: string) => void }) {
  const { t } = useLanguage();
  const { scene, model, names } = bundle;
  const shot: StageShot | undefined = scene.shots[index];
  const reference = scene.shots[side === "previous" ? index + 1 : index - 1];
  if (!shot || !reference) {
    return (
      <div className="flex min-h-32 items-center justify-center rounded-2xl border border-dashed border-line px-4 text-center text-sm text-ink-muted">
        {t(side === "previous" ? "rc3_stage_no_previous" : "rc3_stage_no_next")}
      </div>
    );
  }
  const changed = scene.cast.filter((id) => actorDiff(shot.start.actors[id], reference.start.actors[id]).length > 0);
  return (
    <section className="min-w-0 space-y-2.5" aria-label={shotLabel(t, shot.shotId)} data-testid={`stage-${side}`}>
      <div className="flex items-center justify-between gap-2">
        <h6 className="text-xs font-medium text-ink-muted">{t(side === "previous" ? "rc3_stage_previous" : "rc3_stage_next")}</h6>
        <button
          type="button"
          onClick={() => onOpen(shot.shotId)}
          className="inline-flex min-h-7 items-center rounded px-1 text-sm font-semibold text-brand-strong outline-none hover:underline focus-visible:ring-2 focus-visible:ring-brand-strong/60"
        >
          {shotLabel(t, shot.shotId)}
        </button>
      </div>
      <div className="overflow-hidden rounded-xl border border-line">
        <StageMap
          scene={scene}
          model={model}
          state={shot.start}
          shot={shot}
          name={names.name}
          zoneName={names.zone}
          highlight={changed}
          compact
          label={mapLabel(t, bundle, shot.start, shot.shotId)}
        />
      </div>
      <StageChanges bundle={bundle} shot={shot} />
    </section>
  );
}

/** Who is where in every shot of the scene; a cell that differs from the shot before is marked. */
function ContinuityTable({ bundle, activeShotId, onOpen }: { bundle: StageBundle; activeShotId: string; onOpen: (shotId: string) => void }) {
  const { t } = useLanguage();
  const { scene, names } = bundle;
  return (
    <section className="space-y-2.5" data-testid="stage-continuity">
      <StageHeading icon={Table2} title={t("rc3_stage_continuity_title")} note={t("rc3_stage_continuity_note")} />
      <div className="m-scroll overflow-x-auto rounded-2xl border border-line outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/60" tabIndex={0} role="region" aria-label={t("rc3_stage_continuity_title")}>
        <table className="w-full min-w-max border-collapse text-left text-xs">
          <thead>
            <tr>
              <th scope="col" className="sticky left-0 z-10 min-w-32 bg-surface-raised px-3 py-2.5 font-medium text-ink-muted">
                {t("rc3_stage_cast_title")}
              </th>
              {scene.shots.map((shot) => (
                <th key={shot.shotId} scope="col" className={cn("min-w-36 max-w-56 px-3 py-2 align-top", shot.shotId === activeShotId && "bg-brand/10")}>
                  <button
                    type="button"
                    onClick={() => onOpen(shot.shotId)}
                    aria-current={shot.shotId === activeShotId ? "true" : undefined}
                    className="-ml-1 inline-flex min-h-7 items-center rounded px-1 text-sm font-semibold text-ink outline-none hover:text-brand-strong focus-visible:ring-2 focus-visible:ring-brand-strong/60"
                  >
                    {shotShortLabel(shot.shotId)}
                  </button>
                  {shot.transition && <span className="mt-0.5 block font-normal text-ink-muted">{transitionWord(t, shot.transition.kind)}</span>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {scene.cast.map((id) => (
              <tr key={id} className="border-t border-line">
                <th scope="row" className="sticky left-0 z-10 bg-surface-raised px-3 py-2.5 font-medium text-ink">
                  <span className="flex items-center gap-2">
                    <CastToken scene={scene} id={id} name={names.name} className="size-6" />
                    <span className="max-w-28">{names.name(id)}</span>
                  </span>
                </th>
                {scene.shots.map((shot, index) => {
                  const actor = shot.start.actors[id];
                  const previous = scene.shots[index - 1];
                  const differs = previous ? actorDiff(previous.start.actors[id], actor) : [];
                  const seen = shot.frame.some((f) => f.id === id);
                  return (
                    <td
                      key={shot.shotId}
                      className={cn("max-w-56 px-3 py-2.5 align-top leading-relaxed", shot.shotId === activeShotId && "bg-brand/10", differs.length > 0 && "bg-status-draft/[0.12]")}
                      data-changed={differs.join(",") || undefined}
                    >
                      {actor?.present ? (
                        <>
                          <span title={names.zone(actor.zone)} className={cn("line-clamp-3 font-medium", differs.includes("zone") || differs.includes("presence") ? "text-status-draft" : "text-ink")}>{names.zone(actor.zone)}</span>
                          <span className={cn("block", differs.includes("posture") ? "text-status-draft" : "text-ink-muted")}>{stanceWords(t, actor, names.name)}</span>
                          <span className={cn("block", differs.includes("facing") ? "text-status-draft" : "text-ink-muted")}>
                            {actor.facing ? interpolate(t("rc3_stage_facing_short"), { target: names.name(actor.facing) }) : t("rc3_stage_facing_unspecified")}
                          </span>
                          {!seen && <span className="block text-ink-muted">{t("rc3_stage_off_screen")}</span>}
                        </>
                      ) : (
                        <span className={differs.includes("presence") ? "text-status-draft" : "text-ink-muted"}>{t("rc3_stage_absent")}</span>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/**
 * The staging of a direction, scene by scene: the shot being read in the middle with the one before and after beside it,
 * and who is where in every shot. It follows the shot open in the shot view. Read only; it stores and sends nothing.
 */
export function StageBoard({ stage, openShotId, onOpenShot, children }: { stage: Stage; openShotId: string | null; onOpenShot: (shotId: string) => void; children?: (sceneId: string) => React.ReactNode }) {
  const { t } = useLanguage();
  const found = openShotId ? stage.find(openShotId) : null;
  // A scene picked here stays picked until a shot of another scene is opened.
  const [pickedScene, setPickedScene] = useState<string | null>(null);
  useEffect(() => setPickedScene(null), [openShotId]);
  const bundle = stage.scenes.find((s) => s.sceneId === pickedScene) ?? found?.bundle ?? stage.scenes[0];
  if (!bundle) return null;
  const index = found && found.bundle === bundle ? found.index : 0;
  const { scene } = bundle;
  const shot = scene.shots[index];
  const mode = sceneStartMode(bundle.entry);
  const go = (next: number) => {
    const target = scene.shots[next];
    if (target) onOpenShot(target.shotId);
  };
  const pick = (next: StageBundle) => {
    setPickedScene(next.sceneId);
    if (next.scene.shots[0]) onOpenShot(next.scene.shots[0].shotId);
  };

  return (
    <div className="space-y-6" data-testid="stage-board">
      <div className="space-y-4">
        <div role="group" aria-label={t("rc3_stage_scenes")} className="flex flex-wrap gap-2">
          {stage.scenes.map((s) => {
            const alerts = s.scene.shots.reduce((sum, _, i) => sum + stageShotAlerts(s, i), 0);
            const active = s === bundle;
            return (
              <button
                key={s.sceneId}
                type="button"
                aria-pressed={active}
                onClick={() => pick(s)}
                data-testid={`stage-scene-${s.sceneId}`}
                className={cn(
                  "inline-flex min-h-10 items-center gap-2 rounded-xl border px-3.5 py-1.5 text-left text-sm font-medium outline-none transition-colors duration-200 focus-visible:ring-2 focus-visible:ring-brand-strong/60",
                  active ? "border-brand-strong/45 bg-brand/15 text-ink" : "border-line bg-white/[0.02] text-ink-muted hover:border-line-strong hover:text-ink"
                )}
              >
                {sceneLabel(t, s.sceneId)}
                {alerts > 0 && (
                  <span className="inline-flex items-center gap-1 text-xs font-semibold text-status-draft">
                    <TriangleAlert aria-hidden className="size-3.5" />
                    <span className="sr-only">{interpolate(t("rc3_stage_alerts"), { count: String(alerts) })}</span>
                    <span aria-hidden>{alerts}</span>
                  </span>
                )}
              </button>
            );
          })}
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-sm text-ink-muted">
          {(scene.look.time || scene.look.light) && <span>{[scene.look.time, scene.look.light].filter(Boolean).join(" · ")}</span>}
          {mode && <SceneStartLine sceneId={scene.sceneId} mode={mode} />}
        </div>
      </div>

      {shot ? (
        <>
          <div className="flex items-center gap-2" data-testid="stage-scrubber">
            <IconButton label={t("rc3_stage_previous")} variant="secondary" size="icon-sm" disabled={index === 0} onClick={() => go(index - 1)}>
              <ChevronLeft aria-hidden />
            </IconButton>
            <div role="group" aria-label={t("rc3_direction_shots")} className="m-scroll flex min-w-0 flex-1 gap-1.5 overflow-x-auto p-1">
              {scene.shots.map((s, i) => {
                const alerts = stageShotAlerts(bundle, i);
                return (
                  <button
                    key={s.shotId}
                    type="button"
                    aria-pressed={i === index}
                    aria-label={shotLabel(t, s.shotId)}
                    onClick={() => onOpenShot(s.shotId)}
                    className={cn(
                      "inline-flex h-10 shrink-0 items-center gap-1.5 rounded-lg px-3 text-sm font-semibold tabular-nums outline-none transition-colors duration-200 focus-visible:ring-2 focus-visible:ring-brand-strong/60",
                      i === index ? "bg-brand/25 text-ink ring-1 ring-inset ring-brand-strong/60" : "bg-white/[0.04] text-ink-muted hover:bg-white/[0.08] hover:text-ink"
                    )}
                  >
                    {shotShortLabel(s.shotId)}
                    {alerts > 0 && <span aria-hidden className="size-1.5 rounded-full bg-status-draft" />}
                  </button>
                );
              })}
            </div>
            <IconButton label={t("rc3_stage_next")} variant="secondary" size="icon-sm" disabled={index >= scene.shots.length - 1} onClick={() => go(index + 1)}>
              <ChevronRight aria-hidden />
            </IconButton>
          </div>

          <section aria-label={shotLabel(t, shot.shotId)} className="space-y-4">
            <h5 className="text-title-md font-semibold text-ink">{shotLabel(t, shot.shotId)}</h5>
            <StageShotPanel key={shot.shotId} bundle={bundle} index={index} wide />
          </section>

          <section className="space-y-3 border-t border-line pt-5" aria-label={t("rc3_stage_compare_title")}>
            <h5 className="text-sm font-semibold text-ink">{t("rc3_stage_compare_title")}</h5>
            <div className="grid items-start gap-5 md:grid-cols-2">
              <NeighbourCard bundle={bundle} index={index - 1} side="previous" onOpen={onOpenShot} />
              <NeighbourCard bundle={bundle} index={index + 1} side="next" onOpen={onOpenShot} />
            </div>
          </section>

          <ContinuityTable bundle={bundle} activeShotId={shot.shotId} onOpen={onOpenShot} />
        </>
      ) : (
        <p className="text-sm text-ink-muted">{t("rc3_stage_no_shots")}</p>
      )}
      {children?.(bundle.sceneId)}
    </div>
  );
}
