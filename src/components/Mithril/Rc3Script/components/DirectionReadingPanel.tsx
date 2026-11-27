"use client";

import { ArrowRight, Film, HelpCircle, Sparkles, Star, Wand2 } from "lucide-react";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { Rc3Direction, Rc3MustLand, Rc3ReadingScene } from "../../services/firestore/types";
import type { useEditorDraft } from "../hooks/useEditorDraft";
import { sceneLabel, shotLabel, shotShortLabel } from "../utils/shotLabels";
import { READING_VERSION, editorProblemLabel, shotsOfScene, tensionPercent, withoutIds } from "../utils/directionReading";

interface PanelProps {
  direction: Rc3Direction;
  beatTexts: Record<string, string>;
  /** Opens a shot in the shot view. */
  onOpenShot: (shotId: string) => void;
}

/**
 * Step 4 direction reading (STEP4_FINAL_QUALITY_REPORT.md): the AI's short reading of the episode, in a view of its own.
 * Read-only: the PD approves the shots, not the reading. Rendered only for a direction made with the reading on.
 *
 * Read top to bottom it answers: what the viewer wonders, how the scenes move, what must land, and the last image. What
 * code noticed about it is in the review, with everything else to look at.
 */
export function DirectionReadingPanel({ direction, beatTexts, onOpenShot }: PanelProps) {
  const { t } = useLanguage();
  const reading = direction.reading ?? null;
  const current = reading !== null && reading.version >= READING_VERSION;
  const scenes = current ? reading?.scenes ?? [] : [];
  const moments = current ? reading?.must_land ?? [] : [];
  const shotOfBeat = (beat: string) => direction.direction?.shots.find((shot) => shot.primary_beat_ids.includes(beat))?.shot_id;

  return (
    <section className="space-y-8 rounded-2xl border border-line bg-surface-raised/40 px-4 py-5 sm:px-6 sm:py-6" aria-label={t("rc3_reading_title")} data-testid="direction-reading">
      <header className="space-y-1">
        <h3 className="text-base font-semibold text-ink">{t("rc3_reading_title")}</h3>
        <p className="max-w-[46rem] text-sm leading-relaxed text-ink-muted">{t("rc3_reading_ai_note")}</p>
      </header>

      {!reading?.viewer_question && (
        <p className="text-sm text-status-draft" data-testid="direction-reading-missing">
          {t(reading && !current ? "rc3_reading_old_format" : "rc3_reading_missing")}
        </p>
      )}

      {current && reading?.viewer_question && (
        <dl className="grid gap-6 lg:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]" data-testid="direction-reading-story">
          <div className="min-w-0 border-l-2 border-brand-strong pl-4">
            <dt className="flex items-center gap-2 text-sm font-medium text-ink-muted">
              <HelpCircle aria-hidden className="size-4 text-brand-strong" />
              {t("rc3_reading_question")}
            </dt>
            <dd className="mt-2 max-w-[38rem] text-balance text-lg font-semibold leading-relaxed text-ink">{reading.viewer_question}</dd>
          </div>
          {reading.last_image && (
            <div className="min-w-0 border-l-2 border-line-strong pl-4">
              <dt className="flex items-center gap-2 text-sm font-medium text-ink-muted">
                <Film aria-hidden className="size-4 text-brand-strong" />
                {t("rc3_reading_last_image")}
              </dt>
              <dd className="mt-2 text-[15px] leading-[1.7] text-ink">{reading.last_image}</dd>
            </div>
          )}
        </dl>
      )}

      {scenes.length > 0 && (
        <section className="space-y-3" aria-label={t("rc3_reading_arc")} data-testid="direction-reading-scenes">
          <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
            <h4 className="flex items-center gap-2 text-sm font-semibold text-ink">
              <Sparkles aria-hidden className="size-4 text-brand-strong" />
              {t("rc3_reading_arc")}
            </h4>
            <p className="text-xs text-ink-muted">{t("rc3_reading_tension_hint")}</p>
          </div>
          <ol className="grid gap-3 md:grid-cols-2">
            {scenes.map((scene) => (
              <SceneCard key={scene.scene_id} scene={scene} shotIds={shotsOfScene(direction, scene.scene_id)} onOpenShot={onOpenShot} />
            ))}
          </ol>
        </section>
      )}

      {moments.length > 0 && (
        <section className="space-y-3" aria-label={t("rc3_reading_must_land")} data-testid="direction-reading-moments">
          <h4 className="flex items-center gap-2 text-sm font-semibold text-ink">
            <Star aria-hidden className="size-4 text-brand-strong" />
            {t("rc3_reading_must_land")}
          </h4>
          <ol className="divide-y divide-line border-y border-line">
            {moments.map((moment) => (
              <MomentRow key={moment.beat_id} moment={moment} text={beatTexts[moment.beat_id]} shotId={shotOfBeat(moment.beat_id)} onOpenShot={onOpenShot} />
            ))}
          </ol>
        </section>
      )}
    </section>
  );
}

