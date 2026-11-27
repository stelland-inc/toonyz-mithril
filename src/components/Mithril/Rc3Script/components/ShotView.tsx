"use client";

import { useState, type ReactNode } from "react";
import { AudioLines, Camera, ChevronLeft, ChevronRight, Eye, Frame, Map as MapIcon, PencilLine, Star, Wand2 } from "lucide-react";
import { IconButton, cn } from "@/ui";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import type { Rc3Direction, Rc3Shot } from "../../services/firestore/types";
import type { Stage } from "../hooks/useStage";
import type { useEditorDraft } from "../hooks/useEditorDraft";
import { isRc3ShotEdited, sheetImageUrl } from "../utils/direction";
import { adviceLabel, editorProblemLabel, readingShot, shotAdvice, shotIdTest, takePathLabel, withoutIds } from "../utils/directionReading";
import { sceneLabel, shotLabel } from "../utils/shotLabels";
import { angleWord, moveWord, sizeWord } from "../utils/stageWords";
import { DirectionEditErrors, DirectionOriginal, DirectionShotEditor, TEXT_FIELDS, type Rc3DirectionEditApi } from "./DirectionShotEditor";
import { StageShotFindings, StageShotPanel } from "./StageShotPanel";

/** A script beat as the shot view reads it. */
export interface ShotBeat {
  text: string;
  kind: string | null;
  actors: string[];
}

const IS_ID = /^[A-Z][A-Z0-9_]*(:[A-Z0-9_]+)?$/;

function Section({ icon: Icon, title, aside, children, testId }: { icon: typeof Camera; title: string; aside?: ReactNode; children: ReactNode; testId?: string }) {
  return (
    <section className="min-w-0 space-y-3" data-testid={testId}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h5 className="flex items-center gap-2 text-sm font-semibold text-ink">
          <Icon aria-hidden className="size-4 shrink-0 text-brand-strong" />
          {title}
        </h5>
        {aside}
      </div>
      {children}
    </section>
  );
}

/** A named line of direction: its label above, its words at reading size. */
function Line({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-medium text-ink-muted">{label}</dt>
      <dd className="mt-1 text-[15px] leading-[1.65] text-ink">{children}</dd>
    </div>
  );
}

/** One version's words beside the other's, only where they differ. */
function Compare({ before, after }: { before: string; after: string }) {
  const { t } = useLanguage();
  return (
    <div className="grid gap-3 md:grid-cols-2">
      <div className="min-w-0 rounded-lg border border-line bg-white/[0.02] px-3 py-2">
        <div className="text-xs text-ink-muted">{t("rc3_draft_before")}</div>
        <p className="mt-1 text-sm leading-relaxed text-ink-muted">{before || "—"}</p>
      </div>
      <div className="min-w-0 rounded-lg border border-brand-strong/30 bg-brand/[0.07] px-3 py-2">
        <div className="text-xs text-brand-strong">{t("rc3_draft_after")}</div>
        <p className="mt-1 text-sm leading-relaxed text-ink">{after || "—"}</p>
      </div>
    </div>
  );
}

