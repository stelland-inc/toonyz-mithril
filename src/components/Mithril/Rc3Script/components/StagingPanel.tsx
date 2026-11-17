"use client";

import { useEffect, useState, type ReactNode } from "react";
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
function SceneSound({ sceneId, sound }: { sceneId: string; sound: Rc3SoundScene }) {
  const { t } = useLanguage();
  const where = [sound.ambience.place, sound.ambience.time].filter(Boolean).join(", ");
  return (
    <div className="text-xs text-gray-600 dark:text-gray-400" data-testid={`staging-sound-${sceneId}`}>
      {interpolate(t("rc3_staging_sound"), { where, music: sound.music ? sound.music.mood : t("rc3_staging_sound_no_music") })}
      {sound.foley.length > 0 && (
        <span>
          {" "}
          — {interpolate(t("rc3_staging_sound_foley"), { cues: sound.foley.map((f) => `${f.shot_id} ${f.prompt}`).join("; ") })}
        </span>
      )}
      {(sound.vocal ?? []).length > 0 && (
        <span data-testid={`staging-vocal-${sceneId}`}>
          {" "}
          —{" "}
          {interpolate(t("rc3_staging_sound_vocal"), {
            cues: (sound.vocal ?? [])
              .map((v) => `${v.shot_id} ${v.entity_id} ${t(VOCAL_KIND_KEYS[v.kind] ?? "rc3_vocal_kind_gasp")}`)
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
    <span className="flex flex-wrap items-center gap-1" data-testid={`staging-as-of-${sceneId}`}>
      <span>{interpolate(t("rc3_timeline_as_of"), { asOf: label })}</span>
      <select
        value={choice}
        onChange={(event) => setChoice(event.target.value)}
        className="rounded border border-gray-300 bg-transparent px-1 py-0.5 dark:border-gray-600"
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
      </select>
      {choice && choice !== "start" && (
        <input
          value={scene}
          onChange={(event) => setScene(event.target.value)}
          placeholder={t("rc3_timeline_as_of_scene")}
          className="w-24 rounded border border-gray-300 bg-transparent px-1 py-0.5 dark:border-gray-600"
          data-testid={`staging-as-of-scene-${sceneId}`}
        />
      )}
      <button
        type="button"
        disabled={saving}
        onClick={() => void save()}
        className="rounded border border-gray-300 px-1.5 py-0.5 dark:border-gray-600"
        data-testid={`staging-as-of-save-${sceneId}`}
      >
        {t("rc3_timeline_as_of_save")}
      </button>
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
      className="flex flex-wrap items-center gap-2 text-xs text-gray-600 dark:text-gray-400"
      data-testid={`staging-timeline-${sceneId}`}
      data-timeline={effective}
    >
      <span>{interpolate(t("rc3_timeline_label"), { timeline: label(effective) })}</span>
      <span className="text-gray-500">({why})</span>
      {onChange && (
        <select
          value={override ?? ""}
          disabled={saving}
          onChange={(event) => void pick(event.target.value)}
          aria-label={t("rc3_timeline_pick")}
          className="rounded border border-gray-300 bg-transparent px-1 py-0.5 dark:border-gray-600"
          data-testid={`staging-timeline-pick-${sceneId}`}
        >
          <option value="">{interpolate(t("rc3_timeline_auto"), { timeline: label(derived?.timeline) })}</option>
          {RC3_TIMELINES.map((timeline) => (
            <option key={timeline} value={timeline}>
              {label(timeline)}
            </option>
          ))}
        </select>
      )}
      {effective === "flashback" && anchor}
      {failed && (
        <span className="text-red-600 dark:text-red-400" data-testid={`staging-timeline-error-${sceneId}`}>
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
  timeline,
}: {
  sceneId: string;
  entry: Rc3SceneGraphEntry;
  sound?: Rc3SoundScene;
  timeline?: ReactNode;
}) {
  const { t } = useLanguage();
  const scene = entry.graph?.scene;
  const names = new Map<string, string>();
  for (const c of scene?.entry.characters ?? []) names.set(c.entity_id, c.name || c.entity_id);
  for (const p of scene?.entry.props ?? []) names.set(p.prop_id, p.description || p.prop_id);
  for (const z of scene?.geography.zones ?? []) names.set(z.zone_id, z.description || z.zone_id);
  for (const o of scene?.geography.openings ?? []) names.set(o.opening_id, o.description || o.opening_id);
  const name = (id: string | null) => (id ? names.get(id) ?? id : "");

  return (
    <div className="space-y-2 rounded border border-gray-200 p-3 dark:border-gray-700" data-testid={`staging-scene-${sceneId}`}>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-mono text-xs font-bold">{sceneId}</span>
        {scene && (
          <span className="text-gray-600 dark:text-gray-400">
            {[scene.look.time_of_day, scene.look.light].filter(Boolean).join(", ")}
            {scene.geography.zones.length > 0 && ` · ${scene.geography.zones.map((z) => z.description).join(" / ")}`}
          </span>
        )}
        {entry.repaired && (
          <span className="rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-700 dark:bg-gray-800 dark:text-gray-300">
            {t("rc3_staging_repaired")}
          </span>
        )}
      </div>
      {timeline}
      {sound && <SceneSound sceneId={sceneId} sound={sound} />}
      {entry.error && (
        <p className="text-xs text-red-600 dark:text-red-400" data-testid={`staging-error-${sceneId}`}>
          {interpolate(t("rc3_staging_failed"), { error: entry.error })}
        </p>
      )}
      {entry.violations.length > 0 && (
        <div className="space-y-1">
          <div className="text-xs font-bold text-gray-500 dark:text-gray-400">{t("rc3_staging_continuity")}</div>
          <ul className="space-y-0.5 text-xs">
            {entry.violations.map((v, i) => (
              <li
                key={`${v.code}-${v.shot_id ?? ""}-${i}`}
                className={v.level === "error" ? "text-red-700 dark:text-red-300" : "text-amber-700 dark:text-amber-300"}
                data-level={v.level}
              >
                <span className="font-mono">{v.code}</span>
                {v.shot_id ? <span className="font-mono"> {v.shot_id}</span> : null}: {v.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      {scene && (
        <ul className="space-y-1 text-xs text-gray-800 dark:text-gray-200">
          {scene.shots.map((shot) => (
            <li key={shot.shot_id} data-testid={`staging-shot-${shot.shot_id}`}>
              <span className="font-mono font-bold">{shot.shot_id}</span>{" "}
              {shot.transition_in && (
                <span
                  className="rounded bg-gray-100 px-1 font-mono text-gray-700 dark:bg-gray-800 dark:text-gray-300"
                  title={shot.transition_in.reason}
                  data-testid={`staging-transition-${shot.shot_id}`}
                >
                  {shot.transition_in.kind.replace(/_/g, " ")}
                </span>
              )}{" "}
              <span className="font-mono text-gray-500">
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
                <ul className="mt-0.5 space-y-0.5 pl-4 text-gray-600 dark:text-gray-400" data-testid={`staging-perf-${shot.shot_id}`}>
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
}: {
  direction: Rc3Direction;
  /** W1: with both, the PD can override each scene's timeline. */
  projectId?: string;
  run?: Rc3Run;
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
  return (
    <details className="space-y-2" open data-testid="direction-staging">
      <summary className="cursor-pointer text-sm font-bold text-gray-700 dark:text-gray-300">{t("rc3_staging_title")}</summary>
      {stale && (
        <p className="text-xs text-amber-700 dark:text-amber-300" data-testid="direction-staging-stale">
          {t("rc3_staging_stale")}
        </p>
      )}
      {!stale && direction.ledgerConflicts && direction.ledgerConflicts.length > 0 && (
        // Batch 16: what the earlier episodes' approved facts say, against this staging.
        <div className="space-y-1" data-testid="staging-ledger-conflicts">
          <div className="text-xs font-bold text-gray-500 dark:text-gray-400">{t("rc3_staging_ledger_conflicts")}</div>
          <ul className="space-y-0.5 text-xs text-amber-700 dark:text-amber-300">
            {direction.ledgerConflicts.map((c, i) => (
              <li key={`${c.code}-${c.entryId ?? ""}-${i}`} data-level={c.level}>
                <span className="font-mono">{c.code}</span> <span className="font-mono">{c.sceneId}</span>: {c.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      {!stale && direction.relationshipChecks && direction.relationshipChecks.length > 0 && (
        // W8: lines that call someone by a kinship word their relationship rules out.
        <div className="space-y-1" data-testid="staging-relationship-checks">
          <div className="text-xs font-bold text-gray-500 dark:text-gray-400">{t("rc3_staging_relationship_checks")}</div>
          <ul className="space-y-0.5 text-xs text-amber-700 dark:text-amber-300">
            {direction.relationshipChecks.map((c, i) => (
              <li key={`${c.code}-${c.shotId ?? c.sceneId}-${i}`} data-code={c.code}>
                <span className="font-mono">{c.code}</span> <span className="font-mono">{c.shotId ?? c.sceneId}</span>: {c.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      {!stale && direction.abilityChecks && direction.abilityChecks.length > 0 && (
        // W7: abilities used while unavailable, or not among the character's approved ones.
        <div className="space-y-1" data-testid="staging-ability-checks">
          <div className="text-xs font-bold text-gray-500 dark:text-gray-400">{t("rc3_staging_ability_checks")}</div>
          <ul className="space-y-0.5 text-xs text-amber-700 dark:text-amber-300">
            {direction.abilityChecks.map((c, i) => (
              <li key={`${c.code}-${c.shotId ?? c.sceneId}-${i}`} data-code={c.code}>
                <span className="font-mono">{c.code}</span> <span className="font-mono">{c.shotId ?? c.sceneId}</span>: {c.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      {!stale && direction.timelineChecks && direction.timelineChecks.length > 0 && (
        // W6: flashbacks with no anchor, and present-day variants inside them.
        <div className="space-y-1" data-testid="staging-timeline-checks">
          <div className="text-xs font-bold text-gray-500 dark:text-gray-400">{t("rc3_staging_timeline_checks")}</div>
          <ul className="space-y-0.5 text-xs text-amber-700 dark:text-amber-300">
            {direction.timelineChecks.map((c, i) => (
              <li key={`${c.code}-${c.sceneId}-${i}`} data-code={c.code}>
                <span className="font-mono">{c.code}</span> <span className="font-mono">{c.sceneId}</span>: {c.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      {!stale && direction.worldChecks && direction.worldChecks.length > 0 && (
        // W5: continuity on every scene against the lasting state, the script and the lines.
        <div className="space-y-1" data-testid="staging-world-checks">
          <div className="text-xs font-bold text-gray-500 dark:text-gray-400">{t("rc3_staging_world_checks")}</div>
          <ul className="space-y-0.5 text-xs text-amber-700 dark:text-amber-300">
            {direction.worldChecks.map((c, i) => (
              <li key={`${c.code}-${c.sceneId}-${c.shotId ?? ""}-${i}`} data-code={c.code}>
                <span className="font-mono">{c.code}</span>{" "}
                <span className="font-mono">{c.shotId ?? c.sceneId}</span>: {c.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      {!stale &&
        direction.ledgerConflictsShadow &&
        !sameConflicts(direction.ledgerConflicts ?? [], direction.ledgerConflictsShadow) && (
          // W2 shadow mode: what the check finds by series identity, for comparison only.
          <div className="space-y-1" data-testid="staging-ledger-shadow">
            <div className="text-xs font-bold text-gray-500 dark:text-gray-400">{t("rc3_staging_ledger_shadow")}</div>
            <ul className="space-y-0.5 text-xs text-gray-600 dark:text-gray-400">
              {direction.ledgerConflictsShadow.length === 0 && <li>{t("rc3_staging_ledger_shadow_none")}</li>}
              {direction.ledgerConflictsShadow.map((c, i) => (
                <li key={`${c.code}-${c.entryId ?? ""}-${i}`}>
                  <span className="font-mono">{c.code}</span> <span className="font-mono">{c.sceneId}</span>: {c.message}
                </li>
              ))}
            </ul>
          </div>
        )}
      {Object.entries(graphs).map(([sceneId, entry]) => (
        <SceneStaging
          key={sceneId}
          sceneId={sceneId}
          entry={entry}
          sound={stale ? undefined : direction.soundPlan?.scenes.find((s) => s.scene_id === sceneId)}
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
    </details>
  );
}