function OpenShot({ shotId, onOpenShot }: { shotId: string; onOpenShot: (shotId: string) => void }) {
  const { t } = useLanguage();
  return (
    <button
      type="button"
      onClick={() => onOpenShot(shotId)}
      className="inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-line px-2.5 text-[13px] font-medium text-ink outline-none transition-colors hover:border-brand-strong/50 hover:bg-brand/10 focus-visible:ring-2 focus-visible:ring-brand-strong/60"
    >
      {shotLabel(t, shotId)}
      <ArrowRight aria-hidden className="size-3.5 text-brand-strong" />
    </button>
  );
}

/** A scene's place in the story: how tense it is, what changes in it, what sets it apart, and its shots. */
function SceneCard({ scene, shotIds, onOpenShot }: { scene: Rc3ReadingScene; shotIds: string[]; onOpenShot: (shotId: string) => void }) {
  const { t } = useLanguage();
  return (
    <li className="flex min-w-0 flex-col gap-3 rounded-xl border border-line bg-white/[0.02] px-4 py-4" data-testid={`direction-reading-scene-${scene.scene_id}`}>
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5">
        <h5 className="text-sm font-semibold text-ink" title={scene.scene_id}>
          {sceneLabel(t, scene.scene_id)}
        </h5>
        <span className="flex items-center gap-2 text-xs text-ink-muted">
          <span aria-hidden className="h-1.5 w-16 overflow-hidden rounded-full bg-white/[0.1]">
            <span className="block h-full rounded-full bg-brand-strong" style={{ width: `${tensionPercent(scene.tension)}%` }} />
          </span>
          <span>{interpolate(t("rc3_reading_tension_one"), { value: String(scene.tension ?? "–") })}</span>
        </span>
      </div>
      <dl className="space-y-3">
        <div>
          <dt className="text-xs font-medium text-ink-muted">{t("rc3_reading_turn")}</dt>
          <dd className="mt-1 text-[15px] leading-[1.65] text-ink">{scene.turn}</dd>
        </div>
        <div>
          <dt className="text-xs font-medium text-ink-muted">{t("rc3_reading_contrast")}</dt>
          <dd className="mt-1 text-sm leading-[1.65] text-ink-muted">{scene.contrast}</dd>
        </div>
      </dl>
      {shotIds.length > 0 && (
        <div className="mt-auto flex flex-wrap items-center gap-1.5 pt-1">
          <span className="mr-1 text-xs text-ink-muted">{t("rc3_reading_scene_shots")}</span>
          {shotIds.map((shotId) => (
            <button
              key={shotId}
              type="button"
              onClick={() => onOpenShot(shotId)}
              aria-label={shotLabel(t, shotId)}
              className="inline-flex h-8 min-w-11 items-center justify-center rounded-lg border border-line px-2 text-[13px] font-medium tabular-nums text-ink-muted outline-none transition-colors hover:border-brand-strong/50 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/60"
            >
              {shotShortLabel(shotId)}
            </button>
          ))}
        </div>
      )}
    </li>
  );
}

/** A moment that must land: the line or action, the effect wanted, what is held back before it, and how one clip holds it. */
function MomentRow({ moment, text, shotId, onOpenShot }: { moment: Rc3MustLand; text?: string; shotId?: string; onOpenShot: (shotId: string) => void }) {
  const { t } = useLanguage();
  return (
    <li className="grid gap-x-6 gap-y-3 py-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]" data-testid={`direction-reading-moment-${moment.beat_id}`}>
      <div className="min-w-0 space-y-2.5">
        <p className="text-[15px] font-semibold leading-relaxed text-ink">{text ?? moment.beat_id}</p>
        <p className="text-sm leading-relaxed text-ink-muted">{moment.effect}</p>
        {shotId && <OpenShot shotId={shotId} onOpenShot={onOpenShot} />}
      </div>
      <dl className="min-w-0 space-y-3">
        <div>
          <dt className="text-xs font-medium text-ink-muted">{t("rc3_reading_withhold")}</dt>
          <dd className="mt-1 text-sm leading-[1.65] text-ink">{moment.withhold}</dd>
        </div>
        <div>
          <dt className="text-xs font-medium text-ink-muted">{t("rc3_reading_one_take")}</dt>
          <dd className="mt-1 text-sm leading-[1.65] text-ink">{moment.one_take}</dd>
        </div>
      </dl>
    </li>
  );
}

/**
 * Step 4 editor pass: what the second look changed in the draft, shot by shot. The PD approves the edited shots; the first
 * version is in the call's record. Says so plainly when the edit was not used.
 */