/** What the second pass did to this shot: the problem it named, what it did, and the first version when asked for. */
function ShotEditorNotes({ direction, shot, draft, beatText }: { direction: Rc3Direction; shot: Rc3Shot; draft: ReturnType<typeof useEditorDraft>; beatText: (id: string) => string | undefined }) {
  const { t } = useLanguage();
  const pass = direction.editorPass;
  const notes = pass?.outcome === "edited" ? pass.review.filter((item) => item.shot_id === shot.shot_id) : [];
  const change = draft.comparison?.shots[shot.shot_id];
  const showDraft = draft.state === "ready" && change;
  if (notes.length === 0 && !showDraft) return null;
  const fieldLabel = (field: string) => {
    const known = TEXT_FIELDS.find((f) => f.field === field);
    if (known) return t(known.label);
    return t(field === "beats" ? "rc3_direction_shot_beats" : "rc3_direction_shot_acting");
  };
  const beats = (value: string) => value.split("|").filter(Boolean).map((id) => beatText(id) ?? id).join(" / ");
  return (
    <Section
      icon={Wand2}
      title={t("rc3_shot_editor_title")}
      testId={`shot-editor-${shot.shot_id}`}
      aside={
        draft.state === "idle" ? (
          <Button variant="outline" size="sm" onClick={draft.load}>
            {t("rc3_draft_compare")}
          </Button>
        ) : draft.state === "loading" ? (
          <span className="text-xs text-ink-muted">{t("rc3_draft_loading")}</span>
        ) : draft.state === "failed" ? (
          <span className="text-xs text-status-draft">{t("rc3_draft_failed")}</span>
        ) : null
      }
    >
      {notes.length > 0 && (
        <ul className="space-y-2">
          {notes.map((item, index) => (
            <li key={index} className="rounded-xl border border-brand-strong/20 bg-brand/[0.06] px-4 py-3 text-sm leading-relaxed">
              <p className="font-medium text-ink">{editorProblemLabel(t, item.problem)}</p>
              <p className="mt-1 text-ink-muted">{withoutIds(item.fix)}</p>
            </li>
          ))}
        </ul>
      )}
      {showDraft && change.kind === "same" && <p className="text-sm text-ink-muted">{t("rc3_draft_same")}</p>}
      {showDraft && change.kind === "added" && <p className="text-sm text-ink">{t("rc3_draft_added")}</p>}
      {showDraft && change.kind === "changed" && (
        <div className="space-y-3" data-testid={`shot-draft-${shot.shot_id}`}>
          {change.fields.map((field, index) => (
            <div key={`${field.field}-${index}`} className="space-y-1.5">
              <p className="text-xs font-medium text-ink-muted">{fieldLabel(field.field)}</p>
              <Compare before={field.field === "beats" ? beats(field.before) : field.before} after={field.field === "beats" ? beats(field.after) : field.after} />
            </div>
          ))}
        </div>
      )}
    </Section>
  );
}

export interface ShotViewProps {
  shot: Rc3Shot;
  direction: Rc3Direction;
  beats: Record<string, ShotBeat>;
  /** #1027 S3: the script beats this shot was written from have changed since. */
  beatsChanged: boolean;
  /** Null when the direction cannot be edited (#996 D1): the shot is read-only. */
  edit: Rc3DirectionEditApi | null;
  /** Not the open shot: kept mounted, not shown. */
  hidden?: boolean;
  /** The readable name of an entity id (story pack names, variants told apart). */
  nameOf: (id: string) => string;
  stage: Stage | null;
  draft: ReturnType<typeof useEditorDraft>;
  /** Its place among the shots, for the previous and next buttons. */
  position: { index: number; total: number; previous: string | null; next: string | null };
  onOpen: (shotId: string) => void;
  onOpenStaging: () => void;
}

/**
 * One shot, as a director reads it: why it exists, what the picture is, what the camera does and why, who performs what,
 * where everyone is, what it sounds like. Technical ids stay in tooltips and folded rows.
 */
