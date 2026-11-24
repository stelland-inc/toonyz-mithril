"use client";

import { useState } from "react";
import { Camera, Frame, Map as MapIcon, TriangleAlert } from "lucide-react";
import { cn } from "@/ui";
import { SegmentTabs } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import type { StageBundle } from "../hooks/useStage";
import { actorDiff, framedButAbsent, sceneStartChanges, screenFlips, shotGaps, type StageGap, type StageShot } from "../utils/stagePlan";
import { unplaced } from "../utils/stageMap";
import { angleWord, changeText, moveWord, particles, sizeWord, transitionWord } from "../utils/stageWords";
import { shotLabel } from "../utils/shotLabels";
import { CheckLine } from "./CheckLine";
import { ChangeIcon, StageCast, fieldText } from "./StageCast";
import { StageFrame, StageMap } from "./StageMap";

const GAP_KEYS: Record<StageGap, TranslationKey> = {
  camera_position: "rc3_stage_gap_camera",
  zone: "rc3_stage_gap_zone",
  facing: "rc3_stage_gap_facing",
  camera_toward: "rc3_stage_gap_toward",
  floor_plan: "rc3_stage_gap_plan",
};

/** A heading over one part of the staging. */
export function StageHeading({ icon: Icon, title, note, aside }: { icon: typeof Camera; title: string; note?: string; aside?: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
      <div className="min-w-0">
        <h6 className="flex items-center gap-2 text-sm font-semibold text-ink">
          <Icon aria-hidden className="size-4 shrink-0 text-brand-strong" />
          {title}
        </h6>
        {note && <p className="mt-0.5 text-xs leading-relaxed text-ink-muted">{note}</p>}
      </div>
      {aside}
    </div>
  );
}

