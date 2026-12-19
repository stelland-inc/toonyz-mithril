"use client";

import { useEffect, useState, type ReactNode } from "react";
import { ChevronRight, Clapperboard, Clock, Music, TriangleAlert } from "lucide-react";
import { Button, Collapse, Input, NativeSelect, StatusBadge, cn } from "@/ui";
import { Disclosure } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import {
  callRc3World,
  isRc3StoryTimelineEnabled,
  isRc3TimelineStateEnabled,
  RC3_TIMELINES,
  type Rc3EpisodeOrder,
  type Rc3Timeline,
  type Rc3TimelineAnchor,
} from "@/lib/rc3/rc3World";
import type {
  Rc3Direction,
  Rc3Run,
  Rc3SceneGraphEntry,
  Rc3SceneTimeline,
  Rc3SoundScene,
  Rc3StagingEvent,
} from "../../services/firestore/types";
import { StateReviewBlock, type StateReviewContext } from "./StateReviewBlock";
import { SceneStartLine } from "./SceneStartLine";
import { CheckLine } from "./CheckLine";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import { sceneStartMode } from "@/lib/rc3/sceneStart";
import { sceneLabel, shotLabel } from "../utils/shotLabels";
import { sceneOrder } from "../utils/stagePlan";
import { spellId } from "../utils/entityLabels";

/**
 * A scene's readable names, from its own entry and geography (characters, props, zones, openings). `labelOf`: the page's
 * own name for a story entity, which wins over the English one staging wrote.
 */
function sceneNames(entry: Rc3SceneGraphEntry | undefined, labelOf?: (id: string) => string | undefined): Map<string, string> {
  const scene = entry?.graph?.scene;
  const names = new Map<string, string>();
  for (const c of scene?.entry.characters ?? []) names.set(c.entity_id, labelOf?.(c.entity_id) || c.name || c.entity_id);
  for (const p of scene?.entry.props ?? []) names.set(p.prop_id, labelOf?.(p.prop_id) || p.description || p.prop_id);
  for (const z of scene?.geography.zones ?? []) names.set(z.zone_id, z.description || z.zone_id);
  for (const o of scene?.geography.openings ?? []) names.set(o.opening_id, o.description || o.opening_id);
  return names;
}

/** One plain line per event, with names from the scene's entry (spec S5). */
function eventLine(event: Rc3StagingEvent, name: (id: string | null) => string): string {
  const parts = [name(event.actor), event.verb.replace("_", " ")];
  if (event.target) parts.push(name(event.target));
  if (event.to) parts.push(`→ ${name(event.to)}`);
  if (event.outfit) parts.push(`(${event.outfit})`);
  return parts.join(" ");
}

/** Audio V7: a vocal cue's kind, as the PD reads it. */
const VOCAL_KIND_KEYS: Record<string, TranslationKey> = {
  gasp: "rc3_vocal_kind_gasp",
  pain: "rc3_vocal_kind_pain",
  grunt: "rc3_vocal_kind_grunt",
  sob: "rc3_vocal_kind_sob",
  laugh: "rc3_vocal_kind_laugh",
  breath: "rc3_vocal_kind_breath",
};

/** Batch 7: the scene's ambience, music cue and Foley cues. */
function SceneSound({ sceneId, sound, tension }: { sceneId: string; sound: Rc3SoundScene; tension?: number }) {
  const { t } = useLanguage();
  // Step 6 story audit: with the story's music on, the music follows the tension, not the face of the main person.
  const followsStory = useRc3Config()?.storyMusic && typeof tension === "number";
  const music = followsStory
    ? interpolate(t("rc3_staging_sound_music_story"), { n: tension })
    : sound.music
      ? sound.music.mood
      : t("rc3_staging_sound_no_music");
  const where = [sound.ambience.place, sound.ambience.time].filter(Boolean).join(", ");
  return (
    <div className="text-[12px] leading-relaxed text-ink-muted" data-testid={`staging-sound-${sceneId}`}>
      {interpolate(t("rc3_staging_sound"), { where, music })}
      {sound.foley.length > 0 && (
        <span>
          {" "}
          — {interpolate(t("rc3_staging_sound_foley"), { cues: sound.foley.map((f) => `${shotLabel(t, f.shot_id)} ${f.prompt}`).join("; ") })}
        </span>
      )}
      {(sound.vocal ?? []).length > 0 && (
        <span data-testid={`staging-vocal-${sceneId}`}>
          {" "}
          —{" "}
          {interpolate(t("rc3_staging_sound_vocal"), {
            cues: (sound.vocal ?? [])
              .map((v) => `${shotLabel(t, v.shot_id)} ${spellId(v.entity_id)} ${t(VOCAL_KIND_KEYS[v.kind] ?? "rc3_vocal_kind_gasp")}`)
              .join("; "),
          })}
        </span>
      )}
    </div>
  );
}