export function ShotView({ shot, direction, beats, beatsChanged, edit, hidden = false, nameOf, stage, draft, position, onOpen, onOpenStaging }: ShotViewProps) {
  const { t } = useLanguage();
  const [editing, setEditing] = useState(false);
  const edited = isRc3ShotEdited(direction, shot.shot_id);
  const note = readingShot(direction, shot.shot_id);
  const advice = shotAdvice(direction, shot.shot_id);
  const staged = stage?.find(shot.shot_id) ?? null;
  const scene = staged ? null : (stage?.sceneOf(shot.shot_id) ?? null);
  const beatText = (id: string) => beats[id]?.text;
  // A sheet's name is sometimes the id itself; then the story's own name is shown instead.
  const readable = (value: string) => (IS_ID.test(value) ? nameOf(value.replace(/^[A-Z]+:/, "")) : value);
  const actorName = (ref: string) => {
    const source = Object.entries(direction.assetSources).find(([key]) => key === ref || key.endsWith(`:${ref}`))?.[1];
    return source?.name ? readable(source.name) : nameOf(ref);
  };
  const actingOf = (beatId: string) => shot.acting.filter((a) => a.beat_id === beatId);
  const loose = shot.acting.filter((a) => !shot.primary_beat_ids.includes(a.beat_id));
  const moments = (direction.reading?.must_land ?? []).filter((moment) => shot.primary_beat_ids.includes(moment.beat_id));
  const camera = staged ? [sizeWord(t, staged.shot.camera.size), angleWord(t, staged.shot.camera.angle), moveWord(t, staged.shot.camera.move)] : [];

  const acting = (items: typeof shot.acting, showActor: (ref: string) => boolean) =>
    items.map((item) => (
      <p key={`${item.actor_ref}-${item.beat_id}`} className="text-sm leading-relaxed text-ink-muted">
        {showActor(item.actor_ref) && (
          <span className="mr-2 font-medium text-brand-strong" title={item.actor_ref}>
            {actorName(item.actor_ref)}
          </span>
        )}
        <span>{item.instruction}</span>
      </p>
    ));

  return (
    <li className={cn("min-w-0", hidden && "hidden")} data-testid={`shot-${shot.shot_id}`}>
      <article className="overflow-clip rounded-2xl border border-line bg-surface-raised/40 shadow-card">
        <header className="space-y-3 border-b border-line px-4 py-4 sm:px-6 sm:py-5">
          <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
            <p className="min-w-0 text-sm text-ink-muted">
              <span className="font-semibold text-ink" title={shot.shot_id}>
                {shotLabel(t, shot.shot_id)}
              </span>
              <span aria-hidden className="mx-2 text-ink-subtle">
                /
              </span>
              <span title={shot.scene_id}>{sceneLabel(t, shot.scene_id)}</span>
              {edited && <span className="ml-2 rounded-md bg-brand/15 px-1.5 py-0.5 text-xs font-semibold text-brand-strong">{t("rc3_direction_edit_badge")}</span>}
            </p>
            <div className="flex items-center gap-2">
              {edit && !editing && edited && (
                <Button variant="outline" size="sm" onClick={() => edit.reset(shot.shot_id)} disabled={edit.pending}>
                  {t("rc3_direction_edit_reset_shot")}
                </Button>
              )}
              {edit && !editing && (
                <Button
                  variant="outline"
                  size="sm"
                  className="gap-1.5"
                  onClick={() => {
                    edit.clearError();
                    setEditing(true);
                  }}
                  disabled={edit.pending}
                >
                  <PencilLine aria-hidden className="size-3.5" />
                  {t("rc3_direction_edit_button")}
                </Button>
              )}
              <span className="ml-1 whitespace-nowrap text-xs tabular-nums text-ink-muted">
                {position.index + 1} / {position.total}
              </span>
              <IconButton label={t("rc3_stage_previous")} variant="secondary" size="icon-sm" disabled={!position.previous} onClick={() => position.previous && onOpen(position.previous)}>
                <ChevronLeft aria-hidden />
              </IconButton>
              <IconButton label={t("rc3_stage_next")} variant="secondary" size="icon-sm" disabled={!position.next} onClick={() => position.next && onOpen(position.next)}>
                <ChevronRight aria-hidden />
              </IconButton>
            </div>
          </div>
          <div>
            <p className="text-xs font-medium text-ink-muted">{t("rc3_direction_shot_purpose")}</p>
            <h4 className="mt-1 max-w-[44rem] text-balance text-lg font-semibold leading-snug text-ink">{shot.purpose}</h4>
          </div>
          {camera.length > 0 && (
            <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-ink-muted" data-testid={`shot-camera-${shot.shot_id}`}>
              <Camera aria-hidden className="size-4 text-brand-strong" />
              {camera.join(" · ")}
            </p>
          )}
        </header>

        <div className="space-y-7 px-4 py-5 sm:px-6 sm:py-6">
          {beatsChanged && (
            <div
              className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-status-draft/30 bg-status-draft/10 px-4 py-3 text-sm text-status-draft"
              data-testid={`beats-changed-${shot.shot_id}`}
            >
              <p>{t("rc3_direction_beats_changed")}</p>
              {edit && !editing && (
                <Button variant="outline" size="sm" onClick={() => edit.keep(shot.shot_id)} disabled={edit.pending} data-testid={`direction-keep-${shot.shot_id}`}>
                  {t("rc3_direction_keep")}
                </Button>
              )}
            </div>
          )}

          {advice.length > 0 && !editing && (
            // What the reading's checks found in this shot (a reaction no camera sees, lines too long for a clip, ...).
            <ul className="space-y-1.5 rounded-xl border border-status-draft/25 bg-status-draft/[0.08] px-4 py-3 text-sm leading-relaxed text-status-draft" data-testid={`shot-advice-${shot.shot_id}`}>
              {advice.map((item, index) => (
                <li key={`${item.code}-${index}`}>{adviceLabel(t, item, beatText, nameOf, shotIdTest(direction))}</li>
              ))}
            </ul>
          )}

          {moments.length > 0 && !editing && (
            <ul className="space-y-2.5" data-testid={`shot-moments-${shot.shot_id}`}>
              {moments.map((moment) => (
                <li key={moment.beat_id} className="rounded-xl border border-brand-strong/25 bg-brand/[0.07] px-4 py-3">
                  <p className="flex items-center gap-2 text-xs font-medium text-brand-strong">
                    <Star aria-hidden className="size-3.5" />
                    {t("rc3_shot_must_land")}
                  </p>
                  <p className="mt-1 text-[15px] leading-[1.6] text-ink">{moment.effect}</p>
                </li>
              ))}
            </ul>
          )}

          {edit && editing ? (
            <div className="space-y-6">
              <p className="rounded-xl border border-line bg-white/[0.02] px-4 py-3 text-sm leading-relaxed text-ink-muted">{t("rc3_direction_edit_intro")}</p>
              <DirectionShotEditor shot={shot} direction={direction} edit={edit} onClose={() => setEditing(false)} actorName={actorName} readableName={readable} />
            </div>
          ) : (
            <>
              <div className="grid items-start gap-x-8 gap-y-7 min-[1400px]:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
                <Section icon={Frame} title={t("rc3_shot_picture")}>
                  <dl className="space-y-4">
                    <Line label={t("rc3_direction_shot_composition")}>{shot.composition}</Line>
                    <Line label={t("rc3_direction_shot_focus")}>{shot.focus}</Line>
                  </dl>
                </Section>

                <Section icon={Camera} title={t("rc3_direction_shot_camera")}>
                  <dl className="space-y-4">
                    <Line label={t("rc3_shot_camera_move")}>{shot.camera_movement}</Line>
                  </dl>
                  {note && (
                    // Step 4 direction reading: the camera's one move, why, and whose faces it sees, written before the shot.
                    <div className="space-y-2 rounded-xl border border-brand-strong/20 bg-brand/[0.06] px-4 py-3" data-testid={`shot-reading-${shot.shot_id}`}>
                      <p className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm">
                        <span className="font-semibold text-brand-strong">{takePathLabel(t, note.take.path)}</span>
                        {note.take.faces_seen.length > 0 && (
                          <span className="inline-flex items-center gap-1.5 text-ink-muted">
                            <Eye aria-hidden className="size-3.5" />
                            {t("rc3_reading_faces")}: {note.take.faces_seen.map(actorName).join(", ")}
                          </span>
                        )}
                      </p>
                      <p className="text-xs font-medium text-ink-muted">{t("rc3_reading_camera_reason")}</p>
                      <p className="text-[15px] leading-[1.6] text-ink">{note.take.reason}</p>
                      {edited && <p className="text-xs text-ink-muted">{t("rc3_reading_written_before_edit")}</p>}
                    </div>
                  )}
                  <div className="flex items-start gap-2.5 border-t border-line pt-4">
                    <AudioLines aria-hidden className="mt-1 size-4 shrink-0 text-ink-muted" />
                    <dl>
                      <Line label={t("rc3_direction_shot_audio")}>{shot.audio_intent}</Line>
                    </dl>
                  </div>
                </Section>
              </div>

              <dl className="min-w-0">
                <dt className="text-xs font-medium text-ink-muted">{t("rc3_direction_shot_states")}</dt>
                <dd className="mt-1.5 grid gap-2 text-[15px] leading-[1.6] text-ink sm:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] sm:items-stretch">
                  <span className="rounded-xl border border-line bg-white/[0.02] px-4 py-3">{shot.entry_state}</span>
                  <span className="sr-only sm:not-sr-only sm:self-center sm:px-1 sm:text-ink-muted"> → </span>
                  <span className="rounded-xl border border-line bg-white/[0.02] px-4 py-3">{shot.exit_state}</span>
                </dd>
              </dl>

              <Section icon={Eye} title={t("rc3_shot_performance")} testId={`shot-performance-${shot.shot_id}`}>
                {shot.primary_beat_ids.length === 0 && loose.length === 0 ? (
                  <p className="text-sm text-ink-muted">—</p>
                ) : (
                  <ol className="space-y-3">
                    {shot.primary_beat_ids.map((beatId) => {
                      const beat = beats[beatId];
                      const speaks = beat?.kind === "dialogue";
                      return (
                        <li key={beatId} className="border-l-2 border-brand-strong/45 pl-4" title={beatId}>
                          {beat && beat.actors.length > 0 && (
                            <p className="text-xs font-medium text-ink-muted">
                              {beat.actors.map(actorName).join(", ")}
                              {speaks && <span> · {t("rc3_shot_line")}</span>}
                            </p>
                          )}
                          <p className={cn("text-[15px] leading-[1.65] text-ink", speaks && "font-medium")}>{beat?.text ?? ""}</p>
                          {actingOf(beatId).length > 0 && <div className="mt-1 space-y-1">{acting(actingOf(beatId), (ref) => !beat || beat.actors.length !== 1 || beat.actors[0] !== ref)}</div>}
                        </li>
                      );
                    })}
                    {loose.length > 0 && <li className="space-y-1 pl-4">{acting(loose, () => true)}</li>}
                  </ol>
                )}
              </Section>

              {staged && !hidden && (
                <Section
                  icon={MapIcon}
                  title={t("rc3_stage_title")}
                  testId={`shot-stage-${shot.shot_id}`}
                  aside={
                    <Button variant="outline" size="sm" onClick={onOpenStaging}>
                      {t("rc3_stage_open_scene")}
                    </Button>
                  }
                >
                  {stage?.stale && <p className="rounded-xl border border-status-draft/30 bg-status-draft/10 px-4 py-2.5 text-sm text-status-draft">{t("rc3_staging_stale")}</p>}
                  <StageShotPanel key={shot.shot_id} bundle={staged.bundle} index={staged.index} />
                </Section>
              )}
              {!staged && stage && (
                <div className="space-y-3">
                  <p className="rounded-xl border border-dashed border-line px-4 py-3 text-sm text-ink-muted" data-testid={`shot-unstaged-${shot.shot_id}`}>
                    {t("rc3_stage_shot_missing")}
                  </p>
                  {scene && !hidden && !stage.stale && <StageShotFindings bundle={scene} shotId={shot.shot_id} testId={`stage-findings-${shot.shot_id}`} />}
                </div>
              )}

              <ShotEditorNotes direction={direction} shot={shot} draft={draft} beatText={beatText} />

              <section className="space-y-2.5">
                <h5 className="text-xs font-medium text-ink-muted">{t("rc3_direction_shot_assets")}</h5>
                {shot.asset_ids.length === 0 ? (
                  <p className="text-sm text-ink-muted">{t("rc3_direction_shot_no_assets")}</p>
                ) : (
                  <ul className="flex flex-wrap gap-2.5">
                    {shot.asset_ids.map((assetId) => {
                      const source = direction.assetSources[assetId];
                      const url = sheetImageUrl(source?.imageRef);
                      return (
                        <li key={assetId} className="flex max-w-full items-center gap-2.5 rounded-xl border border-line bg-white/[0.02] py-1.5 pl-1.5 pr-3.5" title={assetId}>
                          <span className="flex size-10 shrink-0 overflow-hidden rounded-lg bg-black/40">
                            {url && (
                              // eslint-disable-next-line @next/next/no-img-element
                              <img src={url} alt="" loading="lazy" className="h-full w-full object-cover object-left-top" />
                            )}
                          </span>
                          <span className="min-w-0 text-sm text-ink">{readable(source?.name ?? assetId)}</span>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </section>
            </>
          )}

          {edited && <DirectionOriginal direction={direction} shotId={shot.shot_id} />}
          {edit && <DirectionEditErrors edit={edit} shotId={shot.shot_id} />}
        </div>
      </article>
    </li>
  );
}

/** The script's beats by id: their words, kind and people. */
export function shotBeats(script: unknown): Record<string, ShotBeat> {
  const out: Record<string, ShotBeat> = {};
  const scenes = Array.isArray((script as { scenes?: unknown })?.scenes) ? (script as { scenes: unknown[] }).scenes : [];
  for (const scene of scenes) {
    const beats = (scene as { beats?: unknown })?.beats;
    if (!Array.isArray(beats)) continue;
    for (const beat of beats as Array<{ beat_id?: unknown; text?: unknown; kind?: unknown; actor_refs?: unknown }>) {
      if (typeof beat?.beat_id !== "string" || typeof beat.text !== "string") continue;
      out[beat.beat_id] = {
        text: beat.text,
        kind: typeof beat.kind === "string" ? beat.kind : null,
        actors: Array.isArray(beat.actor_refs) ? beat.actor_refs.filter((a): a is string => typeof a === "string") : [],
      };
    }
  }
  return out;
}

