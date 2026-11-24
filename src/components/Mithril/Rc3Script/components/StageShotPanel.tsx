"use client";

import { useState } from "react";
import { Camera, Frame, Map as MapIcon, TriangleAlert } from "lucide-react";
import { cn } from "@/ui";
import { SegmentTabs } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import type { Rc3BlockingFinding } from "@/lib/rc3/rc3Blocking";
import type { StageBundle } from "../hooks/useStage";
import { actorDiff, shotGaps, type StagedShot, type StageGap, type StageScene, type StageShot } from "../utils/stagePlan";
import { findingText } from "../utils/stageFindings";
import { orderKnown } from "../utils/stageMap";
import { anyChange, shotSpaces } from "../utils/stageRooms";
import { angleWord, changeText, moveWord, sizeWord, transitionWord } from "../utils/stageWords";
import { shotLabel } from "../utils/shotLabels";
import { CheckLine } from "./CheckLine";
import { CastToken, ChangeIcon, PerformanceLine, StageCast, placeName } from "./StageCast";
import { StageFrame } from "./StageMap";
import { ProposedChip, StageLegend, StagePlanNote, StageRooms, StageSpaceList } from "./StageSpaces";

const GAP_KEYS: Record<StageGap, TranslationKey> = {
  camera_position: "rc3_stage_gap_camera",
  zone: "rc3_stage_gap_zone",
  facing: "rc3_stage_gap_facing",
  camera_toward: "rc3_stage_gap_toward",
  things: "rc3_stage_gap_things",
  connection: "rc3_stage_gap_connection",
  doors: "rc3_stage_gap_doors",
};