/** What the camera does in this shot, as staged. Its place is not in the data, and the panel says so. */
export function StageCamera({ bundle, shot }: { bundle: StageBundle; shot: StageShot }) {
  const { t } = useLanguage();
  const { name } = bundle.names;
  const facts: Array<[TranslationKey, string]> = [
    ["rc3_stage_camera_size", sizeWord(t, shot.camera.size)],
    ["rc3_stage_camera_angle", angleWord(t, shot.camera.angle)],
    ["rc3_stage_camera_move", moveWord(t, shot.camera.move)],
    ["rc3_stage_camera_toward", shot.camera.toward ? name(shot.camera.toward) : t("rc3_stage_unspecified")],
    ["rc3_stage_camera_position", t("rc3_stage_not_in_data")],
  ];
  return (
    <dl className="grid grid-cols-[6rem_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-sm">
      {facts.map(([key, value]) => (
        <div key={key} className="contents">
          <dt className="text-xs leading-5 text-ink-muted">{t(key)}</dt>
          <dd className={cn("leading-5", key === "rc3_stage_camera_position" ? "text-ink-muted" : "text-ink")}>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Everything that moves or changes in a shot, in order, and what the engine is holding back. */
export function StageChanges({ bundle, shot, testId }: { bundle: StageBundle; shot: StageShot; testId?: string }) {
  const { t } = useLanguage();
  const { name, zone } = bundle.names;
  const word = (id: string | null | undefined) => (id && bundle.model.zones.some((z) => z.id === id) ? zone(id) : name(id));
  if (shot.changes.length === 0) return <p className="text-sm text-ink-muted" data-testid={testId}>{t("rc3_stage_no_changes")}</p>;
  return (
    <ol className="space-y-1.5" data-testid={testId}>
      {shot.changes.map((change, index) => (
        <li key={index} className="flex items-start gap-2 text-sm leading-relaxed text-ink">
          <ChangeIcon kind={change.kind} />
          <span className="min-w-0">
            {changeText(t, change, word, (id) => Boolean(bundle.scene.entry.props[id]))}
            {!change.applied && <span className="ml-1.5 text-xs text-status-draft">{t("rc3_stage_held")}</span>}
          </span>
        </li>
      ))}
    </ol>
  );
}

/** What does not add up in a shot, in plain words: the staging's own checks and what the positions show. */
export function StageShotFindings({ bundle, index, testId }: { bundle: StageBundle; index: number; testId?: string }) {
  const { t } = useLanguage();
  const { scene, entry, before } = bundle;
  const shot = scene.shots[index];
  const { name, zone } = bundle.names;
  const absent = framedButAbsent(shot);
  const flips = screenFlips(scene.shots[index - 1], shot);
  const starts = index === 0 ? sceneStartChanges(before, scene) : [];
  const checks = entry.stateValidation ? [] : entry.violations.filter((v) => v.shot_id === shot.shotId);
  if (absent.length + flips.length + starts.length + checks.length === 0) return null;
  return (
    <div className="space-y-2 rounded-xl border border-status-draft/30 bg-status-draft/[0.07] px-3.5 py-3" data-testid={testId}>
      <p className="flex items-center gap-2 text-sm font-semibold text-status-draft">
        <TriangleAlert aria-hidden className="size-4 shrink-0" />
        {t("rc3_stage_findings")}
      </p>
      <ul className="space-y-2 text-sm leading-relaxed text-ink">
        {absent.map((id) => (
          <li key={`absent-${id}`}>{particles(interpolate(t("rc3_stage_finding_absent"), { name: name(id) }))}</li>
        ))}
        {flips.map((id) => (
          <li key={`flip-${id}`}>{interpolate(t("rc3_stage_finding_flip"), { name: name(id) })}</li>
        ))}
        {starts.map((change) => (
          <li key={`start-${change.actor}`}>
            {interpolate(t("rc3_stage_finding_start"), {
              name: name(change.actor),
              before: change.fields.map((f) => fieldText(t, f, change.before, name, zone)).join(", "),
              after: change.fields.map((f) => fieldText(t, f, change.after, name, zone)).join(", "),
            })}
          </li>
        ))}
        {checks.map((v, i) => (
          <CheckLine key={`${v.code}-${i}`} code={v.code} level={v.level} showSeverity shotId={v.shot_id} message={v.message} />
        ))}
      </ul>
    </div>
  );
}

/** Which map this is, said once under it. */
export function StageMapNote({ bundle, className }: { bundle: StageBundle; className?: string }) {
  const { t } = useLanguage();
  return (
    <p className={cn("text-xs leading-relaxed text-ink-muted", className)} data-testid="stage-map-note">
      {bundle.model.hasPlan
        ? interpolate(t("rc3_stage_map_note_room"), { version: String(bundle.layout?.version ?? "–") })
        : t("rc3_stage_map_note_areas")}
    </p>
  );
}

export function mapLabel(t: (key: TranslationKey) => string, bundle: StageBundle, state: StageShot["start"], shotId: string): string {
  const people = bundle.scene.cast
    .filter((id) => state.actors[id]?.present)
    .map((id) => `${bundle.names.name(id)}: ${bundle.names.zone(state.actors[id].zone)}`)
    .join("; ");
  return interpolate(t("rc3_stage_map_label"), { shot: shotLabel(t, shotId), people: people || t("rc3_stage_nobody_here") });
}

/**
 * One shot's blocking: the room from above, what the picture shows, the camera, everyone's place and stance, and what
 * changes. Used beside the shot's direction and as the middle of the scene view.
 */
export function StageShotPanel({ bundle, index, wide = false }: { bundle: StageBundle; index: number; wide?: boolean }) {
  const { t } = useLanguage();
  const [moment, setMoment] = useState<"start" | "end">("start");
  const { scene, model } = bundle;
  const shot = scene.shots[index];
  const previous = scene.shots[index - 1];
  const { name, zone } = bundle.names;
  const state = moment === "end" ? shot.end : shot.start;
  const changed = previous ? scene.cast.filter((id) => actorDiff(moment === "end" ? shot.start.actors[id] : previous.start.actors[id], state.actors[id]).length > 0) : [];
  const missing = unplaced(model, state, scene.cast);
  const gaps = shotGaps(shot, model.hasPlan);
  const same = JSON.stringify(shot.start) === JSON.stringify(shot.end);
  return (
    <div className="space-y-5" data-testid={`stage-shot-${shot.shotId}`}>
      <div className={cn("grid items-start gap-x-6 gap-y-5", wide && "lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]")}>
        <section className="min-w-0 space-y-2.5">
          <StageHeading
            icon={MapIcon}
            title={t("rc3_stage_map_title")}
            aside={
              <SegmentTabs
                label={t("rc3_stage_moment")}
                items={[
                  { id: "start" as const, label: t("rc3_stage_moment_start") },
                  { id: "end" as const, label: t("rc3_stage_moment_end") },
                ]}
                value={moment}
                onChange={setMoment}
              />
            }
          />
          <div className="overflow-hidden rounded-2xl border border-line">
            <StageMap
              scene={scene}
              model={model}
              state={state}
              shot={shot}
              moment={moment}
              name={name}
              zoneName={zone}
              highlight={changed}
              label={mapLabel(t, bundle, state, shot.shotId)}
              testId={`stage-map-${shot.shotId}`}
            />
          </div>
          <StageMapNote bundle={bundle} />
          {moment === "end" && same && <p className="text-xs text-ink-muted">{t("rc3_stage_same_end")}</p>}
          {missing.length > 0 && (
            <p className="text-xs text-status-draft" data-testid="stage-unplaced">
              {interpolate(t("rc3_stage_unplaced"), { names: missing.map((id) => name(id)).join(", ") })}
            </p>
          )}
        </section>
        <section className={cn("grid min-w-0 gap-5", !wide && "sm:grid-cols-2")}>
          <div className="min-w-0 space-y-2.5">
            <StageHeading icon={Frame} title={t("rc3_stage_frame_title")} note={t("rc3_stage_frame_note")} />
            <StageFrame scene={scene} shot={shot} name={name} testId={`stage-frame-${shot.shotId}`} />
          </div>
          <div className={cn("min-w-0 space-y-2.5", wide && "border-t border-line pt-4")}>
            <StageHeading icon={Camera} title={t("rc3_stage_camera_title")} />
            <StageCamera bundle={bundle} shot={shot} />
            {shot.transition && (
              <p className="text-xs leading-relaxed text-ink-muted" title={shot.transition.reason || undefined}>
                {interpolate(t("rc3_stage_transition_in"), { kind: transitionWord(t, shot.transition.kind) })}
              </p>
            )}
          </div>
        </section>
      </div>
      <StageShotFindings bundle={bundle} index={index} testId={`stage-findings-${shot.shotId}`} />
      <div className={cn("grid items-start gap-5", wide ? "md:grid-cols-2" : "min-[1400px]:grid-cols-2")}>
        <section className="min-w-0 space-y-2.5">
          <h6 className="text-sm font-semibold text-ink">{t("rc3_stage_cast_title")}</h6>
          <StageCast scene={scene} shot={shot} moment={moment} previous={previous} name={name} zone={zone} testId={`stage-cast-list-${shot.shotId}`} />
        </section>
        <section className="min-w-0 space-y-2.5">
          <h6 className="text-sm font-semibold text-ink">{t("rc3_stage_changes_title")}</h6>
          <StageChanges bundle={bundle} shot={shot} testId={`stage-changes-${shot.shotId}`} />
          <details className="group pt-1 text-xs text-ink-muted" data-testid={`stage-gaps-${shot.shotId}`}>
            <summary className="cursor-pointer rounded py-1 outline-none hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/60">
              {interpolate(t("rc3_stage_gaps"), { count: String(gaps.length) })}
            </summary>
            <ul className="mt-1.5 list-disc space-y-1 pl-5 leading-relaxed">
              {gaps.map((gap) => (
                <li key={gap}>{t(GAP_KEYS[gap])}</li>
              ))}
            </ul>
          </details>
        </section>
      </div>
    </div>
  );
}
