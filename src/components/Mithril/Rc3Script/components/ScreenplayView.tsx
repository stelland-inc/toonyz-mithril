"use client";

import { useMemo } from "react";
import { cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { IdConverterEntity, Rc3Run } from "../../services/firestore/types";
import { entityLabels, spellId } from "../utils/entityLabels";
import { variantWord } from "./variantWord";

interface Beat {
  beat_id: string;
  kind: string;
  text: string;
  actor_refs: string[];
  delivery?: string;
}

interface Scene {
  scene_id: string;
  location_ref?: string;
  time_context?: string;
  purpose?: string;
  estimated_duration_sec?: number;
  beats: Beat[];
}

const str = (value: unknown): string => (typeof value === "string" ? value : "");

function scenesOf(script: Rc3Run["script"]): Scene[] {
  const scenes = (script as { scenes?: unknown } | null)?.scenes;
  if (!Array.isArray(scenes)) return [];
  return scenes
    .filter((scene): scene is Record<string, unknown> => Boolean(scene) && typeof scene === "object")
    .map((scene) => ({
      scene_id: str(scene.scene_id),
      location_ref: str(scene.location_ref),
      time_context: str(scene.time_context),
      purpose: str(scene.purpose),
      estimated_duration_sec: typeof scene.estimated_duration_sec === "number" ? scene.estimated_duration_sec : undefined,
      beats: (Array.isArray(scene.beats) ? scene.beats : [])
        .filter((beat): beat is Record<string, unknown> => Boolean(beat) && typeof beat === "object")
        .map((beat) => ({
          beat_id: str(beat.beat_id),
          kind: str(beat.kind),
          text: str(beat.text),
          actor_refs: Array.isArray(beat.actor_refs) ? beat.actor_refs.map(String) : [],
          delivery: str(beat.delivery),
        })),
    }));
}

/** A place by its glossary name; else its id spelled as words ("L_OLD_STATION" → "Old Station"). */
function placeNames(glossary: IdConverterEntity[] | null | undefined): Map<string, string> {
  const names = new Map<string, string>();
  for (const entity of glossary ?? []) {
    for (const variant of entity?.variants ?? []) {
      const id = str(variant?.id);
      if (id && str(entity.name) && !names.has(id)) names.set(id, str(entity.name));
    }
  }
  return names;
}

/**
 * Step 2 UX: the Script step's Screenplay tab, set as a screenplay from the script itself (the same beats the
 * backend's text view is made from): a heading per scene with its place, time and purpose, action at the margin,
 * dialogue indented under its speaker, voice-over marked. Names, never IDs; a line's ID shows on hover, for the
 * Review panel's references. A script it cannot read falls back to the plain text.
 */
export function ScreenplayView({
  script,
  storyPack,
  glossary,
  fallback,
}: {
  script: Rc3Run["script"];
  storyPack: Rc3Run["storyPack"];
  glossary?: IdConverterEntity[] | null;
  /** Shown when the script has no scenes to set (the server's text view). */
  fallback: React.ReactNode;
}) {
  const { t } = useLanguage();
  const scenes = useMemo(() => scenesOf(script), [script]);
  const people = useMemo(() => {
    const entities = ((storyPack as { entities?: Array<{ entity_id: string; display_name?: string }> } | null)?.entities) ?? [];
    return entityLabels(entities, (token) => variantWord(t, token));
  }, [storyPack, t]);
  const places = useMemo(() => placeNames(glossary), [glossary]);

  if (scenes.length === 0) return <>{fallback}</>;

  const lineCount = scenes.reduce((n, scene) => n + scene.beats.length, 0);
  const personName = (id: string) => people[id] ?? spellId(id);
  const placeName = (id: string) => (id ? places.get(id) ?? spellId(id) : "");

  return (
    <article
      className={cn(
        "relative mx-auto w-full max-w-[46rem] overflow-hidden rounded-[1.75rem] border border-white/[0.07] px-6 py-9 sm:px-14 sm:py-12",
        "bg-[linear-gradient(180deg,rgb(var(--m-surface-raised)/0.75),rgb(var(--m-canvas)/0.55))]",
        "shadow-[0_32px_64px_-32px_rgb(0_0_0/0.85),inset_0_1px_0_rgb(255_255_255/0.05)]"
      )}
      data-testid="screenplay"
    >
      {/* A soft light from the top, like a page under a lamp. */}
      <span aria-hidden className="pointer-events-none absolute inset-x-0 -top-24 mx-auto h-48 w-3/4 rounded-full bg-[radial-gradient(closest-side,rgb(var(--m-brand)/0.12),transparent)]" />

      <header className="relative mb-10 text-center">
        <p className="font-label text-[11px] uppercase tracking-[0.32em] text-brand-strong">{t("rc3_script_view_screenplay")}</p>
        <p className="mt-2 font-label text-[11px] tabular-nums tracking-[0.12em] text-ink-subtle">
          {interpolate(t("rc3_screenplay_meta"), { scenes: String(scenes.length), lines: String(lineCount) })}
        </p>
      </header>

      <div className="relative space-y-12">
        {scenes.map((scene, index) => {
          const slug = [placeName(scene.location_ref ?? ""), scene.time_context].filter(Boolean).join(" — ");
          return (
            <section key={scene.scene_id || index} data-testid={`screenplay-scene-${scene.scene_id}`}>
              <div className="flex items-center gap-3">
                <span className="shrink-0 rounded-full border border-brand-strong/30 bg-brand/[0.12] px-2.5 py-0.5 font-label text-[10px] uppercase tracking-[0.22em] text-brand-strong">
                  {interpolate(t("rc3_script_edit_scene"), { n: String(index + 1) })}
                </span>
                <span aria-hidden className="h-px flex-1 bg-gradient-to-r from-line-strong to-transparent" />
                {scene.estimated_duration_sec ? (
                  <span className="shrink-0 font-label text-[11px] tabular-nums text-ink-subtle">
                    {interpolate(t("rc3_screenplay_duration"), { n: String(Math.round(scene.estimated_duration_sec)) })}
                  </span>
                ) : null}
              </div>
              {slug && (
                <h3 className="mt-4 font-display text-[1.125rem] font-semibold uppercase leading-snug tracking-[0.04em] text-ink" data-testid="screenplay-slug">
                  {slug}
                </h3>
              )}
              {scene.purpose && <p className="mt-1.5 text-[13px] italic leading-relaxed text-ink-subtle">{scene.purpose}</p>}

              <div className="mt-6 space-y-5">
                {scene.beats.map((beat) => {
                  const id = (
                    <span
                      aria-hidden
                      className="absolute -left-12 top-1 hidden w-10 text-right font-label text-[9.5px] tabular-nums text-ink-subtle opacity-0 transition-opacity duration-200 group-hover:opacity-100 sm:block"
                    >
                      {beat.beat_id.replace(/^S\d+_/, "")}
                    </span>
                  );
                  if (beat.kind === "dialogue") {
                    const speaker = beat.actor_refs.length > 0 ? beat.actor_refs.map(personName).join(", ") : t("rc3_screenplay_unknown_speaker");
                    return (
                      <div key={beat.beat_id} className="group relative" data-beat-id={beat.beat_id} data-kind="dialogue">
                        {id}
                        <p className="pl-[30%] font-label text-[12px] font-semibold uppercase tracking-[0.18em] text-brand-strong">
                          {speaker}
                          {beat.delivery === "voiceover" && (
                            <span className="ml-1.5 normal-case tracking-normal text-ink-subtle">({t("rc3_screenplay_voiceover")})</span>
                          )}
                        </p>
                        <p className="mt-1 whitespace-pre-wrap pl-[14%] pr-[10%] text-[15.5px] leading-[1.85] text-ink sm:pl-[18%] sm:pr-[14%]">
                          {beat.text}
                        </p>
                      </div>
                    );
                  }
                  return (
                    <div key={beat.beat_id} className="group relative" data-beat-id={beat.beat_id} data-kind={beat.kind}>
                      {id}
                      <p
                        className={cn(
                          "whitespace-pre-wrap text-[15px] leading-[1.85]",
                          beat.kind === "reaction" ? "border-l border-brand-strong/25 pl-4 italic text-ink-muted" : "text-ink/85"
                        )}
                      >
                        {beat.text}
                      </p>
                    </div>
                  );
                })}
              </div>
            </section>
          );
        })}
      </div>

      <p aria-hidden className="relative mt-14 text-center font-label text-[11px] uppercase tracking-[0.4em] text-ink-subtle">
        {t("rc3_screenplay_end")}
      </p>
    </article>
  );
}
