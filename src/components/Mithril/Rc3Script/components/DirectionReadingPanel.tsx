"use client";

import { useEffect, useState, type ReactNode } from "react";
import { BookOpenText, ChevronDown } from "lucide-react";
import { cn } from "@/ui";
import { Disclosure } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { Rc3Direction, Rc3ReadingKeyMoment, Rc3ReadingScene } from "../../services/firestore/types";
import { sceneLabel, shotLabel } from "../utils/shotLabels";
import {
  adviceLabel,
  adviceRefLabel,
  framingLabel,
  shotIdTest,
  shotsOfScene,
  storyRoleLabel,
  tensionPercent,
} from "../utils/directionReading";

/** Whether the reading panel is open, remembered per browser (a convenience: it opens when storage is unavailable). */
const OPEN_KEY = "mithril.rc3.directionReading.open";

function readOpen(): boolean {
  try {
    return window.localStorage.getItem(OPEN_KEY) !== "0";
  } catch {
    return true;
  }
}

function writeOpen(open: boolean): void {
  try {
    window.localStorage.setItem(OPEN_KEY, open ? "1" : "0");
  } catch {
    // Private mode or blocked storage: the panel simply opens next time.
  }
}

/**
 * Step 4 direction reading (STEP4_DIRECTION_TARGET_ARCHITECTURE.md §7): the AI's reading of the whole episode, shown
 * above the shots. Read-only: the PD approves the shots, not the reading. Rendered only for a direction made with the
 * reading on (`directionReading`).
 *
 * Step 4 fix B4: compact by default so the shots stay near the top. The story is two short lines; each scene is one
 * row (name, story role, tension, purpose) that opens for the details, key moments with their planned shots, and the
 * scene's shots; the script suggestions and the advice are folded rows with their counts. Nothing is dropped: every
 * part is one click away. The panel's open or closed state is remembered per browser.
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
  // Open on the server and the first render; the remembered state is read after mount (no hydration mismatch).
  const [open, setOpen] = useState(true);
  useEffect(() => setOpen(readOpen()), []);
  const reading = direction.reading ?? null;
  const advice = direction.directionAdvice ?? [];
  const beatText = (id: string) => beatTexts[id];
  const isShot = shotIdTest(direction);
  const scenes = reading?.scenes ?? [];
  const notes = reading?.script_notes ?? [];

  const toggle = (next: boolean) => {
    setOpen(next);
    writeOpen(next);
  };

  return (
    <Disclosure
      title={t("rc3_reading_title")}
      icon={BookOpenText}
      open={open}
      onOpenChange={toggle}
      aside={
        advice.length > 0 ? (
          <span className="rounded-full bg-status-draft/15 px-2 py-0.5 text-[11px] font-semibold text-status-draft" data-testid="direction-reading-advice-count">
            {interpolate(t("rc3_reading_advice_count"), { count: String(advice.length) })}
          </span>
        ) : null
      }
      bodyClassName="px-3 py-3 sm:px-5 sm:py-4"
    >
      <div className="space-y-3" data-testid="direction-reading">
        <p className="text-xs text-ink-muted">{t("rc3_reading_ai_note")}</p>

        {!reading?.story && !scenes.length && (
          <p className="text-sm text-status-draft" data-testid="direction-reading-missing">
            {t("rc3_reading_missing")}
          </p>
        )}

        {reading?.story && (
          <dl className="grid gap-x-5 gap-y-2 md:grid-cols-2" data-testid="direction-reading-story">
            <div>
              <dt className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_reading_premise")}</dt>
              <dd className="mt-0.5 text-sm leading-relaxed text-ink">{reading.story.premise}</dd>
            </div>
            <div>
              <dt className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_reading_emotional_arc")}</dt>
              <dd className="mt-0.5 text-sm leading-relaxed text-ink">{reading.story.emotional_arc}</dd>
            </div>
          </dl>
        )}

        {scenes.length > 0 && (
          <section className="space-y-1.5" aria-label={t("rc3_reading_arc")}>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3">
              <h5 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_reading_arc")}</h5>
              <p className="text-[11px] text-ink-subtle">{t("rc3_reading_tension_hint")}</p>
            </div>
            <ol className="divide-y divide-line overflow-clip rounded-2xl border border-line" data-testid="direction-reading-arc">
              {scenes.map((scene) => (
                <SceneRow
                  key={scene.scene_id}
                  scene={scene}
                  shotIds={shotsOfScene(direction, scene.scene_id)}
                  beatText={beatText}
                  nameOf={nameOf}
                  onOpenShot={onOpenShot}
                />
              ))}
            </ol>
          </section>
        )}

        {notes.length > 0 && (
          <FoldedRow title={interpolate(t("rc3_reading_script_notes_count"), { count: String(notes.length) })} testId="direction-reading-notes">
            <p className="text-xs text-ink-subtle">{t("rc3_reading_script_notes_hint")}</p>
            <ul className="space-y-1.5">
              {notes.map((note, index) => (
                <li key={`${note.ref}-${index}`} className="text-sm text-ink">
                  <span className="font-medium">{adviceRefLabel(t, note.ref, beatText, nameOf, isShot)}</span>: {note.note}
                </li>
              ))}
            </ul>
          </FoldedRow>
        )}

        {advice.length > 0 && (
          <FoldedRow
            title={interpolate(t("rc3_reading_advice_count_title"), { count: String(advice.length) })}
            testId="direction-reading-advice"
            tone="draft"
          >
            <ul className="list-disc space-y-1 pl-5 text-sm text-status-draft">
              {advice.map((item, index) => (
                <li key={`${item.code}-${item.ref ?? ""}-${index}`}>{adviceLabel(t, item, beatText, nameOf, isShot)}</li>
              ))}
            </ul>
          </FoldedRow>
        )}
      </div>
    </Disclosure>
  );
}

/** A folded section inside the panel: a one-line summary that opens to its content. */
function FoldedRow({
  title,
  testId,
  tone = "plain",
  children,
}: {
  title: string;
  testId: string;
  tone?: "plain" | "draft";
  children: ReactNode;
}) {
  return (
    <details
      className={cn(
        "group rounded-2xl border",
        tone === "draft" ? "border-status-draft/25 bg-status-draft/[0.06]" : "border-line bg-white/[0.02]"
      )}
      data-testid={testId}
    >
      <summary
        className={cn(
          "flex cursor-pointer list-none items-center justify-between gap-3 rounded-2xl px-3.5 py-2 text-sm font-medium outline-none transition-colors duration-200 hover:bg-white/[0.03] focus-visible:bg-white/[0.05] [&::-webkit-details-marker]:hidden",
          tone === "draft" ? "text-status-draft" : "text-ink"
        )}
      >
        <span className="min-w-0">{title}</span>
        <ChevronDown
          aria-hidden
          className="size-4 shrink-0 text-ink-subtle transition-transform duration-300 ease-out-expo group-open:rotate-180 motion-reduce:transition-none"
        />
      </summary>
      <div className="space-y-2 border-t border-line px-3.5 py-2.5">{children}</div>
    </details>
  );
}