export function DirectionEditorNotes({ direction, onOpenShot }: Pick<PanelProps, "direction" | "onOpenShot">) {
  const { t } = useLanguage();
  const pass = direction.editorPass;
  if (!pass) return null;
  if (pass.outcome !== "edited") {
    return (
      <p className="rounded-xl border border-line bg-white/[0.02] px-4 py-3 text-sm text-ink-muted" data-testid="direction-editor-kept">
        {t("rc3_editor_kept_draft")}
      </p>
    );
  }
  if (pass.review.length === 0) {
    return (
      <p className="rounded-xl border border-line bg-white/[0.02] px-4 py-3 text-sm text-ink-muted" data-testid="direction-editor-clean">
        {t("rc3_editor_clean")}
      </p>
    );
  }
  return (
    <section className="space-y-4 rounded-2xl border border-line bg-surface-raised/40 px-4 py-5 sm:px-6" data-testid="direction-editor-notes">
      <header className="space-y-1">
        <h3 className="flex items-center gap-2 text-base font-semibold text-ink">
          <Wand2 aria-hidden className="size-4 text-brand-strong" />
          {interpolate(t("rc3_editor_title_count"), { count: String(pass.review.length) })}
        </h3>
        <p className="max-w-[46rem] text-sm leading-relaxed text-ink-muted">{t("rc3_editor_note")}</p>
      </header>
      <ol className="divide-y divide-line border-t border-line">
        {pass.review.map((item, index) => (
          <li key={`${item.shot_id}-${index}`} className="grid gap-x-5 gap-y-1.5 py-3.5 sm:grid-cols-[8.5rem_minmax(0,1fr)]">
            <button
              type="button"
              onClick={() => onOpenShot(item.shot_id)}
              className="inline-flex min-h-7 items-center justify-self-start rounded text-sm font-semibold text-brand-strong outline-none hover:underline focus-visible:ring-2 focus-visible:ring-brand-strong/60"
            >
              {shotLabel(t, item.shot_id)}
            </button>
            <div className="min-w-0 space-y-1 text-sm leading-relaxed">
              <p className="font-medium text-ink">{editorProblemLabel(t, item.problem)}</p>
              <p className="text-ink-muted">{withoutIds(item.fix)}</p>
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}

/** The two versions at a glance: how many shots stayed, changed, were added or dropped. Read only when asked for. */
export function DirectionDraftSummary({ direction, draft, onOpenShot }: Pick<PanelProps, "direction" | "onOpenShot"> & { draft: ReturnType<typeof useEditorDraft> }) {
  const { t } = useLanguage();
  if (direction.editorPass?.outcome !== "edited") return null;
  const { comparison } = draft;
  const list = (kind: "changed" | "added") => Object.entries(comparison?.shots ?? {}).filter(([, change]) => change.kind === kind).map(([id]) => id);
  return (
    <section className="space-y-4 rounded-2xl border border-line bg-surface-raised/40 px-4 py-5 sm:px-6" data-testid="direction-draft-summary">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <h3 className="text-base font-semibold text-ink">{t("rc3_draft_title")}</h3>
          <p className="max-w-[46rem] text-sm leading-relaxed text-ink-muted">{t(draft.state === "unavailable" ? "rc3_draft_unavailable" : "rc3_draft_note")}</p>
        </div>
        {(draft.state === "idle" || draft.state === "failed") && (
          <Button variant="outline" size="sm" onClick={draft.load}>
            {t("rc3_draft_compare")}
          </Button>
        )}
      </header>
      {draft.state === "loading" && <p className="text-sm text-ink-muted">{t("rc3_draft_loading")}</p>}
      {draft.state === "failed" && <p className="text-sm text-status-draft">{t("rc3_draft_failed")}</p>}
      {comparison && (
        <>
          <p className="text-sm text-ink">
            {interpolate(t("rc3_draft_counts"), {
              changed: String(comparison.counts.changed),
              added: String(comparison.counts.added),
              removed: String(comparison.counts.removed),
              same: String(comparison.counts.same),
            })}
          </p>
          {(["changed", "added"] as const).map((kind) =>
            list(kind).length > 0 ? (
              <div key={kind} className="flex flex-wrap items-center gap-2">
                <span className="text-xs text-ink-muted">{t(kind === "changed" ? "rc3_draft_changed_shots" : "rc3_draft_added_shots")}</span>
                {list(kind).map((id) => (
                  <OpenShot key={id} shotId={id} onOpenShot={onOpenShot} />
                ))}
              </div>
            ) : null
          )}
          {comparison.removed.length > 0 && (
            <div className="space-y-1.5">
              <p className="text-xs text-ink-muted">{t("rc3_draft_removed_shots")}</p>
              <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed text-ink-muted">
                {comparison.removed.map((shot) => (
                  <li key={shot.shotId}>{shot.purpose}</li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </section>
  );
}
