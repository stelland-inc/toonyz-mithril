"use client";

import { useEffect, useState, type ReactNode } from "react";
import { BookOpenText, ChevronDown } from "lucide-react";
import { cn } from "@/ui";
import { Disclosure } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { Rc3Direction, Rc3MustLand, Rc3ReadingScene } from "../../services/firestore/types";
import { sceneLabel, shotLabel } from "../utils/shotLabels";
import {
  READING_VERSION,
  adviceLabel,
  editorProblemLabel,
  shotIdTest,
  shotsOfScene,
  tensionPercent,
  withoutIds,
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

interface PanelProps {
  direction: Rc3Direction;
  beatTexts: Record<string, string>;
  /** The readable name of an entity id. */
  nameOf: (id: string) => string;
  /** Opens a shot in the shot view. */
  onOpenShot: (shotId: string) => void;
}

/**
 * Step 4 direction reading (STEP4_FINAL_QUALITY_REPORT.md): the AI's short reading of the episode, shown above the shots.
 * Read-only: the PD approves the shots, not the reading. Rendered only for a direction made with the reading on.
 *
 * Compact so the shots stay near the top: two lines (the viewer's question, the last image), one folded row per moment
 * that must land, the scenes in one folded row, and the advice folded with its count. The panel's open or closed state is
 * remembered per browser.
 */
export function DirectionReadingPanel({ direction, beatTexts, nameOf, onOpenShot }: PanelProps) {
  const { t } = useLanguage();
  // Open on the server and the first render; the remembered state is read after mount (no hydration mismatch).
  const [open, setOpen] = useState(true);
  useEffect(() => setOpen(readOpen()), []);
  const reading = direction.reading ?? null;
  const current = reading !== null && reading.version >= READING_VERSION;
  const advice = direction.directionAdvice ?? [];
  const beatText = (id: string) => beatTexts[id];
  const isShot = shotIdTest(direction);
  const scenes = current ? reading?.scenes ?? [] : [];
  const moments = current ? reading?.must_land ?? [] : [];
  const shotOfBeat = (beat: string) => direction.direction?.shots.find((shot) => shot.primary_beat_ids.includes(beat))?.shot_id;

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

        {!reading?.viewer_question && (
          <p className="text-sm text-status-draft" data-testid="direction-reading-missing">
            {t(reading && !current ? "rc3_reading_old_format" : "rc3_reading_missing")}
          </p>
        )}

        {current && reading?.viewer_question && (
          <dl className="grid gap-x-5 gap-y-2 md:grid-cols-2" data-testid="direction-reading-story">
            <Line label={t("rc3_reading_question")} value={reading.viewer_question} />
            {reading.last_image && <Line label={t("rc3_reading_last_image")} value={reading.last_image} />}
          </dl>
        )}

        {moments.length > 0 && (
          <Rows title={t("rc3_reading_must_land")} testId="direction-reading-moments">
            {moments.map((moment) => (
              <MomentRow key={moment.beat_id} moment={moment} text={beatText(moment.beat_id)} shotId={shotOfBeat(moment.beat_id)} onOpenShot={onOpenShot} />
            ))}
          </Rows>
        )}

        {scenes.length > 0 && (
          <FoldedRow title={interpolate(t("rc3_reading_arc_count"), { count: String(scenes.length) })} testId="direction-reading-scenes">
            <Rows title={t("rc3_reading_arc")} hint={t("rc3_reading_tension_hint")} testId="direction-reading-arc" hideTitle>
              {scenes.map((scene) => (
                <SceneRow key={scene.scene_id} scene={scene} shotIds={shotsOfScene(direction, scene.scene_id)} onOpenShot={onOpenShot} />
              ))}
            </Rows>
          </FoldedRow>
        )}

        {advice.length > 0 && (
          <FoldedRow title={interpolate(t("rc3_reading_advice_count_title"), { count: String(advice.length) })} testId="direction-reading-advice" tone="draft">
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

/**
 * Step 4 editor pass: what the second look changed in the draft, one folded row. The PD approves the edited shots; the
 * draft is kept in the call's record. Says so plainly when the edit was not used.
 */
export function DirectionEditorNotes({ direction, onOpenShot }: Pick<PanelProps, "direction" | "onOpenShot">) {
  const { t } = useLanguage();
  const pass = direction.editorPass;
  if (!pass) return null;
  if (pass.outcome !== "edited") {
    return (
      <p className="px-1 text-sm text-ink-muted" data-testid="direction-editor-kept">
        {t("rc3_editor_kept_draft")}
      </p>
    );
  }
  if (pass.review.length === 0) {
    return (
      <p className="px-1 text-sm text-ink-muted" data-testid="direction-editor-clean">
        {t("rc3_editor_clean")}
      </p>
    );
  }
  return (
    <FoldedRow title={interpolate(t("rc3_editor_title_count"), { count: String(pass.review.length) })} testId="direction-editor-notes">
      <p className="text-xs text-ink-subtle">{t("rc3_editor_note")}</p>
      <ul className="space-y-1.5">
        {pass.review.map((item, index) => (
          <li key={`${item.shot_id}-${index}`} className="text-sm text-ink">
            <button
              type="button"
              onClick={() => onOpenShot(item.shot_id)}
              className="rounded font-medium text-brand-strong outline-none hover:underline focus-visible:ring-2 focus-visible:ring-brand-strong/60"
            >
              {shotLabel(t, item.shot_id)}
            </button>
            <span className="text-ink-muted"> · {editorProblemLabel(t, item.problem)}: </span>
            {withoutIds(item.fix)}
          </li>
        ))}
      </ul>
    </FoldedRow>
  );
}

function Line({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{label}</dt>
      <dd className="mt-0.5 text-sm leading-relaxed text-ink">{value}</dd>
    </div>
  );
}

function Rows({ title, hint, testId, hideTitle = false, children }: { title: string; hint?: string; testId: string; hideTitle?: boolean; children: ReactNode }) {
  return (
    <section className="space-y-1.5" aria-label={title}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        {!hideTitle && <h5 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{title}</h5>}
        {hint && <p className="text-[11px] text-ink-subtle">{hint}</p>}
      </div>
      <ol className="divide-y divide-line overflow-clip rounded-2xl border border-line" data-testid={testId}>
        {children}
      </ol>
    </section>
  );
}

const SUMMARY =
  "flex cursor-pointer list-none flex-col gap-1 px-3.5 py-2.5 outline-none transition-colors duration-200 hover:bg-white/[0.03] focus-visible:bg-white/[0.05] [&::-webkit-details-marker]:hidden";

function Chevron() {
  return (
    <ChevronDown
      aria-hidden
      className="size-4 shrink-0 text-ink-subtle transition-transform duration-300 ease-out-expo group-open:rotate-180 motion-reduce:transition-none"
    />
  );
}

/** A folded section inside the panel: a one-line summary that opens to its content. */
function FoldedRow({ title, testId, tone = "plain", children }: { title: string; testId: string; tone?: "plain" | "draft"; children: ReactNode }) {
  return (
    <details
      className={cn("group rounded-2xl border", tone === "draft" ? "border-status-draft/25 bg-status-draft/[0.06]" : "border-line bg-white/[0.02]")}
      data-testid={testId}
    >
      <summary
        className={cn(
          "flex cursor-pointer list-none items-center justify-between gap-3 rounded-2xl px-3.5 py-2 text-sm font-medium outline-none transition-colors duration-200 hover:bg-white/[0.03] focus-visible:bg-white/[0.05] [&::-webkit-details-marker]:hidden",
          tone === "draft" ? "text-status-draft" : "text-ink"
        )}
      >
        <span className="min-w-0">{title}</span>
        <Chevron />
      </summary>
      <div className="space-y-2 border-t border-line px-3.5 py-2.5">{children}</div>
    </details>
  );
}

function ShotButton({ shotId, onOpenShot }: { shotId: string; onOpenShot: (shotId: string) => void }) {
  const { t } = useLanguage();
  return (
    <button
      type="button"
      onClick={() => onOpenShot(shotId)}
      className="rounded-full border border-line px-2.5 py-0.5 text-xs text-ink-muted outline-none transition-colors hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/60"
    >
      {shotLabel(t, shotId)}
    </button>
  );
}

/** A moment that must land: the line or action in the summary; how it lands when opened. */
function MomentRow({ moment, text, shotId, onOpenShot }: { moment: Rc3MustLand; text?: string; shotId?: string; onOpenShot: (shotId: string) => void }) {
  const { t } = useLanguage();
  return (
    <li>
      <details className="group" data-testid={`direction-reading-moment-${moment.beat_id}`}>
        <summary className={SUMMARY}>
          <span className="flex items-center gap-2">
            <span className="min-w-0 flex-1 text-sm font-medium text-ink">{text ?? moment.beat_id}</span>
            <Chevron />
          </span>
          <span className="line-clamp-2 text-xs leading-relaxed text-ink-muted group-open:line-clamp-none">{moment.effect}</span>
        </summary>
        <div className="space-y-3 border-t border-line bg-white/[0.015] px-3.5 py-3">
          <dl className="grid gap-3 md:grid-cols-2">
            <Line label={t("rc3_reading_withhold")} value={moment.withhold} />
            <Line label={t("rc3_reading_one_take")} value={moment.one_take} />
          </dl>
          {shotId && <ShotButton shotId={shotId} onOpenShot={onOpenShot} />}
        </div>
      </details>
    </li>
  );
}

/** One scene: what changes and how tense it is; the contrast and the scene's shots when opened. */
function SceneRow({ scene, shotIds, onOpenShot }: { scene: Rc3ReadingScene; shotIds: string[]; onOpenShot: (shotId: string) => void }) {
  const { t } = useLanguage();
  return (
    <li>
      <details className="group" data-testid={`direction-reading-scene-${scene.scene_id}`}>
        <summary className={SUMMARY}>
          <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-sm font-semibold text-ink" title={scene.scene_id}>
              {sceneLabel(t, scene.scene_id)}
            </span>
            <span className="ml-auto flex items-center gap-2">
              <span className="h-1.5 w-16 shrink-0 overflow-hidden rounded-full bg-white/[0.06]" aria-hidden>
                <span className="block h-full rounded-full bg-brand-strong" style={{ width: `${tensionPercent(scene.tension)}%` }} />
              </span>
              <span className="whitespace-nowrap text-[11px] text-ink-subtle">
                {interpolate(t("rc3_reading_tension_one"), { value: String(scene.tension ?? "–") })}
              </span>
              <Chevron />
            </span>
          </span>
          <span className="line-clamp-2 text-xs leading-relaxed text-ink-muted group-open:line-clamp-none">{scene.turn}</span>
        </summary>
        <div className="space-y-3 border-t border-line bg-white/[0.015] px-3.5 py-3">
          <dl>
            <Line label={t("rc3_reading_contrast")} value={scene.contrast} />
          </dl>
          {shotIds.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_reading_scene_shots")}</span>
              {shotIds.map((shotId) => (
                <ShotButton key={shotId} shotId={shotId} onOpenShot={onOpenShot} />
              ))}
            </div>
          )}
        </div>
      </details>
    </li>
  );
}
