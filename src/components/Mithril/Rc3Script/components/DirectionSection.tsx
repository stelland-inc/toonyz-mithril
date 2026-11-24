"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { BadgeCheck, CheckCircle, Clapperboard, Cpu, ExternalLink, Loader2, PencilLine, Play, ShieldCheck } from "lucide-react";
import { cn } from "@/ui";
import { Disclosure, Panel, StatusDot, StatusPill, type StatusTone } from "@/features/studio/Workspace";
import { entityLabels, spellId, storyLabels } from "../utils/entityLabels";
import { sceneLabel, shotLabel } from "../utils/shotLabels";
import { variantWord } from "./variantWord";
import { Button } from "@/features/studio/StudioButton";
import { StagingPanel } from "./StagingPanel";
import { DirectionReadingPanel } from "./DirectionReadingPanel";
import {
  adviceLabel,
  approvalRefusalText,
  framingLabel,
  isV4Direction,
  readingShot,
  shotAdvice,
  shotIdTest,
  shotRuleLabel,
} from "../utils/directionReading";
import { StateSheetsPanel } from "./StateSheetsPanel";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import {
  isRc3DirectionApproved,
  isRc3DirectionApprovedEarlier,
  isRc3DirectionCurrent,
  isRc3DirectionSheetsCurrent,
  markRc3DirectionApproved,
  Rc3ApprovalError,
  rc3BeatsChanged,
  rc3DirectionSheetChanges,
  rc3MissingSheets,
  rc3UnlinkedBackgrounds,
  type Rc3SheetDocsLike,
  subscribeToRc3Directions,
  subscribeToRc3Storyboards,
} from "../../services/firestore/rc3Runs";
import { ApproveAnyway } from "./ApproveAnyway";
import type {
  Rc3Direction,
  Rc3DirectionStatus,
  Rc3Issue,
  Rc3Run,
  Rc3Shot,
  Rc3Storyboard,
} from "../../services/firestore/types";
import { useRc3DirectionEdit } from "../hooks/useRc3DirectionEdit";
import { useRc3SheetDocs } from "../hooks/useRc3SheetDocs";
import {
  DirectionEditErrors,
  DirectionEditLog,
  DirectionOriginal,
  DirectionShotEditor,
  type Rc3DirectionEditApi,
} from "./DirectionShotEditor";
import { useRc3AutoStart } from "../hooks/useRc3AutoStart";
import { rc3ApproveLabel, rc3HasCurrentStoryboard, rc3AutoStartErrorText } from "../utils/autoStart";
import { useRc3DirectionOrchestrator, type Rc3DirectionJobUpdate } from "../hooks/useRc3DirectionOrchestrator";
import { rc3CallUrl } from "../utils/brief";
import { StoryboardSection } from "./StoryboardSection";
import {
  beatTextById,
  isRc3DirectionEditable,
  isRc3ShotEdited,
  sheetChangeLabel,
  sheetDisplayNames,
  sheetImageUrl,
} from "../utils/direction";
import { ReviewContinue } from "./ReviewContinue";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import { fetchRc3PlaceNeeds, type Rc3PlaceNeeds, type Rc3Wall } from "@/lib/rc3/rc3Places";

const STATUS_KEYS: Record<Rc3DirectionStatus, TranslationKey> = {
  running: "rc3_direction_status_running",
  blocked: "rc3_direction_status_blocked",
  review: "rc3_direction_status_review",
  failed: "rc3_direction_status_failed",
  ready: "rc3_direction_status_ready",
};

const STATUS_TONES: Record<Rc3DirectionStatus, StatusTone> = {
  running: "running",
  blocked: "blocked",
  review: "blocked",
  failed: "failed",
  ready: "ready",
};