const LAYOUT_GAPS: Record<string, TranslationKey> = {
  NO_ROOM: "rc3_stage_gap_no_room",
  ROOM_NOT_READ: "rc3_stage_gap_room_not_read",
  NO_WALLS: "rc3_stage_gap_no_walls",
  ZONE_WITHOUT_WALL: "rc3_stage_gap_zone_wall",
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

/** A shot's verified state; null when the plan has none for it. */
export function verifiedShot(bundle: StageBundle, index: number): { scene: StageScene; shot: StageShot; previous: StageShot | undefined } | null {
  const { scene, staged } = bundle;
  const at = scene ? scene.shots.findIndex((s) => s.shotId === staged.shots[index]?.shotId) : -1;
  return scene && at >= 0 ? { scene, shot: scene.shots[at], previous: scene.shots[at - 1] } : null;
}

/** What the plan's checks found about one shot. */
export const shotFindings = (bundle: StageBundle, shotId: string): Rc3BlockingFinding[] => bundle.findings.filter((f) => f.shotId === shotId);

/** The stored checks of a scene without a verified state of its own kind (an older staging); a newer one has its record below. */
const shotChecks = (bundle: StageBundle, shotId: string) => (bundle.entry.stateValidation ? [] : bundle.entry.violations.filter((v) => v.shot_id === shotId));

/** How many things about a shot the staging asks the producer to look at, staged or not. */
export function stageShotAlerts(bundle: StageBundle, shotId: string): number {
  return shotChecks(bundle, shotId).length + shotFindings(bundle, shotId).length;
}

/** How many in the whole scene: every shot's, and those about the scene itself. */
export function stageSceneAlerts(bundle: StageBundle): number {
  return bundle.findings.length + (bundle.entry.stateValidation ? 0 : bundle.staged.shots.reduce((sum, s) => sum + shotChecks(bundle, s.shotId).length, 0));
}

/** What the camera does in this shot, as staged. Its place is not in the data, and the panel says so. */
export function StageCamera({ bundle, shot }: { bundle: StageBundle; shot: StagedShot }) {
  const { t } = useLanguage();
  const { name } = bundle.names;
  const facts: Array<[TranslationKey, string]> = [
    ["rc3_stage_camera_size", sizeWord(t, shot.camera.size)],
    ["rc3_stage_camera_angle", angleWord(t, shot.camera.angle)],
    ["rc3_stage_camera_move", moveWord(t, shot.camera.move)],
    ["rc3_stage_camera_toward", shot.camera.toward ? name(shot.camera.toward) : t("rc3_stage_unspecified")],
    ["rc3_stage_camera_position", t("rc3_stage_unknown")],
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

/** Everything that moves or changes in a shot, in order, and what the engine did not apply. */
export function StageChanges({ bundle, scene, shot, testId }: { bundle: StageBundle; scene: StageScene; shot: StageShot; testId?: string }) {
  const { t } = useLanguage();
  const place = placeName(scene, bundle.names);
  const areas = new Set([...scene.zones.map((z) => z.id), ...scene.openings.flatMap((o) => o.between)]);
  const travels = new Set(["enter", "exit", "move", "reblock"]);
  if (shot.changes.length === 0) return <p className="text-sm text-ink-muted" data-testid={testId}>{t("rc3_stage_no_changes")}</p>;
  return (
    <ol className="space-y-1.5" data-testid={testId}>
      {shot.changes.map((change, index) => {
        const word = (id: string | null | undefined) =>
          id && (areas.has(id) || (travels.has(change.kind) && (id === change.from || id === change.to))) ? place(id) : bundle.names.name(id);
        return (
          <li key={index} className="flex items-start gap-2 text-sm leading-relaxed text-ink" data-applied={change.applied ? "true" : "false"}>
            <ChangeIcon kind={change.kind} />
            <span className={cn("min-w-0", !change.applied && "text-ink-muted")}>
              {changeText(t, change, word, (id) => scene.things.includes(id))}
              {!change.applied && <span className="ml-1.5 text-xs text-status-draft">{t(change.waiting ? "rc3_stage_held" : "rc3_stage_not_applied")}</span>}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

/** One finding: who it is about when the plan says, and the sentence. */
export function StageFinding({ bundle, finding }: { bundle: StageBundle; finding: Rc3BlockingFinding }) {
  const { t } = useLanguage();
  const cast = bundle.scene?.cast ?? bundle.staged.cast;
  const { entity } = finding;
  return (
    <span className="flex items-start gap-2">
      {entity && cast.includes(entity) && <CastToken cast={cast} id={entity} name={bundle.names.name} className="mt-px size-5 text-[11px]" />}
      <span className="min-w-0">{findingText(t, finding, bundle.names.name, (id) => shotLabel(t, id))}</span>
    </span>
  );
}

/** What does not add up in a shot, in plain words: the plan's checks, and an older staging's own. Advice only. */
export function StageShotFindings({ bundle, shotId, testId }: { bundle: StageBundle; shotId: string; testId?: string }) {
  const { t } = useLanguage();
  const findings = shotFindings(bundle, shotId);
  const checks = shotChecks(bundle, shotId);
  if (findings.length + checks.length === 0) return null;
  return (
    <div className="space-y-2 rounded-xl border border-status-draft/30 bg-status-draft/[0.07] px-3.5 py-3" data-testid={testId}>
      <p className="flex items-center gap-2 text-sm font-semibold text-status-draft">
        <TriangleAlert aria-hidden className="size-4 shrink-0" />
        {t("rc3_stage_findings")}
      </p>
      <ul className="space-y-2 text-sm leading-relaxed text-ink">
        {findings.map((finding, i) => (
          <li key={`${finding.code}-${finding.entity ?? ""}-${i}`} data-finding-entity={finding.entity ?? undefined}>
            <StageFinding bundle={bundle} finding={finding} />
          </li>
        ))}
        {checks.map((v, i) => (
          <CheckLine key={`${v.code}-${i}`} code={v.code} level={v.level} showSeverity shotId={v.shot_id} message={v.message} />
        ))}
      </ul>
      <p className="text-xs text-ink-muted">{t("rc3_stage_findings_advice")}</p>
    </div>
  );
}

/** Which drawing this is, said once under it. */
export function StageMapNote({ bundle, className }: { bundle: StageBundle; className?: string }) {
  const { t } = useLanguage();
  const { scene, model } = bundle;
  if (!scene || !model) return null;
  const text =
    model.kind === "room"
      ? interpolate(t(orderKnown(scene) ? "rc3_stage_map_note_room" : "rc3_stage_map_note_room_no_order"), { version: scene.layoutVersion === null ? t("rc3_stage_unknown") : String(scene.layoutVersion) })
      : t(scene.source === "room" ? "rc3_stage_map_note_no_walls" : "rc3_stage_map_note_areas");
  return (
    <p className={cn("text-xs leading-relaxed text-ink-muted", className)} data-testid="stage-map-note">
      {text}
    </p>
  );
}

/** What is not known about a shot, listed instead of filled in. */
function StageGaps({ bundle, scene, shot }: { bundle: StageBundle; scene: StageScene; shot: StageShot }) {
  const { t } = useLanguage();
  const layout = scene.gaps.flatMap((gap) => {
    const [code, zone] = gap.split(":");
    const key = Object.prototype.hasOwnProperty.call(LAYOUT_GAPS, code) ? LAYOUT_GAPS[code] : null;
    return key ? [interpolate(t(key), { place: zone ? bundle.names.zone(zone) : "" })] : [];
  });
  const gaps = [...shotGaps(scene, shot).map((gap) => t(GAP_KEYS[gap])), ...layout];
  return (
    <details className="group pt-1 text-xs text-ink-muted" data-testid={`stage-gaps-${shot.shotId}`}>
      <summary className="cursor-pointer rounded py-1 outline-none hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/60">{interpolate(t("rc3_stage_gaps"), { count: String(gaps.length) })}</summary>
      <ul className="mt-1.5 list-disc space-y-1 pl-5 leading-relaxed">
        {gaps.map((gap) => (
          <li key={gap}>{gap}</li>
        ))}
      </ul>
    </details>
  );
}

/** The staging's proposals for a shot: the picture and the camera. Never a position in the room. */
function StageProposal({ bundle, shot, wide, className }: { bundle: StageBundle; shot: StagedShot; wide: boolean; className?: string }) {
  const { t } = useLanguage();
  return (
    <section className={cn("grid min-w-0 gap-5", !wide && "sm:grid-cols-2", className)}>
      <div className="min-w-0 space-y-2.5">
        <StageHeading icon={Frame} title={t("rc3_stage_frame_title")} note={t("rc3_stage_frame_note")} aside={<ProposedChip />} />
        <StageFrame cast={bundle.scene?.cast ?? bundle.staged.cast} shot={shot} name={bundle.names.name} testId={`stage-frame-${shot.shotId}`} />
      </div>
      <div className={cn("min-w-0 space-y-2.5", wide && "border-t border-line pt-4")}>
        <StageHeading icon={Camera} title={t("rc3_stage_camera_title")} aside={<ProposedChip />} />
        <StageCamera bundle={bundle} shot={shot} />
        {shot.transition && (
          <p className="text-xs leading-relaxed text-ink-muted" title={shot.transition.reason || undefined}>
            {interpolate(t("rc3_stage_transition_in"), { kind: transitionWord(t, shot.transition.kind) })}
          </p>
        )}
      </div>
    </section>
  );
}

/**
 * One shot's blocking: the room or rooms from above, the picture and the camera, everyone's place and stance, and what
 * changes. Used beside the shot's direction and as the middle of the scene view. Every position is the verified plan's;
 * without one there is no map, only what the staging proposes for the picture.
 */
export function StageShotPanel({ bundle, index, wide = false }: { bundle: StageBundle; index: number; wide?: boolean }) {
  const { t } = useLanguage();
  const [moment, setMoment] = useState<"start" | "end">("start");
  const staged = bundle.staged.shots[index];
  if (!staged) return null;
  const verified = verifiedShot(bundle, index);
  const grid = cn("grid items-start gap-x-6 gap-y-5", wide && "lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]");

  if (!verified) {
    const cast = bundle.staged.cast;
    return (
      <div className="space-y-5" data-testid={`stage-shot-${staged.shotId}`} data-verified="false">
        <div className={grid}>
          <section className="min-w-0 space-y-2.5">
            <StageHeading icon={MapIcon} title={t("rc3_stage_map_title")} />
            <StagePlanNote status={bundle.status === "ok" ? "missing" : bundle.status} retry={bundle.retry} />
          </section>
          <StageProposal bundle={bundle} shot={staged} wide={wide} />
        </div>
        <StageShotFindings bundle={bundle} shotId={staged.shotId} testId={`stage-findings-${staged.shotId}`} />
        {staged.performances.length > 0 && (
          <section className="min-w-0 space-y-2.5">
            <StageHeading icon={Frame} title={t("rc3_stage_feelings_title")} aside={<ProposedChip />} />
            <ul className="space-y-2.5">
              {staged.performances.map((performance) => (
                <li key={performance.id} className="rounded-xl border border-line bg-white/[0.02] px-3.5 py-3">
                  <span className="flex items-center gap-2.5 text-sm font-semibold text-ink">
                    <CastToken cast={cast} id={performance.id} name={bundle.names.name} />
                    {bundle.names.name(performance.id)}
                  </span>
                  <dl className="mt-2.5">
                    <PerformanceLine performance={performance} name={bundle.names.name} />
                  </dl>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    );
  }

  const { scene, shot, previous } = verified;
  const state = moment === "end" ? shot.end : shot.start;
  const changed = previous || moment === "end" ? scene.cast.filter((id) => actorDiff(moment === "end" ? shot.start.actors[id] : previous?.start.actors[id], state.actors[id]).length > 0) : [];
  // Anyone no drawing shows: their area is not known, or the plan's layout does not hold it.
  const drawn = new Set([...(bundle.model?.zones.map((z) => z.id) ?? []), ...shotSpaces(scene, shot).flatMap((space) => (space.kind === "elsewhere" && space.zone ? [space.zone] : []))]);
  const missing = scene.cast.filter((id) => state.actors[id]?.present && !drawn.has(state.actors[id].zone ?? ""));
  const same = !anyChange(shot) && scene.cast.every((id) => actorDiff(shot.start.actors[id], shot.end.actors[id]).length === 0) && Object.entries(shot.start.doors).every(([id, door]) => shot.end.doors[id] === door);
  return (
    <div className="space-y-5" data-testid={`stage-shot-${shot.shotId}`} data-verified="true" data-stale={bundle.stale || undefined}>
      <div className={grid}>
        <section className="min-w-0 space-y-2.5">
          <StageHeading
            icon={MapIcon}
            title={t("rc3_stage_map_title")}
            note={t("rc3_stage_map_verified")}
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
          <div className={cn(bundle.stale && "opacity-70 saturate-50")}>
            <StageRooms bundle={bundle} scene={scene} shot={shot} moment={moment} highlight={changed} testId={`stage-map-${shot.shotId}`} />
          </div>
          <StageLegend scene={scene} shot={shot} moment={moment} />
          <StageSpaceList bundle={bundle} scene={scene} shot={shot} moment={moment} testId={`stage-spaces-${shot.shotId}`} />
          <StageMapNote bundle={bundle} />
          {moment === "end" && same && <p className="text-xs text-ink-muted">{t("rc3_stage_same_end")}</p>}
          {missing.length > 0 && (
            <p className="text-xs text-status-draft" data-testid="stage-unplaced">
              {interpolate(t("rc3_stage_unplaced"), { names: missing.map((id) => bundle.names.name(id)).join(", ") })}
            </p>
          )}
        </section>
        <StageProposal bundle={bundle} shot={shot} wide={wide} />
      </div>
      <StageShotFindings bundle={bundle} shotId={staged.shotId} testId={`stage-findings-${shot.shotId}`} />
      <div className={cn("grid items-start gap-5", wide ? "md:grid-cols-2" : "min-[1400px]:grid-cols-2")}>
        <section className="min-w-0 space-y-2.5">
          <h6 className="text-sm font-semibold text-ink">{t("rc3_stage_cast_title")}</h6>
          <StageCast scene={scene} shot={shot} moment={moment} previous={previous} names={bundle.names} testId={`stage-cast-list-${shot.shotId}`} />
        </section>
        <section className="min-w-0 space-y-2.5">
          <h6 className="text-sm font-semibold text-ink">{t("rc3_stage_changes_title")}</h6>
          <StageChanges bundle={bundle} scene={scene} shot={shot} testId={`stage-changes-${shot.shotId}`} />
          <StageGaps bundle={bundle} scene={scene} shot={shot} />
        </section>
      </div>
    </div>
  );
}
