"use client";

import type { ReactNode } from "react";
import { BookOpenText } from "lucide-react";
import { cn } from "@/ui";
import { Disclosure } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { Rc3Direction, Rc3ReadingScene } from "../../services/firestore/types";
import { sceneLabel, shotLabel } from "../utils/shotLabels";
import { adviceLabel, adviceRefLabel, shotsOfScene, storyRoleLabel, tensionPercent } from "../utils/directionReading";

/**
 * Step 4 direction reading (STEP4_DIRECTION_TARGET_ARCHITECTURE.md §7): the AI's reading of the whole episode, shown
 * above the shots as a story overview and one card per scene. Read-only: the PD approves the shots, not the reading.
 * Rendered only for a direction made with the reading on (`directionReading`).
 */
export function DirectionReadingPanel({
  direction,
  beatTexts,
  nameOf,
  onOpenShot,
}: {
  direction: Rc3Direction;
  beatTexts: Record<string, string>;
  /** The readable name of an entity id. */
  nameOf: (id: string) => string;
  /** Opens a shot in the shot view. */
  onOpenShot: (shotId: string) => void;
}) {
  const { t } = useLanguage();
  const reading = direction.reading ?? null;
  const advice = direction.directionAdvice ?? [];
  const beatText = (id: string) => beatTexts[id];
  const scenes = reading?.scenes ?? [];
  const notes = reading?.script_notes ?? [];

  return (
    <Disclosure title={t("rc3_reading_title")} icon={BookOpenText} defaultOpen bodyClassName="px-5 py-4">
      <div className="space-y-5" data-testid="direction-reading">
        <p className="text-sm text-ink-muted">{t("rc3_reading_ai_note")}</p>

        {!reading?.story && !scenes.length && (
          <p className="text-sm text-status-draft" data-testid="direction-reading-missing">
            {t("rc3_reading_missing")}
          </p>
        )}

        {reading?.story && (
          <dl className="grid gap-3 md:grid-cols-2">
            <div className="rounded-2xl border border-line bg-white/[0.02] px-4 py-3">
              <dt className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_reading_premise")}</dt>
              <dd className="mt-1 text-sm leading-relaxed text-ink">{reading.story.premise}</dd>
            </div>
            <div className="rounded-2xl border border-line bg-white/[0.02] px-4 py-3">
              <dt className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_reading_emotional_arc")}</dt>
              <dd className="mt-1 text-sm leading-relaxed text-ink">{reading.story.emotional_arc}</dd>
            </div>
          </dl>
        )}

        {scenes.length > 0 && (
          <section className="space-y-2" aria-label={t("rc3_reading_arc")}>
            <h5 className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_reading_arc")}</h5>
            <p className="text-xs text-ink-subtle">{t("rc3_reading_tension_hint")}</p>
            <ol className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4" data-testid="direction-reading-arc">
              {scenes.map((scene) => (
                <li key={scene.scene_id} className="space-y-1.5 rounded-2xl border border-line bg-white/[0.02] px-3 py-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-xs font-medium text-ink" title={scene.scene_id}>
                      {sceneLabel(t, scene.scene_id)}
                    </span>
                    <span className="shrink-0 rounded-full bg-brand/15 px-2 py-0.5 text-[11px] font-semibold text-brand-strong">
                      {storyRoleLabel(t, scene.story_role)}
                    </span>
                  </div>
                  <TensionBars start={scene.tension?.start} end={scene.tension?.end} />
                  <span className="block text-[11px] text-ink-subtle">
                    {interpolate(t("rc3_reading_tension"), {
                      start: String(scene.tension?.start ?? "–"),
                      end: String(scene.tension?.end ?? "–"),
                    })}
                  </span>
                </li>
              ))}
            </ol>
          </section>
        )}

        {scenes.map((scene) => (
          <SceneCard
            key={scene.scene_id}
            scene={scene}
            shotIds={shotsOfScene(direction, scene.scene_id)}
            beatText={beatText}
            nameOf={nameOf}
            onOpenShot={onOpenShot}
          />
        ))}

        {notes.length > 0 && (
          <section className="space-y-2 rounded-2xl border border-line bg-white/[0.02] px-4 py-3" data-testid="direction-reading-notes">
            <h5 className="text-sm font-semibold text-ink">{t("rc3_reading_script_notes")}</h5>
            <p className="text-xs text-ink-subtle">{t("rc3_reading_script_notes_hint")}</p>
            <ul className="space-y-1.5">
              {notes.map((note, index) => (
                <li key={`${note.ref}-${index}`} className="text-sm text-ink">
                  <span className="font-medium">{adviceRefLabel(t, note.ref, beatText, nameOf)}</span>: {note.note}
                </li>
              ))}
            </ul>
          </section>
        )}

        {advice.length > 0 && (
          <section className="space-y-2 rounded-2xl border border-status-draft/25 bg-status-draft/[0.08] px-4 py-3" data-testid="direction-reading-advice">
            <h5 className="text-sm font-semibold text-status-draft">{t("rc3_reading_advice")}</h5>
            <ul className="list-disc space-y-1 pl-5 text-sm text-status-draft">
              {advice.map((item, index) => (
                <li key={`${item.code}-${item.ref ?? ""}-${index}`}>{adviceLabel(t, item, beatText, nameOf)}</li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </Disclosure>
  );
}

function TensionBars({ start, end }: { start?: number; end?: number }) {
  return (
    <div className="flex items-end gap-1" aria-hidden>
      {[start, end].map((value, index) => (
        <span key={index} className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/[0.06]">
          <span
            className={cn("block h-full rounded-full", index === 0 ? "bg-brand/50" : "bg-brand-strong")}
            style={{ width: `${tensionPercent(value)}%` }}
          />
        </span>
      ))}
    </div>
  );
}

function SceneCard({
  scene,
  shotIds,
  beatText,
  nameOf,
  onOpenShot,
}: {
  scene: Rc3ReadingScene;
  shotIds: string[];
  beatText: (id: string) => string | undefined;
  nameOf: (id: string) => string;
  onOpenShot: (shotId: string) => void;
}) {
  const { t } = useLanguage();
  const row = (label: string, value: ReactNode) => (
    <div>
      <dt className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{label}</dt>
      <dd className="mt-0.5 text-sm leading-relaxed text-ink">{value}</dd>
    </div>
  );
  const fromTo = (start: string, end: string) => interpolate(t("rc3_reading_from_to"), { start, end });

  return (
    <article className="space-y-3 rounded-3xl border border-line bg-surface-raised/30 px-5 py-4" data-testid={`direction-reading-scene-${scene.scene_id}`}>
      <header className="flex flex-wrap items-center gap-2">
        <h5 className="text-small font-semibold text-ink" title={scene.scene_id}>
          {sceneLabel(t, scene.scene_id)}
        </h5>
        <span className="rounded-full bg-brand/15 px-2 py-0.5 text-[11px] font-semibold text-brand-strong">
          {storyRoleLabel(t, scene.story_role)}
        </span>
        <span className="text-xs text-ink-subtle">
          {interpolate(t("rc3_reading_tension"), { start: String(scene.tension?.start ?? "–"), end: String(scene.tension?.end ?? "–") })}
        </span>
      </header>
      <dl className="grid gap-3 md:grid-cols-2">
        {row(t("rc3_reading_scene_purpose"), scene.dramatic_purpose)}
        {row(t("rc3_reading_feeling"), fromTo(scene.feeling?.start ?? "", scene.feeling?.end ?? ""))}
        {row(t("rc3_reading_audience_knows"), scene.audience?.knows)}
        {row(t("rc3_reading_audience_learns"), scene.audience?.learns)}
        {(scene.character_shifts ?? []).length > 0 &&
          row(
            t("rc3_reading_character_shifts"),
            <ul className="space-y-0.5">
              {scene.character_shifts.map((shift) => (
                <li key={shift.actor_ref}>
                  <span className="font-medium">{nameOf(shift.actor_ref)}</span>: {fromTo(shift.start, shift.end)}
                </li>
              ))}
            </ul>
          )}
        {row(t("rc3_reading_visual_approach"), scene.visual_approach)}
      </dl>
      {(scene.key_moments ?? []).length > 0 && (
        <section className="space-y-1.5">
          <h6 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_reading_key_moments")}</h6>
          <ul className="space-y-2">
            {scene.key_moments.map((moment) => (
              <li key={moment.beat_id} className="rounded-2xl border border-line bg-white/[0.02] px-3 py-2 text-sm">
                <span className="block font-medium text-ink">{beatText(moment.beat_id) ?? moment.beat_id}</span>
                <span className="block text-ink-muted">{moment.why}</span>
                <span className="block text-ink-muted">{moment.treatment}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {shotIds.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_reading_scene_shots")}</span>
          {shotIds.map((shotId) => (
            <button
              key={shotId}
              type="button"
              onClick={() => onOpenShot(shotId)}
              className="rounded-full border border-line px-2.5 py-0.5 text-xs text-ink-muted outline-none transition-colors hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/60"
            >
              {shotLabel(t, shotId)}
            </button>
          ))}
        </div>
      )}
    </article>
  );
}