function IssueList({ title, issues }: { title: string; issues: Rc3Issue[] }) {
  if (issues.length === 0) return null;
  return (
    <section className="space-y-2">
      <h5 className="text-xs font-semibold uppercase tracking-[0.08em] text-status-draft">{title}</h5>
      <ul className="space-y-2 text-sm text-ink-muted">
        {issues.map((issue, index) => (
          <li key={`${issue.code}-${index}`} className="rounded-xl border border-status-draft/25 bg-status-draft/[0.07] px-3 py-2.5">
            <span className="font-mono text-xs font-semibold text-status-draft">{issue.code}</span>{" "}
            <span className="font-mono text-xs text-ink-subtle">{issue.path}</span>{" "}
            <span className="font-mono text-xs text-ink-subtle">{issue.repair_owner}</span>
            <div className="mt-1 leading-relaxed text-ink">{issue.message}</div>
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * Names the direction could not link, or did not use. `spell`: the values are ids, so the readable
 * name leads and the id follows, small (the PD can look it up in the glossary).
 */
function IdList({ title, ids, nameOf }: { title: string; ids: string[]; nameOf?: (id: string) => string }) {
  const spell = Boolean(nameOf);
  if (ids.length === 0) return null;
  return (
    <div className="space-y-1.5">
      <div className="text-xs font-medium text-ink-muted">{title}</div>
      <ul className="flex flex-wrap gap-1.5">
        {ids.map((id) => (
          <li
            key={id}
            title={id}
            className="inline-flex items-center gap-1.5 rounded-lg border border-status-draft/25 bg-status-draft/[0.08] px-2 py-1 text-xs text-status-draft"
          >
            {nameOf && <span aria-hidden data-text={nameOf(id)} className="font-medium before:content-[attr(data-text)]" />}
            <span className={spell ? "font-mono text-[10px] opacity-60" : undefined}>{id}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function ShotCard({
  shot,
  direction,
  beatTexts,
  edit,
  hidden = false,
  nameOf,
  beatsChanged,
}: {
  shot: Rc3Shot;
  direction: Rc3Direction;
  beatTexts: Record<string, string>;
  /** #1027 S3: the script beats this shot was written from have changed since. */
  beatsChanged: boolean;
  /** Null when the direction cannot be edited (#996 D1): the card is read-only. */
  edit: Rc3DirectionEditApi | null;
  /** Not the open shot: kept mounted, not shown. */
  hidden?: boolean;
  /** The readable name of an entity id (story pack names, variants told apart). */
  nameOf: (id: string) => string;
}) {
  const { t } = useLanguage();
  const [editing, setEditing] = useState(false);
  const edited = isRc3ShotEdited(direction, shot.shot_id);
  const note = readingShot(direction, shot.shot_id);
  const advice = shotAdvice(direction, shot.shot_id);
  const field = (labelKey: TranslationKey, value: string) => (
    <div className="rounded-2xl border border-line bg-white/[0.02] px-4 py-3">
      <dt className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t(labelKey)}</dt>
      <dd className="mt-1 text-sm leading-relaxed text-ink">{value}</dd>
    </div>
  );
  // A sheet's name is sometimes the id itself; then the story's own name is shown instead.
  const isId = (value: string) => /^[A-Z][A-Z0-9_]*(:[A-Z0-9_]+)?$/.test(value);
  const readable = (value: string) => (isId(value) ? nameOf(value.replace(/^[A-Z]+:/, "")) : value);
  const actorName = (ref: string) => {
    const source = Object.entries(direction.assetSources).find(([key]) => key === ref || key.endsWith(`:${ref}`))?.[1];
    return source?.name ? readable(source.name) : nameOf(ref);
  };

  return (
    <li
      className={cn("min-w-0 overflow-clip rounded-3xl border border-line bg-surface-raised/40 shadow-card", hidden && "hidden")}
      data-testid={`shot-${shot.shot_id}`}
    >
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-6 py-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h4 className="text-title-md font-semibold text-ink" title={shot.shot_id}>
              {shotLabel(t, shot.shot_id)}
            </h4>
            {edited && (
              <span className="rounded-full px-2 py-0.5 text-xs font-bold bg-brand/15 text-brand-strong">
                {t("rc3_direction_edit_badge")}
              </span>
            )}
          </div>
          <p className="mt-0.5 text-xs text-ink-subtle" title={shot.scene_id}>
            {t("rc3_direction_shot_scene")}: {sceneLabel(t, shot.scene_id)}
          </p>
        </div>
        {edit && !editing && (
          <div className="flex flex-wrap gap-2">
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
            {edited && (
              <Button variant="outline" size="sm" onClick={() => edit.reset(shot.shot_id)} disabled={edit.pending}>
                {t("rc3_direction_edit_reset_shot")}
              </Button>
            )}
          </div>
        )}
      </header>

      <div className="space-y-5 px-6 py-5">
        {beatsChanged && (
          <div
            className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3 text-sm text-status-draft"
            data-testid={`beats-changed-${shot.shot_id}`}
          >
            <p>{t("rc3_direction_beats_changed")}</p>
            {edit && !editing && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => edit.keep(shot.shot_id)}
                disabled={edit.pending}
                data-testid={`direction-keep-${shot.shot_id}`}
              >
                {t("rc3_direction_keep")}
              </Button>
            )}
          </div>
        )}
        <section>
          <h5 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_direction_shot_beats")}</h5>
          {shot.primary_beat_ids.length === 0 ? (
            <div className="text-sm text-ink-subtle">—</div>
          ) : (
            <ul className="space-y-2">
              {shot.primary_beat_ids.map((beatId) => (
                <li key={beatId} className="rounded-xl border-l-2 border-brand-strong/50 bg-white/[0.03] px-4 py-2.5 text-[15px] leading-relaxed text-ink">
                  <span className="mr-2 font-mono text-[10px] text-ink-subtle">{beatId}</span>
                  {beatTexts[beatId] ?? ""}
                </li>
              ))}
            </ul>
          )}
        </section>

        {edit && editing ? (
          <DirectionShotEditor shot={shot} direction={direction} edit={edit} onClose={() => setEditing(false)} actorName={actorName} readableName={readable} />
        ) : (
          <>
            {note && (
              // Step 4 direction reading: the framing and the reason the AI gave for it, written before the shot.
              <section className="space-y-1.5 rounded-2xl border border-brand-strong/20 bg-brand/[0.06] px-4 py-3" data-testid={`shot-reading-${shot.shot_id}`}>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_reading_framing")}</span>
                  <span className="rounded-full bg-brand/15 px-2 py-0.5 text-xs font-semibold text-brand-strong">{framingLabel(t, note.framing)}</span>
                </div>
                <p className="text-sm leading-relaxed text-ink">
                  <span className="font-medium">{t("rc3_reading_camera_reason")}: </span>
                  {note.camera_reason}
                </p>
                {edited && <p className="text-xs text-ink-subtle">{t("rc3_reading_written_before_edit")}</p>}
              </section>
            )}
            {advice.length > 0 && (
              // Step 4 fix F4/F1: what the reading's checks found in this shot (a cut-off text, a key moment not split).
              <ul className="space-y-1 rounded-2xl border border-status-draft/25 bg-status-draft/[0.08] px-4 py-2.5 text-xs text-status-draft" data-testid={`shot-advice-${shot.shot_id}`}>
                {advice.map((item, index) => (
                  <li key={`${item.code}-${index}`}>{adviceLabel(t, item, (id) => beatTexts[id], nameOf, shotIdTest(direction))}</li>
                ))}
              </ul>
            )}
            <dl className="grid gap-3 sm:grid-cols-2">
              {field("rc3_direction_shot_purpose", shot.purpose)}
              {field("rc3_direction_shot_states", `${shot.entry_state} → ${shot.exit_state}`)}
              {field("rc3_direction_shot_camera", shot.camera_movement)}
              {field("rc3_direction_shot_focus", shot.focus)}
              {field("rc3_direction_shot_composition", shot.composition)}
              {field("rc3_direction_shot_audio", shot.audio_intent)}
            </dl>

            {shot.acting.length > 0 && (
              <section>
                <h5 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_direction_shot_acting")}</h5>
                <ul className="space-y-2">
                  {shot.acting.map((acting) => (
                    <li key={`${acting.actor_ref}-${acting.beat_id}`} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 rounded-xl bg-white/[0.03] px-4 py-2.5">
                      <span className="text-sm font-semibold text-brand-strong" title={acting.actor_ref}>
                        {actorName(acting.actor_ref)}
                      </span>
                      <span className="min-w-0 flex-1 text-sm leading-relaxed text-ink">{acting.instruction}</span>
                      <span className="font-mono text-[10px] text-ink-subtle">{acting.beat_id}</span>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {note && note.reactions.length > 0 && (
              // Step 4 direction reading: listeners and onlookers, which the acting notes cannot hold.
              <section data-testid={`shot-reactions-${shot.shot_id}`}>
                <h5 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_reading_reactions")}</h5>
                <ul className="space-y-2">
                  {note.reactions.map((reaction) => (
                    <li key={reaction.actor_ref} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 rounded-xl bg-white/[0.03] px-4 py-2.5">
                      <span className="text-sm font-semibold text-brand-strong" title={reaction.actor_ref}>
                        {actorName(reaction.actor_ref)}
                      </span>
                      <span className="min-w-0 flex-1 text-sm leading-relaxed text-ink">{reaction.instruction}</span>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            <section>
              <h5 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_direction_shot_assets")}</h5>
              {shot.asset_ids.length === 0 ? (
                <div className="text-sm text-ink-subtle">{t("rc3_direction_shot_no_assets")}</div>
              ) : (
                <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
                  {shot.asset_ids.map((assetId) => {
                    const source = direction.assetSources[assetId];
                    const url = sheetImageUrl(source?.imageRef);
                    return (
                      <li key={assetId} className="overflow-hidden rounded-2xl border border-line bg-black/30" title={assetId}>
                        <div className="flex aspect-[4/3] items-center justify-center bg-black/40">
                          {url && (
                            // eslint-disable-next-line @next/next/no-img-element
                            <img src={url} alt={source?.name ?? assetId} loading="lazy" className="h-full w-full object-cover" />
                          )}
                        </div>
                        <div className="px-3 py-2 text-xs font-medium text-ink">{readable(source?.name ?? assetId)}</div>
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
    </li>
  );
}

function approvedAtLabel(direction: Rc3Direction): string {
  const at = direction.approval?.approvedAt;
  return at && typeof at.toDate === "function" ? at.toDate().toLocaleString() : "";
}

interface DirectionDetailProps {
  projectId: string;
  direction: Rc3Direction;
  run: Rc3Run;
  approver: { id: string; name: string } | null;
  /** Resolves `false` when nothing was saved (no approver or digest), so nothing is started. */
  onApprove: (direction: Rc3Direction, reason?: string) => Promise<boolean | void>;
  /** #1000: live prop and background docs; the direction is stale once a sheet it pinned changes. */
  sheetDocs: Rc3SheetDocsLike;
  /** #991 D5: false when a stepper step hosts this section alone, so it renders no child section. */
  nested?: boolean;
  /** Opens the Sheets step (B-3's plate note links there when given). */
  onGoToSheets?: () => void;
}

const WALL_KEYS: Record<Rc3Wall, TranslationKey> = {
  far: "rc3_place_wall_far",
  left: "rc3_place_wall_left",
  right: "rc3_place_wall_right",
  behind: "rc3_place_wall_behind",
};

/**
 * Owner decision B-3: before the direction is approved (keyframes are drawn right after the storyboard), which walls
 * the shots face and which still have no background picture. A wall without one is invented anew in every keyframe.
 * Read only; shown with place sets; quiet when the check cannot be read.
 */
function PlateNeeds({ projectId, run, direction, onGoToSheets }: {
  projectId: string;
  run: Rc3Run;
  direction: Rc3Direction;
  onGoToSheets?: () => void;
}) {
  const { t } = useLanguage();
  const config = useRc3Config();
  // Keyed by the direction and its version: an edited or another direction never shows the last one's walls.
  const key = `${projectId}/${run.id}/${direction.id}/${direction.directionDigest ?? ""}`;
  const [read, setRead] = useState<{ key: string; needs: Rc3PlaceNeeds[] } | null>(null);
  // Both statuses lead to approval, and keyframes are drawn right after it.
  const enabled =
    Boolean(config?.placeSets) && (direction.status === "ready" || direction.status === "review") && Boolean(direction.direction);

  useEffect(() => {
    if (!enabled) return;
    let live = true;
    fetchRc3PlaceNeeds(projectId, run.id, direction.id)
      .then((result) => live && setRead({ key, needs: result.backgrounds }))
      .catch(() => live && setRead(null));
    return () => {
      live = false;
    };
  }, [enabled, key, projectId, run.id, direction.id]);

  const needs = read?.key === key ? read.needs : null;
  if (!enabled || !needs || needs.length === 0) return null;
  const missing = needs.flatMap((bg) => bg.walls.filter((w) => !w.covered).map((w) => ({ bg, wall: w })));
  const unread = needs.filter((bg) => !bg.hasRecord);
  if (missing.length === 0 && unread.length === 0) {
    // Only when some wall is known: shots whose wall is not known keep the word match, which says nothing here.
    if (!needs.some((bg) => bg.walls.length > 0)) return null;
    return (
      <p className="text-xs text-ink-muted" data-testid="plate-needs-ok">
        {t("rc3_direction_plates_ok")}
      </p>
    );
  }
  return (
    <section className="space-y-2 rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3" data-testid="plate-needs">
      <h5 className="text-sm font-semibold text-status-draft">{t("rc3_direction_plates_title")}</h5>
      <ul className="space-y-1.5 text-sm text-ink">
        {missing.map(({ bg, wall }) => (
          <li key={`${bg.assetId}:${wall.wall}`} data-testid={`plate-needed-${bg.backgroundId}-${wall.wall}`}>
            {interpolate(t("rc3_direction_plates_missing"), {
              place: bg.name,
              wall: t(WALL_KEYS[wall.wall]),
              shots: wall.shots.map((id) => shotLabel(t, id)).join(", "),
            })}
          </li>
        ))}
        {unread.map((bg) => (
          <li key={`${bg.assetId}:record`} data-testid={`plate-record-missing-${bg.backgroundId}`}>
            {interpolate(t("rc3_direction_plates_no_record"), { place: bg.name })}
          </li>
        ))}
      </ul>
      {onGoToSheets && (
        <Button variant="outline" className="h-auto px-3 py-1 text-sm" onClick={onGoToSheets}>
          {t("rc3_direction_go_to_sheets")}
        </Button>
      )}
    </section>
  );
}

function DirectionDetail({ projectId, direction, run, approver, onApprove, sheetDocs, nested = true, onGoToSheets }: DirectionDetailProps) {
  const { t } = useLanguage();
  const [approving, setApproving] = useState(false);
  const [approveError, setApproveError] = useState<string | null>(null);
  // Step 4 fix B2: the codes behind a refusal, kept out of the sentence and shown only on hover (for support).
  const [approveErrorCodes, setApproveErrorCodes] = useState<string[]>([]);
  // Audit P0.3: the server asked for a reason to approve over check errors that allow it.
  const [needsReason, setNeedsReason] = useState(false);
  const [storyboards, setStoryboards] = useState<Rc3Storyboard[]>([]);
  const [confirmingReset, setConfirmingReset] = useState(false);
  // The shot open in the centre; the first one until the PD picks another.
  const [openShotId, setOpenShotId] = useState<string | null>(null);
  const { start: startAuto, error: autoError, clearError: clearAutoError } = useRc3AutoStart({ projectId });

  useEffect(() => {
    setStoryboards([]);
    return subscribeToRc3Storyboards(projectId, run.id, direction.id, setStoryboards);
  }, [projectId, run.id, direction.id]);

  const editApi = useRc3DirectionEdit({
    projectId,
    runId: run.id,
    directionId: direction.id,
    baseDigest: direction.directionDigest,
  });
  const editable = isRc3DirectionEditable(direction, run, storyboards, sheetDocs);

  const approved = isRc3DirectionApproved(direction);
  const approvedEarlier = isRc3DirectionApprovedEarlier(direction);
  // #995 D5: a direction made on an older script digest is stale: it can be read, not used.
  const scriptCurrent = isRc3DirectionCurrent(direction, run);
  // #1000 D10: the same treatment when a sheet the direction used was redrawn or re-described.
  const changedSheets = sheetDocs.loaded
    ? rc3DirectionSheetChanges(direction, sheetDocs.props, sheetDocs.backgrounds, { pinImage: sheetDocs.pinImage })
    : [];
  const current = scriptCurrent && changedSheets.length === 0;
  const canApprove = direction.status === "ready" && direction.direction !== null && !approved && current;
  const beatTexts = beatTextById(run.script);
  // Audit P2.2 (UX-13): names, never raw ids; a child and an adult stay apart.
  const entities = ((run.storyPack as { entities?: Array<{ entity_id: string; display_name?: string }> } | null)?.entities) ?? [];
  const labels = entityLabels(entities, (token) => variantWord(t, token));
  const nameOf = (id: string) => labels[id] ?? spellId(id);
  // #1027 S3: shots whose own beats changed since the direction was written (a note, not stale).
  const changedBeats = new Set(rc3BeatsChanged(direction, run.script));
  const approveLabel = rc3ApproveLabel("direction", {
    hasCurrentStoryboard: rc3HasCurrentStoryboard(storyboards, direction),
  });

  const handleApprove = async (reason?: string) => {
    setApproving(true);
    setApproveError(null);
    setApproveErrorCodes([]);
    clearAutoError();
    try {
      const saved = reason ? await onApprove(direction, reason) : await onApprove(direction);
      setNeedsReason(false);
      // The approval is saved; starting the storyboard is best effort and never undoes it (#1023 R2, R7).
      if (saved !== false) await startAuto("storyboard", { runId: run.id, directionId: direction.id });
    } catch (error) {
      console.error("Failed to approve RC3 direction:", error);
      if (error instanceof Rc3ApprovalError) {
        // S3-007 R-M1: the server checks the sheets too; its two refusals are said in the PD's language, by name.
        if (error.code === "sheets_changed") {
          // The server's list, else what this page found itself; with neither, the sentence without names.
          const sheets = sheetDisplayNames(
            error.sheets.length > 0 ? error.sheets : changedSheets,
            storyLabels(run.storyPack, (token) => variantWord(t, token))
          );
          setApproveError(sheets
            ? interpolate(t("rc3_direction_approve_sheets_changed"), { sheets })
            : t("rc3_direction_approve_sheets_changed_unnamed"));
        } else if (error.code === "sheets_unreadable") {
          setApproveError(t("rc3_direction_approve_sheets_unreadable"));
        } else {
          // Step 4 fix B2: the refusal in the PD's words (how many problems, what to do), not the server's sentence.
          setApproveError(approvalRefusalText(t, error.code, error.errors.length));
          setApproveErrorCodes(error.errors);
        }
        setNeedsReason(error.code === "override_reason_required");
      } else {
        setApproveError(t("rc3_direction_approve_failed"));
      }
    } finally {
      setApproving(false);
    }
  };

  const hasMissing = direction.missing.characters.length > 0 || direction.missing.locations.length > 0 ||
    (direction.missing.items ?? []).length > 0;

  const shots = direction.direction?.shots ?? [];
  const activeShotId = shots.some((shot) => shot.shot_id === openShotId) ? openShotId : (shots[0]?.shot_id ?? null);

  return (
    <div className="space-y-5">
      {/* Step 4 direction reading: the story overview and scene direction, above the shots (marked directions only). */}
      {direction.directionReading ? (
        <DirectionReadingPanel direction={direction} beatTexts={beatTexts} nameOf={nameOf} onOpenShot={setOpenShotId} />
      ) : null}
      <div
        className={cn(
          "grid items-start gap-5",
          direction.direction ? "xl:grid-cols-[minmax(0,1fr)_19rem]" : "lg:grid-cols-[minmax(0,1fr)_19rem]"
        )}
      >
        {/*
          The shot list and the open shot have a grid of their own. The list is sticky, and a sticky grid item is held by
          its grid container, not by its row: in one grid with the review column, which wraps below them under `xl`, the
          list slid down over the review results and the approval button.
        */}
        <div
          className={cn("grid min-w-0 items-start gap-5", direction.direction && "lg:grid-cols-[15rem_minmax(0,1fr)]")}
          data-testid="direction-shots-area"
        >
          {/* Shot list */}
          {direction.direction && (
            <nav
              aria-label={t("rc3_direction_shots")}
              className="max-h-[22rem] overflow-y-auto rounded-3xl border border-line bg-surface-raised/30 p-2 shadow-card lg:sticky lg:top-[var(--ws-sticky-top,0px)] lg:max-h-[calc(100vh-17rem)]"
            >
              <h3 className="flex items-center justify-between px-2 pb-2 pt-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-ink-subtle">
                {t("rc3_direction_shots")}
                <span className="font-label tracking-normal">{shots.length}</span>
              </h3>
              <ul className="space-y-1">
                {shots.map((shot) => {
                  const active = shot.shot_id === activeShotId;
                  return (
                    <li key={shot.shot_id}>
                      <button
                        type="button"
                        aria-pressed={active}
                        aria-label={shotLabel(t, shot.shot_id)}
                        title={shot.shot_id}
                        onClick={() => setOpenShotId(shot.shot_id)}
                        className={cn(
                          "group flex w-full items-start gap-2.5 rounded-2xl px-3 py-2.5 text-left outline-none transition-colors focus-visible:ring-2 focus-visible:ring-brand-strong/60",
                          active ? "bg-brand/15 ring-1 ring-inset ring-brand-strong/40" : "hover:bg-white/[0.05]"
                        )}
                      >
                        <Clapperboard aria-hidden className={cn("mt-0.5 size-4 shrink-0", active ? "text-brand-strong" : "text-ink-subtle")} />
                        {/* Drawn from attributes so each label stays a single text in the page. */}
                        <span aria-hidden className="min-w-0 flex-1">
                          <span
                            data-text={shotLabel(t, shot.shot_id)}
                            className={cn("block truncate text-small font-medium before:content-[attr(data-text)]", active ? "text-ink" : "text-ink-muted group-hover:text-ink")}
                          />
                          <span data-text={shot.purpose} className="mt-0.5 line-clamp-2 text-[12px] leading-snug text-ink-subtle before:content-[attr(data-text)]" />
                        </span>
                        {isRc3ShotEdited(direction, shot.shot_id) && <StatusDot tone="running" className="mt-1.5 animate-none" />}
                      </button>
                    </li>
                  );
                })}
              </ul>
            </nav>
          )}

          {/* The open shot */}
          <div className="min-w-0 space-y-4">
            {direction.direction ? (
              <>
                {editable && <p className="px-1 text-sm text-ink-muted">{t("rc3_direction_edit_intro")}</p>}
                {!editable && !approved && direction.status === "ready" && isV4Direction(direction) && (
                  // Step 4 fix B3: a v4 direction cannot be edited (the server refuses it), so there is no Edit; say why.
                  <p className="px-1 text-sm text-ink-muted" data-testid="direction-edit-locked-v4">
                    {t("rc3_direction_edit_locked_v4")}
                  </p>
                )}
                {editable && editApi.conflict && (
                  <div role="alert" className="rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3 text-sm text-status-draft">
                    {t("rc3_direction_edit_conflict")}
                  </div>
                )}
                <ul className="space-y-4">
                  {shots.map((shot) => (
                    <ShotCard
                      key={shot.shot_id}
                      shot={shot}
                      direction={direction}
                      beatTexts={beatTexts}
                      edit={editable ? editApi : null}
                      hidden={shot.shot_id !== activeShotId}
                      nameOf={nameOf}
                      beatsChanged={changedBeats.has(shot.shot_id)}
                    />
                  ))}
                </ul>
              </>
            ) : (
              <div className="flex min-h-[16rem] items-center justify-center rounded-3xl border border-dashed border-line-strong bg-white/[0.015]">
                {direction.status === "running" ? (
                  <Loader2 aria-hidden className="size-8 animate-spin text-brand-strong" />
                ) : (
                  <Clapperboard aria-hidden className="size-8 text-ink-subtle" />
                )}
              </div>
            )}
          </div>
        </div>

        {/* Review, decision, edits, technical details */}
        <aside className="min-w-0 space-y-4">
          <Panel title={t("rc3_ws_checks")} icon={ShieldCheck}>
            <div className="space-y-4">
              <div className="flex flex-wrap items-center gap-2">
                <StatusPill tone={STATUS_TONES[direction.status]}>{t(STATUS_KEYS[direction.status])}</StatusPill>
                {!scriptCurrent && (
                  <span className="rounded-full px-2.5 py-1 text-xs font-semibold bg-status-draft/15 text-status-draft">
                    {t("rc3_script_edit_direction_stale")}
                  </span>
                )}
                {changedSheets.length > 0 && (
                  <span role="status" className="rounded-full px-2.5 py-1 text-xs font-semibold bg-status-draft/15 text-status-draft">
                    {interpolate(t("rc3_direction_sheets_changed"), {
                      labels: changedSheets.map((id) => sheetChangeLabel(id, direction.assetSources)).join(", "),
                    })}
                  </span>
                )}
              </div>

              <PlateNeeds projectId={projectId} run={run} direction={direction} onGoToSheets={onGoToSheets} />

              {direction.error && (
                <div className="rounded-xl border border-status-failed/30 bg-status-failed/10 px-3 py-2.5 text-sm text-status-failed">
                  <span className="font-semibold">{t("rc3_script_error")}</span>
                  {direction.error.stage ? <span className="font-mono text-xs"> ({direction.error.stage})</span> : null}: {direction.error.message}
                </div>
              )}

              {direction.direction &&
                (direction.checkErrors.length > 0 ? (
                  <section className="space-y-2">
                    <h5 className="text-xs font-semibold uppercase tracking-[0.08em] text-status-failed">{t("rc3_direction_check_errors")}</h5>
                    <ul className="flex flex-wrap gap-1.5">
                      {direction.checkErrors.map((code) => {
                        // Step 4 direction reading: the shot rules in plain words, with the way out this direction
                        // has (edit it, or approve with a reason / run again when it cannot be edited); other codes
                        // as they are.
                        const plain = shotRuleLabel(t, code, editable ? "editable" : "locked");
                        return (
                          <li
                            key={code}
                            title={plain ? code : undefined}
                            className={cn(
                              "rounded-lg border border-status-failed/25 bg-status-failed/10 px-2 py-1 text-xs text-status-failed",
                              !plain && "font-mono"
                            )}
                          >
                            {plain ?? code}
                          </li>
                        );
                      })}
                    </ul>
                  </section>
                ) : (
                  <p className="flex items-center gap-2 text-sm font-medium text-status-completed">
                    <CheckCircle className="size-4 shrink-0" aria-hidden />
                    {t("rc3_direction_check_clean")}
                  </p>
                ))}
              {direction.direction && (direction.stateValidationSummary?.reviewScenes?.length ?? 0) > 0 && (
                // RC4 E4a (U-E4-2): the v4 scenes waiting for the owner's answer, answered in the staging view below.
                <p className="text-sm text-status-draft" data-testid="direction-review-count">
                  {interpolate(t("rc3_state_review_direction_count"), {
                    count: String(direction.stateValidationSummary?.reviewScenes.length ?? 0),
                  })}
                </p>
              )}

              <IssueList title={t("rc3_direction_issues")} issues={direction.issues} />
              <ReviewContinue
                kind="direction"
                status={direction.status}
                checkErrorCount={direction.checkErrors.length}
                hasResult={Boolean(direction.direction)}
                override={direction.reviewOverride}
                projectId={projectId}
                runId={run.id}
                directionId={direction.id}
                testId="direction-review"
              />
              {direction.framingWarnings && direction.framingWarnings.length > 0 && (
                <p className="rounded-xl border border-status-draft/25 bg-status-draft/[0.08] px-3 py-2.5 text-xs text-status-draft" data-testid="direction-framing-warning">
                  {interpolate(t("rc3_direction_framing_warning"), { shots: direction.framingWarnings.join(", ") })}
                </p>
              )}
              {direction.shotBudget && (direction.shotBudget.over || direction.shotBudget.under) && (
                <p className="rounded-xl border border-status-draft/25 bg-status-draft/[0.08] px-3 py-2.5 text-xs text-status-draft" data-testid="direction-shot-budget">
                  {interpolate(t(direction.shotBudget.over ? "rc3_direction_shot_budget_over" : "rc3_direction_shot_budget_under"), {
                    shots: direction.shotBudget.shots,
                    target: direction.shotBudget.targetSec,
                    low: direction.shotBudget.low,
                    high: direction.shotBudget.high,
                  })}
                </p>
              )}

              {hasMissing && (
                <section className="space-y-2">
                  <h5 className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-muted">{t("rc3_direction_missing")}</h5>
                  <IdList title={t("rc3_direction_missing_characters")} ids={direction.missing.characters} nameOf={nameOf} />
                  <IdList title={t("rc3_direction_missing_locations")} ids={direction.missing.locations} nameOf={nameOf} />
                  <IdList title={t("rc3_direction_missing_items")} ids={direction.missing.items ?? []} nameOf={nameOf} />
                </section>
              )}
              <IdList title={t("rc3_direction_unused")} ids={direction.unused.map((bg) => bg.name || bg.docId)} />
              <IdList title={t("rc3_direction_unlinked")} ids={direction.unlinked.map((bg) => bg.name || bg.docId)} />
            </div>
          </Panel>

          {direction.direction && (
            <Panel title={t("rc3_ws_approval")} icon={BadgeCheck}>
              <div className="space-y-3">
                {approvedEarlier && (
                  <span className="block text-sm font-medium text-status-draft">{t("rc3_direction_edit_approve_again")}</span>
                )}
                {approved && direction.approval ? (
                  <p className="flex items-start gap-2 text-sm font-medium text-status-completed">
                    <CheckCircle className="mt-0.5 size-4 shrink-0" aria-hidden />
                    <span>
                      {interpolate(t("rc3_direction_approved_by"), {
                        name: direction.approval.approvedBy.name,
                        time: approvedAtLabel(direction),
                      })}
                    </span>
                  </p>
                ) : (
                  canApprove && (
                    <Button className="h-11 w-full gap-2" onClick={() => handleApprove()} disabled={approving}>
                      {approving ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle className="h-4 w-4" />}
                      {t(approveLabel.key)}
                    </Button>
                  )
                )}
                {approveError && (
                  <p
                    role="alert"
                    className="text-sm text-status-failed"
                    title={approveErrorCodes.length > 0 ? approveErrorCodes.join(", ") : undefined}
                    data-testid="direction-approve-error"
                  >
                    {approveError}
                  </p>
                )}
                {needsReason && !approved && (
                  <ApproveAnyway testId="direction-approve-anyway" busy={approving} onApprove={(reason) => handleApprove(reason)} />
                )}
                {autoError && (
                  <span role="alert" className="block text-sm text-status-failed">
                    {rc3AutoStartErrorText(autoError, t, { stage: t("rc3_storyboard_step_title"), step: t("rc3_step_pick_storyboard") })}
                  </span>
                )}
                {direction.autoStart?.approvedBy && (
                  <p className="text-xs text-ink-muted">
                    {interpolate(t("rc3_auto_started_by"), { name: direction.autoStart.approvedBy.name })}
                  </p>
                )}
              </div>
            </Panel>
          )}

          {direction.direction && ((editable && direction.edited) || (direction.edits?.length ?? 0) > 0) && (
            <Panel title={t("rc3_direction_edits_title")} icon={PencilLine}>
              <div className="space-y-3">
                {editable && direction.edited && (
                  <div className="flex flex-wrap items-center gap-2">
                    {confirmingReset ? (
                      <>
                        <span className="text-sm text-ink-muted">{t("rc3_direction_edit_reset_all_confirm")}</span>
                        <Button
                          size="sm"
                          onClick={async () => {
                            const result = await editApi.reset();
                            if (result.success) setConfirmingReset(false);
                          }}
                          disabled={editApi.pending}
                        >
                          {t("rc3_direction_edit_reset_all_yes")}
                        </Button>
                        <Button variant="outline" size="sm" onClick={() => setConfirmingReset(false)}>
                          {t("rc3_direction_edit_cancel")}
                        </Button>
                      </>
                    ) : (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => {
                          editApi.clearError();
                          setConfirmingReset(true);
                        }}
                        disabled={editApi.pending}
                      >
                        {t("rc3_direction_edit_reset_all")}
                      </Button>
                    )}
                    <DirectionEditErrors edit={editApi} shotId={null} />
                  </div>
                )}
                {(direction.edits?.length ?? 0) > 0 && <DirectionEditLog edits={direction.edits ?? []} />}
              </div>
            </Panel>
          )}

          {(direction.calls.length > 0 || direction.model) && (
            <Disclosure title={t("rc3_script_calls")} icon={Cpu}>
              {direction.model && (
                <p className="border-b border-line px-5 py-3 text-xs text-ink-subtle">
                  {t("rc3_script_model")}: <span className="font-mono text-ink-muted">{direction.model.provider} / {direction.model.model}</span>
                </p>
              )}
              <ul className="divide-y divide-line text-sm text-ink-muted">
                {direction.calls.map((call) => {
                  const url = rc3CallUrl(call.s3Key);
                  return (
                    <li key={call.s3Key} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-3">
                      <span className="text-ink">{t("rc3_direction_call")}</span>
                      <span className="font-mono text-xs">{call.promptVersion}</span>
                      <span className="font-mono text-xs">{(call.latencyMs / 1000).toFixed(1)}s</span>
                      {call.usage && <span className="font-mono text-xs">{call.usage.totalTokens} tok</span>}
                      {call.status === "failed" && (
                        <span className="text-xs font-semibold text-status-failed">{t("rc3_script_call_failed")}</span>
                      )}
                      {url && (
                        <a href={url} target="_blank" rel="noreferrer" className="ml-auto inline-flex items-center gap-1 text-xs text-brand-strong underline-offset-4 hover:underline">
                          {t("rc3_script_call_open")}
                          <ExternalLink className="size-3" aria-hidden />
                        </a>
                      )}
                    </li>
                  );
                })}
              </ul>
            </Disclosure>
          )}
        </aside>
      </div>

      {/* Whole-direction tools: staging (sound, timeline) and the state sheets */}
      <StagingPanel direction={direction} projectId={projectId} run={run} />
      <StateSheetsPanel projectId={projectId} runId={run.id} direction={direction} />

      {nested && approved && current && <StoryboardSection projectId={projectId} run={run} direction={direction} approver={approver} />}
    </div>
  );
}

interface DirectionSectionProps {
  projectId: string;
  /** A run whose script the PD approved; the parent shows this section only then. */
  run: Rc3Run;
  /** The session user, written as the approver; null disables approving. */
  approver: { id: string; name: string } | null;
  /** #991 D5: false when a stepper step hosts this section alone, so it renders no child section. */
  nested?: boolean;
  /** Opens the Sheets step; the readiness block (#1025 R7) shows its link only when given. */
  onGoToSheets?: () => void;
}

/**
 * RC3 Direction (#981): runs 03 on an approved script, lists the directions of the run and
 * shows the selected one's shots with the sheets the server linked. The PD approves a `ready`
 * direction here; the approval is written by this page, never by the backend.
 */
export function DirectionSection({ projectId, run, approver, nested = true, onGoToSheets }: DirectionSectionProps) {
  const { t } = useLanguage();
  const [directions, setDirections] = useState<Rc3Direction[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [jobError, setJobError] = useState<string | null>(null);

  useEffect(() => {
    setDirections([]);
    setSelectedId(null);
    return subscribeToRc3Directions(projectId, run.id, setDirections);
  }, [projectId, run.id]);

  const handleJobUpdate = useCallback((update: Rc3DirectionJobUpdate) => {
    if (update.status === "failed" || update.status === "cancelled") {
      setJobError(update.error ?? update.status);
    }
  }, []);

  const { submitJob, cancelJob, pendingCompletedUpdates, clearPendingUpdates } = useRc3DirectionOrchestrator({
    projectId,
    runId: run.id,
    onJobUpdate: handleJobUpdate,
  });

  // Jobs that finished while this page was closed: apply once, then clear.
  useEffect(() => {
    if (pendingCompletedUpdates.length === 0) return;
    pendingCompletedUpdates.forEach(handleJobUpdate);
    clearPendingUpdates();
  }, [pendingCompletedUpdates, handleJobUpdate, clearPendingUpdates]);

  const sheetDocs = useRc3SheetDocs(projectId);

  // What an automatic start would wait for (#1025 R7): shown while no direction is on this script.
  const readiness = useMemo(() => {
    if (!sheetDocs.loaded || directions.some((direction) => isRc3DirectionCurrent(direction, run))) return null;
    // IA: an item the script names as an actor is not a missing character.
    const itemIds = Object.values(run.sourceItemRefs ?? {}).flat();
    const missing = rc3MissingSheets(run.script, sheetDocs.props, sheetDocs.backgrounds, itemIds);
    if (missing.characters.length === 0 && missing.locations.length === 0) return null;
    const unlinked = rc3UnlinkedBackgrounds(sheetDocs.backgrounds).map((bg) => bg.name || bg.id);
    return { ...missing, unlinked };
  }, [sheetDocs, directions, run]);

  const selected = directions.find((direction) => direction.id === selectedId) ?? directions[0] ?? null;
  const running = selected?.status === "running";
  const canRun = !submitting && !directions.some((direction) => direction.status === "running");

  const handleRun = async () => {
    setSubmitting(true);
    setSubmitError(null);
    setJobError(null);
    const response = await submitJob();
    setSubmitting(false);
    if (!response.success) {
      setSubmitError(response.error ?? "");
      return;
    }
    if (response.jobId) setSelectedId(response.jobId);
  };

  const handleApprove = async (direction: Rc3Direction, reason?: string) => {
    if (!approver || !direction.directionDigest) return false;
    if (reason) await markRc3DirectionApproved(projectId, run.id, direction.id, direction.directionDigest, approver, reason);
    else await markRc3DirectionApproved(projectId, run.id, direction.id, direction.directionDigest, approver);
    return true;
  };

  return (
    <section className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-3xl border border-line bg-surface-raised/30 px-5 py-3.5 shadow-card">
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          <h4 className="text-small font-semibold text-ink">{t("rc3_direction_title")}</h4>
          {directions.length > 0 && (
            <div role="group" aria-label={t("rc3_direction_list")} className="flex flex-wrap gap-1.5">
              {directions.map((direction, index) => {
                const active = direction.id === selected?.id;
                const tone = STATUS_TONES[direction.status];
                return (
                  <button
                    key={direction.id}
                    type="button"
                    aria-pressed={active}
                    onClick={() => setSelectedId(direction.id)}
                    className={cn(
                      "inline-flex h-8 items-center gap-1.5 rounded-full border px-3 font-mono text-xs outline-none transition-colors focus-visible:ring-2 focus-visible:ring-brand-strong/60",
                      active ? "border-transparent bg-brand text-white" : "border-line-strong bg-white/[0.03] text-ink-muted hover:text-ink"
                    )}
                  >
                    <StatusDot tone={tone} className={active ? "bg-white" : undefined} />
                    #{directions.length - index}
                    {!isRc3DirectionCurrent(direction, run) && (
                      <span className="ml-0.5 text-status-draft" title={t("rc3_script_edit_direction_stale")}>
                        ⚠
                      </span>
                    )}
                    {isRc3DirectionCurrent(direction, run) && !isRc3DirectionSheetsCurrent(direction, sheetDocs) && (
                      <span className="ml-0.5 text-status-draft" title={t("rc3_direction_sheets_changed_short")}>
                        ⚠
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {submitError && <span className="text-sm text-status-failed">{submitError}</span>}
          {jobError && (
            <span className="text-sm text-status-failed">
              {t("rc3_script_job_failed")}: {jobError}
            </span>
          )}
          {running && selected && (
            <Button variant="outline" onClick={() => cancelJob(selected.jobId)}>
              {t("rc3_direction_cancel")}
            </Button>
          )}
          <Button variant={directions.length === 0 ? "default" : "outline"} className="gap-2" onClick={handleRun} disabled={!canRun}>
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
            {submitting ? t("rc3_direction_running") : t("rc3_direction_run")}
          </Button>
        </div>
      </div>

      {readiness && (
        <section className="space-y-2 rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3">
          <h5 className="text-sm font-semibold text-status-draft">{t("rc3_direction_sheets_needed")}</h5>
          <IdList title={t("rc3_direction_missing_characters")} ids={readiness.characters} />
          <IdList title={t("rc3_direction_missing_locations")} ids={readiness.locations} />
          <IdList title={t("rc3_direction_link_backgrounds")} ids={readiness.unlinked} />
          {onGoToSheets && (
            <Button variant="outline" className="h-auto px-3 py-1 text-sm" onClick={onGoToSheets}>
              {t("rc3_direction_go_to_sheets")}
            </Button>
          )}
        </section>
      )}

      {directions.length === 0 ? (
        <div className="flex min-h-[14rem] flex-col items-center justify-center gap-3 rounded-3xl border border-dashed border-line-strong bg-white/[0.015] px-6 py-10 text-center">
          <span aria-hidden className="flex size-12 items-center justify-center rounded-2xl bg-brand/15 text-brand-strong [&_svg]:size-5">
            <Clapperboard />
          </span>
          <p className="max-w-sm text-sm text-ink-muted">{t("rc3_direction_none")}</p>
        </div>
      ) : (
        selected && (
          <DirectionDetail
            key={selected.id}
            projectId={projectId}
            direction={selected}
            run={run}
            approver={approver}
            onApprove={handleApprove}
            sheetDocs={sheetDocs}
            nested={nested}
            onGoToSheets={onGoToSheets}
          />
        )
      )}
    </section>
  );
}
