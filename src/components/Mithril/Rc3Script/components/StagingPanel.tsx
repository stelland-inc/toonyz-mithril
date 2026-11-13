"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import type { Rc3Direction, Rc3SceneGraphEntry, Rc3SoundScene, Rc3StagingEvent } from "../../services/firestore/types";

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

function SceneStaging({ sceneId, entry, sound }: { sceneId: string; entry: Rc3SceneGraphEntry; sound?: Rc3SoundScene }) {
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
export function StagingPanel({ direction }: { direction: Rc3Direction }) {
  const { t } = useLanguage();
  const graphs = direction.sceneGraphs;
  if (!graphs || Object.keys(graphs).length === 0) return null;
  const stale = direction.sceneGraphDigest !== direction.directionDigest;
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
      {Object.entries(graphs).map(([sceneId, entry]) => (
        <SceneStaging
          key={sceneId}
          sceneId={sceneId}
          entry={entry}
          sound={stale ? undefined : direction.soundPlan?.scenes.find((s) => s.scene_id === sceneId)}
        />
      ))}
    </details>
  );
}