type LedgerConflicts = NonNullable<Rc3Direction["ledgerConflicts"]>;

/** W2: whether two checks found the same conflicts (by code, scene and fact). */
function sameConflicts(a: LedgerConflicts, b: LedgerConflicts): boolean {
  const key = (list: LedgerConflicts) =>
    list
      .map((c) => `${c.code}|${c.sceneId}|${c.entryId ?? ""}`)
      .sort()
      .join(",");
  return key(a) === key(b);
}

const TIMELINE_KEYS: Record<Rc3Timeline, TranslationKey> = {
  main: "rc3_timeline_main",
  flashback: "rc3_timeline_flashback",
  dream: "rc3_timeline_dream",
  imagined: "rc3_timeline_imagined",
  alternate: "rc3_timeline_alternate",
};

type Anchor = { start?: boolean; projectId?: string; sceneId?: string | null } | null;

/** W6: a flashback's "as of": unknown, before the series, or an episode and maybe a scene. */
function AnchorPicker({
  sceneId,
  anchor,
  episodes,
  onSave,
}: {
  sceneId: string;
  anchor: Anchor;
  episodes: { projectId: string; name: string; order: number | null }[];
  onSave: (anchor: Rc3TimelineAnchor | null) => Promise<void>;
}) {
  const { t } = useLanguage();
  const initial = anchor?.start ? "start" : anchor?.projectId ?? "";
  const [choice, setChoice] = useState(initial);
  const [scene, setScene] = useState(anchor?.sceneId ?? "");
  const [saving, setSaving] = useState(false);
  const label = anchor?.start
    ? t("rc3_timeline_as_of_start")
    : anchor?.projectId
      ? [episodes.find((e) => e.projectId === anchor.projectId)?.name ?? anchor.projectId, anchor.sceneId].filter(Boolean).join(" ")
      : t("rc3_timeline_as_of_unknown");
  const save = async () => {
    setSaving(true);
    try {
      await onSave(choice === "start" ? { start: true } : choice ? { projectId: choice, sceneId: scene.trim() || null } : null);
    } finally {
      setSaving(false);
    }
  };
  return (
    <span className="flex flex-wrap items-center gap-2" data-testid={`staging-as-of-${sceneId}`}>
      <span>{interpolate(t("rc3_timeline_as_of"), { asOf: label })}</span>
      <NativeSelect
        size="sm"
        value={choice}
        onChange={(event) => setChoice(event.target.value)}
        aria-label={t("rc3_timeline_as_of_pick")}
        data-testid={`staging-as-of-pick-${sceneId}`}
      >
        <option value="">{t("rc3_timeline_as_of_unknown")}</option>
        <option value="start">{t("rc3_timeline_as_of_start")}</option>
        {episodes.map((e) => (
          <option key={e.projectId} value={e.projectId}>
            {e.order ? `#${e.order} ` : ""}
            {e.name || e.projectId}
          </option>
        ))}
      </NativeSelect>
      {choice && choice !== "start" && (
        <Input
          value={scene}
          onChange={(event) => setScene(event.target.value)}
          placeholder={t("rc3_timeline_as_of_scene")}
          aria-label={t("rc3_timeline_as_of_scene")}
          wrapperClassName="w-36"
          className="h-9 rounded-lg px-3 text-small"
          data-testid={`staging-as-of-scene-${sceneId}`}
        />
      )}
      <Button
        variant="secondary"
        size="sm"
        disabled={saving}
        onClick={() => void save()}
        data-testid={`staging-as-of-save-${sceneId}`}
      >
        {t("rc3_timeline_as_of_save")}
      </Button>
    </span>
  );
}