function TensionBars({ start, end }: { start?: number; end?: number }) {
  return (
    <div className="flex w-16 shrink-0 items-end gap-1" aria-hidden>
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

/** One scene: a summary row (folded), and the scene's reading when opened. */
function SceneRow({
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
  const tension = interpolate(t("rc3_reading_tension"), {
    start: String(scene.tension?.start ?? "–"),
    end: String(scene.tension?.end ?? "–"),
  });
  const moments = scene.key_moments ?? [];

  return (
    <li>
      <details className="group" data-testid={`direction-reading-scene-${scene.scene_id}`}>
        <summary className="flex cursor-pointer list-none flex-col gap-1 px-3.5 py-2.5 outline-none transition-colors duration-200 hover:bg-white/[0.03] focus-visible:bg-white/[0.05] [&::-webkit-details-marker]:hidden">
          <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-sm font-semibold text-ink" title={scene.scene_id}>
              {sceneLabel(t, scene.scene_id)}
            </span>
            <span className="rounded-full bg-brand/15 px-2 py-0.5 text-[11px] font-semibold text-brand-strong">
              {storyRoleLabel(t, scene.story_role)}
            </span>
            <span className="ml-auto flex items-center gap-2">
              <TensionBars start={scene.tension?.start} end={scene.tension?.end} />
              <span className="whitespace-nowrap text-[11px] text-ink-subtle">{tension}</span>
              <ChevronDown
                aria-hidden
                className="size-4 shrink-0 text-ink-subtle transition-transform duration-300 ease-out-expo group-open:rotate-180 motion-reduce:transition-none"
              />
            </span>
          </span>
          <span className="line-clamp-2 text-xs leading-relaxed text-ink-muted group-open:line-clamp-none">{scene.dramatic_purpose}</span>
          {moments.length > 0 && (
            <span className="text-[11px] text-ink-subtle group-open:hidden">
              {interpolate(t("rc3_reading_key_moments_count"), { count: String(moments.length) })}
            </span>
          )}
        </summary>
        <div className="space-y-3 border-t border-line bg-white/[0.015] px-3.5 py-3">
          <dl className="grid gap-3 md:grid-cols-2">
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
          {moments.length > 0 && (
            <section className="space-y-1.5">
              <h6 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_reading_key_moments")}</h6>
              <ul className="space-y-2">
                {moments.map((moment) => (
                  <KeyMoment key={moment.beat_id} moment={moment} beatText={beatText} />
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
        </div>
      </details>
    </li>
  );
}

/** A key moment: the beat, why it matters, the feeling to give, and (reading v2) the shots planned for it. */
function KeyMoment({ moment, beatText }: { moment: Rc3ReadingKeyMoment; beatText: (id: string) => string | undefined }) {
  const { t } = useLanguage();
  const planned = moment.shots ?? [];
  return (
    <li className="space-y-1 rounded-2xl border border-line bg-white/[0.02] px-3 py-2 text-sm">
      <span className="block font-medium text-ink">{beatText(moment.beat_id) ?? moment.beat_id}</span>
      <span className="block text-ink-muted">{moment.why}</span>
      <span className="block text-ink-muted">{moment.treatment}</span>
      {planned.length > 0 && (
        <div className="space-y-1 pt-1" data-testid={`direction-reading-plan-${moment.beat_id}`}>
          <span className="block text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">
            {interpolate(t("rc3_reading_planned_shots"), { count: String(planned.length) })}
          </span>
          <ol className="space-y-1">
            {planned.map((shot, index) => (
              <li key={index} className="space-y-0.5 text-xs text-ink-muted">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                  <span className="rounded-full bg-brand/15 px-2 py-0.5 font-semibold text-brand-strong">{framingLabel(t, shot.framing)}</span>
                  <span className="text-ink-subtle">{shot.camera}</span>
                </div>
                <p className="min-w-0 leading-relaxed">{shot.shows}</p>
              </li>
            ))}
          </ol>
        </div>
      )}
    </li>
  );
}