/** W1: the scene's timeline, why, and the PD's override ("automatic" clears it). */
function SceneTimeline({
  sceneId,
  derived,
  override,
  onChange,
  anchor,
}: {
  sceneId: string;
  derived?: Rc3SceneTimeline;
  override: Rc3Timeline | null;
  onChange?: (timeline: Rc3Timeline | null) => Promise<void>;
  /** W6: the flashback's anchor and how to set it. */
  anchor?: ReactNode;
}) {
  const { t } = useLanguage();
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const label = (timeline: Rc3Timeline | undefined) => t(TIMELINE_KEYS[timeline ?? "main"] ?? "rc3_timeline_main");
  const effective = override ?? derived?.timeline ?? "main";
  const why = override
    ? t("rc3_timeline_why_pd")
    : derived?.source === "text"
      ? interpolate(t("rc3_timeline_why_text"), { cue: derived.cue ?? "" })
      : derived?.source === "transition"
        ? t("rc3_timeline_why_transition")
        : t("rc3_timeline_why_default");

  async function pick(value: string) {
    if (!onChange) return;
    setSaving(true);
    setFailed(false);
    try {
      await onChange(value ? (value as Rc3Timeline) : null);
    } catch {
      setFailed(true);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div
      className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl bg-white/[0.03] px-3 py-2 text-[12px] text-ink-muted"
      data-testid={`staging-timeline-${sceneId}`}
      data-timeline={effective}
    >
      <Clock aria-hidden className="size-3.5 shrink-0 text-ink-muted" />
      <span className="font-medium text-ink">{interpolate(t("rc3_timeline_label"), { timeline: label(effective) })}</span>
      <span className="text-ink-muted">({why})</span>
      {onChange && (
        <NativeSelect
          size="sm"
          value={override ?? ""}
          disabled={saving}
          onChange={(event) => void pick(event.target.value)}
          aria-label={t("rc3_timeline_pick")}
          data-testid={`staging-timeline-pick-${sceneId}`}
        >
          <option value="">{interpolate(t("rc3_timeline_auto"), { timeline: label(derived?.timeline) })}</option>
          {RC3_TIMELINES.map((timeline) => (
            <option key={timeline} value={timeline}>
              {label(timeline)}
            </option>
          ))}
        </NativeSelect>
      )}
      {effective === "flashback" && anchor}
      {failed && (
        <span className="text-status-failed" data-testid={`staging-timeline-error-${sceneId}`}>
          {t("rc3_timeline_save_failed")}
        </span>
      )}
    </div>
  );
}

function SceneStaging({
  sceneId,
  entry,
  sound,
  tension,
  timeline,
  review,
  shots = true,
  labelOf,
}: {
  sceneId: string;
  entry: Rc3SceneGraphEntry;
  /** 1 (calm) to 5: the approved direction's tension for this scene. */
  tension?: number;
  /** False where the staging board above already shows the scene shot by shot. */
  shots?: boolean;
  labelOf?: (id: string) => string | undefined;
  sound?: Rc3SoundScene;
  timeline?: ReactNode;
  /** RC4 E4a: the direction as loaded, for answers; without it a v4 scene's review is shown read-only. */
  review?: StateReviewContext;
}) {
  const { t } = useLanguage();
  const scene = entry.graph?.scene;
  const names = sceneNames(entry, labelOf);
  const name = (id: string | null | undefined) => (id ? names.get(id) ?? id : "");
  const startMode = sceneStartMode(entry);

  return (
    <div className="space-y-3 rounded-2xl border border-line bg-white/[0.02] p-4" data-testid={`staging-scene-${sceneId}`}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <span className="rounded-md bg-brand/15 px-2 py-0.5 text-[13px] font-semibold text-brand-strong" title={sceneId}>
          {sceneLabel(t, sceneId)}
        </span>
        {scene && shots && (
          <span className="min-w-0 text-small text-ink-muted">
            {[scene.look.time_of_day, scene.look.light].filter(Boolean).join(", ")}
            {scene.geography.zones.length > 0 && ` · ${scene.geography.zones.map((z) => z.description).join(" / ")}`}
          </span>
        )}
        {entry.repaired && (
          <span className="rounded-full border border-line-strong bg-white/[0.04] px-2.5 py-0.5 text-[11px] font-medium text-ink-muted">
            {t("rc3_staging_repaired")}
          </span>
        )}
      </div>
      {startMode && shots && (
        // RC4 U-E4-8 (T-2): how the scene starts, right under its header and above the storyline line.
        <SceneStartLine sceneId={sceneId} mode={startMode} />
      )}
      {timeline}
      {sound && (
        <div className="flex items-start gap-2">
          <Music aria-hidden className="mt-0.5 size-3.5 shrink-0 text-ink-muted" />
          <SceneSound sceneId={sceneId} sound={sound} tension={tension} />
        </div>
      )}
      {entry.error && (
        <p
          className="rounded-xl border border-status-failed/30 bg-status-failed/10 px-3 py-2 text-[12px] text-status-failed"
          data-testid={`staging-error-${sceneId}`}
        >
          {interpolate(t("rc3_staging_failed"), { error: entry.error })}
        </p>
      )}
      {entry.stateValidation && (
        // RC4 E4a (C-2): a v4 scene, the engine's review of it; a v1 scene renders exactly as before.
        <StateReviewBlock sceneId={sceneId} validation={entry.stateValidation} name={name} context={review} />
      )}
      {entry.violations.length > 0 &&
        (entry.stateValidation ? (
          // CL-2: a v4 scene's review block above already says this in plain words; the findings behind it fold.
          <SceneCheckNotes sceneId={sceneId} count={entry.violations.length}>
            <SceneChecks violations={entry.violations} />
          </SceneCheckNotes>
        ) : (
          <div className="space-y-1.5" data-testid={`staging-checks-${sceneId}`}>
            <div className="text-xs font-semibold text-ink-muted">{t("rc3_staging_continuity")}</div>
            <SceneChecks violations={entry.violations} />
          </div>
        ))}
      {scene && shots && (
        <ul className="-mx-2 space-y-0.5 text-[12px] leading-relaxed text-ink">
          {scene.shots.map((shot) => (
            <li
              key={shot.shot_id}
              className="rounded-xl px-3 py-2 transition-colors duration-200 hover:bg-white/[0.03]"
              data-testid={`staging-shot-${shot.shot_id}`}
            >
              <span className="font-mono font-semibold">{shot.shot_id}</span>{" "}
              {shot.transition_in && (
                <span
                  className="rounded-md bg-white/[0.05] px-1.5 py-0.5 font-mono text-[11px] text-ink-muted"
                  title={shot.transition_in.reason}
                  data-testid={`staging-transition-${shot.shot_id}`}
                >
                  {shot.transition_in.kind.replace(/_/g, " ")}
                </span>
              )}{" "}
              <span className="font-mono text-ink-muted">
                {shot.camera.size} · {shot.camera.angle} · {shot.camera.move}
              </span>{" "}
              — {t("rc3_staging_in_frame")}:{" "}
              {shot.in_frame.length > 0
                ? shot.in_frame.map((f) => `${name(f.entity_id)} (${f.screen})`).join(", ")
                : t("rc3_staging_nobody")}
              {shot.events.length > 0 && (
                <>
                  {" "}— {t("rc3_staging_changes")}: {shot.events.map((e) => eventLine(e, name)).join("; ")}
                </>
              )}
              {shot.performances && shot.performances.length > 0 && (
                <ul className="mt-1 space-y-0.5 border-l border-line pl-3 text-ink-muted" data-testid={`staging-perf-${shot.shot_id}`}>
                  {shot.performances.map((p) => (
                    <li key={p.entity_id}>
                      {name(p.entity_id)}:{" "}
                      <span className="font-mono">
                        {p.start_nuance === p.end_nuance ? p.end_nuance : `${p.start_nuance} → ${p.end_nuance}`} ({p.intensity})
                      </span>
                      {p.intent ? ` — ${p.intent}` : ""}
                      {p.reacts_to ? ` [${t("rc3_staging_reacts_to")} ${p.reacts_to}]` : ""}
                      {p.line && (
                        <span data-testid={`staging-line-${shot.shot_id}-${p.entity_id}`}>
                          {" "}
                          {interpolate(t("rc3_staging_line"), {
                            to: p.line.addressee === "all" || p.line.addressee === "self" ? p.line.addressee : name(p.line.addressee),
                            pace: p.line.pace,
                            loudness: p.line.loudness,
                          })}
                          {p.line.conceal ? ` ${interpolate(t("rc3_staging_line_conceal"), { nuance: p.line.conceal })}` : ""}
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/**
 * Batch 3 (spec S5): each scene's staging, its continuity checks, and whether it still matches
 * the direction. Nothing renders when the direction has no scene graphs.
 */
export function StagingPanel({
  direction,
  projectId,
  run,
  sceneId: only,
  labelOf,
}: {
  direction: Rc3Direction;
  /** W1: with both, the PD can override each scene's timeline. */
  projectId?: string;
  run?: Rc3Run;
  /** Only this scene's record (sound, timeline, review, checks): the staging board above shows its shots. */
  sceneId?: string;
  /** The page's own name of a story entity. */
  labelOf?: (id: string) => string | undefined;
}) {
  const { t } = useLanguage();
  // W1: overrides saved here show before the run doc's update arrives.
  const [picked, setPicked] = useState<Record<string, Rc3Timeline | null>>({});
  // W6: anchors saved here, and the series' episodes to anchor a flashback to.
  const [anchors, setAnchors] = useState<Record<string, Anchor>>({});
  const [episodes, setEpisodes] = useState<{ projectId: string; name: string; order: number | null }[]>([]);
  const anchoring = isRc3TimelineStateEnabled() && Boolean(projectId && run);
  useEffect(() => {
    if (!anchoring || !projectId) return;
    let cancelled = false;
    callRc3World<Rc3EpisodeOrder>("episodes", { projectId })
      .then((view) => {
        if (!cancelled) setEpisodes(view.episodes);
      })
      .catch(() => {
        if (!cancelled) setEpisodes([]);
      });
    return () => {
      cancelled = true;
    };
  }, [anchoring, projectId]);
  const graphs = direction.sceneGraphs;
  if (!graphs || Object.keys(graphs).length === 0) return null;
  const stale = direction.sceneGraphDigest !== direction.directionDigest;
  // CL-4: a check's character or object by its readable name in that scene; an ID with no name is left out.
  const nameIn = (sceneId: string, id: string | null | undefined): string | null => {
    const found = id ? sceneNames(graphs[sceneId], labelOf).get(id) : undefined;
    return found && found !== id ? found : null;
  };
  // RC4 E4a: answers need the direction as loaded; a staging that no longer matches it is shown, never answered.
  const reviewContext: StateReviewContext | undefined =
    projectId && direction.directionDigest && !stale
      ? { projectId, runId: direction.runId, directionId: direction.id, directionDigest: direction.directionDigest }
      : undefined;
  const summary = stale ? undefined : direction.stateValidationSummary;
  const reviewCount = summary?.reviewScenes?.length ?? 0;
  const staleCount = summary?.staleAnswers?.length ?? 0;
  const timelines = isRc3StoryTimelineEnabled() && !stale;
  const overrideOf = (sceneId: string): Rc3Timeline | null =>
    sceneId in picked ? picked[sceneId] : run?.sceneTimelineOverrides?.[sceneId] ?? null;
  const changeFor = (sceneId: string) =>
    projectId && run
      ? async (timeline: Rc3Timeline | null) => {
          await callRc3World("timeline", { projectId, runId: run.id, sceneId, timeline });
          setPicked((prev) => ({ ...prev, [sceneId]: timeline }));
        }
      : undefined;
  const anchorOf = (sceneId: string): Anchor =>
    sceneId in anchors ? anchors[sceneId] : run?.sceneTimelineAnchors?.[sceneId] ?? null;
  const anchorFor = (sceneId: string) =>
    anchoring && projectId && run ? (
      <AnchorPicker
        sceneId={sceneId}
        anchor={anchorOf(sceneId)}
        episodes={episodes}
        onSave={async (anchor) => {
          await callRc3World("timeline", {
            projectId,
            runId: run.id,
            sceneId,
            timeline: "flashback",
            asOf: anchor ?? {},
          });
          setPicked((prev) => ({ ...prev, [sceneId]: "flashback" }));
          setAnchors((prev) => ({ ...prev, [sceneId]: anchor }));
        }}
      />
    ) : undefined;
  const shown = sceneOrder(direction, run?.script).filter((id) => !only || id === only);
  // A scene's record opens by itself when something in it waits for an answer or a look.
  const asks = !only || stale || shown.some((id) => (graphs[id]?.violations.length ?? 0) > 0 || Boolean(graphs[id]?.error) || (graphs[id]?.stateValidation?.reviewItems ?? []).some((item) => item.open));
  return (
    <div data-testid="direction-staging">
      <Disclosure key={only ?? "all"} defaultOpen={asks} title={t(only ? "rc3_stage_record" : "rc3_staging_title")} icon={Clapperboard} className={only ? "rounded-2xl" : undefined} bodyClassName="space-y-4 p-4 sm:p-5">
        {stale && (
          <p
            className="rounded-xl border border-status-draft/30 bg-status-draft/10 px-3.5 py-2.5 text-small text-status-draft"
            data-testid="direction-staging-stale"
          >
            {t("rc3_staging_stale")}
          </p>
        )}
        {(reviewCount > 0 || staleCount > 0) && (
          // RC4 E4a (U-E4-2): the v4 scenes that wait for the owner's answer, and answers a change made stale.
          <div
            className="flex flex-wrap items-center gap-2 rounded-2xl border border-line bg-surface-raised/60 px-4 py-3"
            data-testid="staging-review-summary"
          >
            {reviewCount > 0 && (
              <StatusBadge status="draft">{interpolate(t("rc3_state_review_summary"), { count: String(reviewCount) })}</StatusBadge>
            )}
            {staleCount > 0 && (
              <StatusBadge status="info">
                {interpolate(t("rc3_state_review_summary_stale"), { count: String(staleCount) })}
              </StatusBadge>
            )}
          </div>
        )}
        {!stale && direction.ledgerConflicts && direction.ledgerConflicts.length > 0 && (
          // Batch 16: what the earlier episodes' approved facts say, against this staging.
          <CheckList testId="staging-ledger-conflicts" title={t("rc3_staging_ledger_conflicts")}>
            {direction.ledgerConflicts.map((c, i) => (
              <CheckLine
                key={`${c.code}-${c.entryId ?? ""}-${i}`}
                code={c.code}
                level={c.level}
                sceneId={c.sceneId}
                message={c.message}
              />
            ))}
          </CheckList>
        )}
        {!stale && direction.relationshipChecks && direction.relationshipChecks.length > 0 && (
          // W8: lines that call someone by a kinship word their relationship rules out.
          <CheckList testId="staging-relationship-checks" title={t("rc3_staging_relationship_checks")}>
            {direction.relationshipChecks.map((c, i) => (
              <CheckLine
                key={`${c.code}-${c.shotId ?? c.sceneId}-${i}`}
                code={c.code}
                level={c.level}
                sceneId={c.sceneId}
                shotId={c.shotId}
                name={nameIn(c.sceneId, c.entityId)}
                message={c.message}
              />
            ))}
          </CheckList>
        )}
        {!stale && direction.abilityChecks && direction.abilityChecks.length > 0 && (
          // W7: abilities used while unavailable, or not among the character's approved ones.
          <CheckList testId="staging-ability-checks" title={t("rc3_staging_ability_checks")}>
            {direction.abilityChecks.map((c, i) => (
              <CheckLine
                key={`${c.code}-${c.shotId ?? c.sceneId}-${i}`}
                code={c.code}
                level={c.level}
                sceneId={c.sceneId}
                shotId={c.shotId}
                name={nameIn(c.sceneId, c.entityId)}
                message={c.message}
              />
            ))}
          </CheckList>
        )}
        {!stale && direction.timelineChecks && direction.timelineChecks.length > 0 && (
          // W6: flashbacks with no anchor, and present-day variants inside them.
          <CheckList testId="staging-timeline-checks" title={t("rc3_staging_timeline_checks")}>
            {direction.timelineChecks.map((c, i) => (
              <CheckLine
                key={`${c.code}-${c.sceneId}-${i}`}
                code={c.code}
                level={c.level}
                sceneId={c.sceneId}
                name={nameIn(c.sceneId, c.entityId)}
                message={c.message}
              />
            ))}
          </CheckList>
        )}
        {!stale && direction.worldChecks && direction.worldChecks.length > 0 && (
          // W5: continuity on every scene against the lasting state, the script and the lines.
          <CheckList testId="staging-world-checks" title={t("rc3_staging_world_checks")}>
            {direction.worldChecks.map((c, i) => (
              <CheckLine
                key={`${c.code}-${c.sceneId}-${c.shotId ?? ""}-${i}`}
                code={c.code}
                level={c.level}
                sceneId={c.sceneId}
                shotId={c.shotId}
                name={nameIn(c.sceneId, c.entityId)}
                message={c.message}
              />
            ))}
          </CheckList>
        )}
        {!stale &&
          direction.ledgerConflictsShadow &&
          !sameConflicts(direction.ledgerConflicts ?? [], direction.ledgerConflictsShadow) && (
            // W2 shadow mode: what the check finds by series identity, for comparison only.
            <CheckList testId="staging-ledger-shadow" title={t("rc3_staging_ledger_shadow")} tone="neutral">
              {direction.ledgerConflictsShadow.length === 0 && <li>{t("rc3_staging_ledger_shadow_none")}</li>}
              {direction.ledgerConflictsShadow.map((c, i) => (
                <CheckLine
                  key={`${c.code}-${c.entryId ?? ""}-${i}`}
                  code={c.code}
                  sceneId={c.sceneId}
                  message={c.message}
                />
              ))}
            </CheckList>
          )}
        <div className="space-y-3">
          {shown.map((sceneId) => (
            <SceneStaging
              key={sceneId}
              sceneId={sceneId}
              entry={graphs[sceneId]}
              shots={!only}
              labelOf={labelOf}
              sound={stale ? undefined : direction.soundPlan?.scenes.find((s) => s.scene_id === sceneId)}
              tension={direction.reading?.scenes?.find((s) => s.scene_id === sceneId)?.tension}
              review={reviewContext}
              timeline={
                timelines && (direction.sceneTimelines?.[sceneId] || overrideOf(sceneId)) ? (
                  <SceneTimeline
                    sceneId={sceneId}
                    derived={direction.sceneTimelines?.[sceneId]}
                    override={overrideOf(sceneId)}
                    onChange={changeFor(sceneId)}
                    anchor={anchorFor(sceneId)}
                  />
                ) : undefined
              }
            />
          ))}
        </div>
      </Disclosure>
    </div>
  );
}

/** A scene's own check findings in plain words (CL-3), red for an error and amber for a warning, each with its word (CL-7). */
function SceneChecks({ violations }: { violations: Rc3SceneGraphEntry["violations"] }) {
  return (
    <ul className="space-y-1.5 text-[12px]">
      {violations.map((v, i) => (
        <CheckLine
          key={`${v.code}-${v.shot_id ?? ""}-${i}`}
          code={v.code}
          level={v.level}
          showSeverity
          shotId={v.shot_id}
          message={v.message}
          className={v.level === "error" ? "text-status-failed" : "text-status-draft"}
        />
      ))}
    </ul>
  );
}

/** CL-2: on a v4 scene, the findings behind the review block, folded to one closed line. */
function SceneCheckNotes({ sceneId, count, children }: { sceneId: string; count: number; children: ReactNode }) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  return (
    <div className="space-y-1.5" data-testid={`staging-check-notes-${sceneId}`}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="inline-flex items-center gap-1 rounded-md text-small text-ink-muted transition-colors duration-200 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/70"
      >
        <ChevronRight aria-hidden className={cn("size-3.5 transition-transform duration-200 ease-out-expo", open && "rotate-90")} />
        {interpolate(t("rc3_staging_check_notes"), { count: String(count) })}
      </button>
      <Collapse open={open} unmountOnExit>
        <div className="pl-4">{children}</div>
      </Collapse>
    </div>
  );
}

/** A titled list of findings to look at (warn-only): amber, or quiet for comparison-only lists. */
function CheckList({
  testId,
  title,
  tone = "warn",
  children,
}: {
  testId: string;
  title: string;
  tone?: "warn" | "neutral";
  children: ReactNode;
}) {
  const warn = tone === "warn";
  return (
    <div
      className={
        warn
          ? "space-y-1.5 rounded-xl border border-status-draft/30 bg-status-draft/[0.06] px-3.5 py-3"
          : "space-y-1.5 rounded-xl border border-line bg-white/[0.02] px-3.5 py-3"
      }
      data-testid={testId}
    >
      <div className="flex items-center gap-2 text-small font-semibold text-ink">
        {warn && <TriangleAlert aria-hidden className="size-3.5 shrink-0 text-status-draft" />}
        {title}
      </div>
      <ul className={warn ? "space-y-1 text-[12px] text-status-draft" : "space-y-1 text-[12px] text-ink-muted"}>{children}</ul>
    </div>
  );
}
