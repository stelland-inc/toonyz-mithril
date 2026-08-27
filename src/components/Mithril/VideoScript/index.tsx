"use client";

import { useEffect, useState } from "react";
import { ArrowLeft, ChevronDown, ChevronRight, Film } from "lucide-react";
import { useMithril } from "../MithrilContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { useProject } from "@/contexts/ProjectContext";
import SeriesGuidePanel from "./SeriesGuidePanel";
import { getStageIdByKey } from "../config/projectTypes";
import { joinActionScript } from "../services/firestore/types";
import type { AdaptedScene, EpisodeVideoScriptScene } from "../services/firestore/types";

/**
 * Video Script (issue #709, spec docs/video-script-architecture-spec.md §3.5).
 *
 * Reader for Part B (Episode Video Script) of the story-adaptation document, with
 * the Series Video Guide (#702, Part A) above it and per-scene shot breakdowns
 * (#705, Part C) inside it. Hard-depends only on #704 (scenes always exist once
 * story adaptation has run); the guide and shot-plan sections are additive and are
 * omitted entirely when absent rather than stubbed — both ship behind default-OFF
 * flags, so "absent" is the normal state, not a degraded one.
 */

interface ShotPlanShot {
  shotId: string;
  size: string | null;
  durationSec: number | null;
  content: string | null;
  transitionOut: string | null;
}

// Joins on the EVS scene's own sceneId when present. Legacy docs (written before
// sceneId landed) fall back to recomputing the shot plan's format from
// app/core/clip_splitting.py: `S{index+1:02d}` (S01, S02, ...).
function shotsForScene(
  shotPlan: { sceneId: string; shots: ShotPlanShot[] }[] | undefined,
  sceneIndex: number,
  evsSceneId: string | undefined
): ShotPlanShot[] {
  if (!shotPlan) return [];
  const sceneId = evsSceneId ?? `S${String(sceneIndex + 1).padStart(2, "0")}`;
  return shotPlan.find((entry) => entry.sceneId === sceneId)?.shots ?? [];
}

function ScenePanel({
  scene,
  evsScene,
  sceneIndex,
  shots,
  isExpanded,
  onToggle,
}: {
  scene: AdaptedScene;
  evsScene: EpisodeVideoScriptScene | undefined;
  sceneIndex: number;
  shots: ShotPlanShot[];
  isExpanded: boolean;
  onToggle: () => void;
}) {
  const { t } = useLanguage();
  // Prefer the server-computed EVS projection; fall back to the raw scene fields
  // for legacy docs written before #704 shipped (episodeVideoScript absent).
  const purpose = evsScene?.purpose ?? scene.scenePurpose;
  const directingIntent = evsScene?.directingIntent ?? scene.directingIntent;
  const emotion = evsScene?.emotion ?? scene.emotion;
  const rhythm = evsScene?.rhythm ?? scene.rhythm;
  const cameraStrategy = evsScene?.cameraStrategy ?? scene.cinematicApproach;
  const actionScript = evsScene?.actionScript ?? (scene.actionScript ? [joinActionScript(scene.actionScript)] : []);
  const dialogue = evsScene?.dialogue ?? [];

  return (
    <div className="rounded-lg border border-gray-200 bg-white dark:border-gray-800 dark:bg-gray-900">
      <button
        type="button"
        onClick={onToggle}
        className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left"
      >
        <div className="flex items-center gap-2 min-w-0">
          {isExpanded ? (
            <ChevronDown className="h-4 w-4 shrink-0 text-gray-400" />
          ) : (
            <ChevronRight className="h-4 w-4 shrink-0 text-gray-400" />
          )}
          <span className="truncate text-sm font-semibold text-gray-900 dark:text-gray-100">
            {sceneIndex + 1}. {scene.sceneTitle}
          </span>
        </div>
        {purpose && (
          <span className="shrink-0 rounded-full bg-purple-50 px-2 py-0.5 text-[11px] font-medium text-purple-700 dark:bg-purple-950 dark:text-purple-300">
            {purpose}
          </span>
        )}
      </button>

      {isExpanded && (
        <div className="space-y-4 border-t border-gray-100 px-4 py-4 dark:border-gray-800">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {directingIntent && (
              <Field label={t("video_script_directing_intent")} value={directingIntent} />
            )}
            {emotion && <Field label={t("video_script_emotion")} value={emotion} />}
            {rhythm && <Field label={t("video_script_rhythm")} value={rhythm} />}
            {cameraStrategy && <Field label={t("video_script_camera_strategy")} value={cameraStrategy} />}
          </div>

          {actionScript.length > 0 && (
            <div>
              <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-500">
                {t("video_script_action_script")}
              </div>
              <ol className="space-y-1 pl-4 text-sm text-gray-700 dark:text-gray-300">
                {actionScript.map((beat, i) => (
                  <li key={i} className="list-decimal leading-relaxed">
                    {beat}
                  </li>
                ))}
              </ol>
            </div>
          )}

          {dialogue.length > 0 && (
            <div>
              <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-500">
                {t("video_script_dialogue")}
              </div>
              <div className="space-y-1.5">
                {dialogue.map((line, i) => (
                  <div key={i} className="flex gap-2 text-sm">
                    <span className="w-14 shrink-0 text-xs tabular-nums text-gray-400">
                      {line.timing.toFixed(1)}s
                    </span>
                    <span className="font-medium text-gray-800 dark:text-gray-200">{line.character}:</span>
                    <span className="text-gray-700 dark:text-gray-300">{line.line}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Shot breakdown (§7 Part C). #808 made the shot plan dense — every scene with
              clips carries one shot per clip, whether or not clip splitting ran — so this
              renders for every scene on a freshly adapted document. Still guarded: legacy
              documents adapted before #808 hold a sparse plan and scenes missing from it
              render without a breakdown. */}
          {shots.length > 0 && (
            <div>
              <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-500">
                {t("video_script_shot_breakdown")}
              </div>
              <div className="overflow-x-auto rounded border border-gray-100 dark:border-gray-800">
                <table className="w-full text-left text-xs">
                  <thead className="bg-gray-50 text-gray-500 dark:bg-gray-800/60 dark:text-gray-400">
                    <tr>
                      <th className="px-2 py-1.5 font-medium">{t("video_script_shot")}</th>
                      <th className="px-2 py-1.5 font-medium">{t("video_script_size")}</th>
                      <th className="px-2 py-1.5 font-medium">{t("video_script_duration")}</th>
                      <th className="px-2 py-1.5 font-medium">{t("video_script_content")}</th>
                      <th className="px-2 py-1.5 font-medium">{t("video_script_transition")}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100 dark:divide-gray-800">
                    {shots.map((shot) => (
                      <tr key={shot.shotId}>
                        <td className="px-2 py-1.5 font-medium text-gray-700 dark:text-gray-300">{shot.shotId}</td>
                        <td className="px-2 py-1.5 text-gray-600 dark:text-gray-400">{shot.size ?? "—"}</td>
                        <td className="px-2 py-1.5 text-gray-600 dark:text-gray-400">
                          {shot.durationSec != null ? `${shot.durationSec}s` : "—"}
                        </td>
                        <td className="px-2 py-1.5 text-gray-600 dark:text-gray-400">{shot.content ?? "—"}</td>
                        <td className="px-2 py-1.5 text-gray-600 dark:text-gray-400">{shot.transitionOut ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {!directingIntent && !emotion && !rhythm && !cameraStrategy && actionScript.length === 0 && dialogue.length === 0 && shots.length === 0 && (
            <p className="text-xs italic text-gray-400 dark:text-gray-500">
              {t("video_script_no_fields")}
            </p>
          )}
        </div>
      )}
    </div>
  );
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-[11px] font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-500">
        {label}
      </div>
      <div className="text-sm text-gray-700 dark:text-gray-300">{value}</div>
    </div>
  );
}

export default function VideoScript() {
  const {
    storyAdaptation,
    getStoryPartIndices,
    setStoryAdaptationActivePartIndex,
    setCurrentStage,
    projectType,
    previousStage,
  } = useMithril();
  const { currentProject, currentProjectId } = useProject();
  const { t } = useLanguage();

  // #709: this is a `visibility: 'tool'` stage — absent from the stepper, so there is
  // no way back except an explicit link. Prefer wherever the user actually came from
  // (MithrilContext tracks it for exactly this), falling back to the stage that
  // produced this document when arriving directly by URL.
  const storyAdaptationStageId = getStageIdByKey(projectType, 'story-adaptation');
  const backStageId = previousStage ?? storyAdaptationStageId;

  const partIndices = getStoryPartIndices();
  const [selectedPartIndex, setSelectedPartIndex] = useState(storyAdaptation.activePartIndex);
  const [expandedScenes, setExpandedScenes] = useState<Set<number>>(new Set([0]));

  useEffect(() => {
    setSelectedPartIndex(storyAdaptation.activePartIndex);
  }, [storyAdaptation.activePartIndex]);

  const part = storyAdaptation.parts[selectedPartIndex] ?? storyAdaptation.result;
  const scenes = part?.adaptedScenes ?? [];
  const evs = part?.episodeVideoScript;

  const toggleScene = (index: number) => {
    setExpandedScenes((prev) => {
      const next = new Set(prev);
      if (next.has(index)) next.delete(index);
      else next.add(index);
      return next;
    });
  };

  const handlePartChange = (index: number) => {
    setSelectedPartIndex(index);
    setStoryAdaptationActivePartIndex(index);
  };

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-6 p-4">
      <section className="rounded-xl border border-gray-200 bg-white shadow-sm dark:border-gray-800 dark:bg-gray-900">
        <div className="flex flex-col gap-3 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              {backStageId !== undefined && backStageId !== null && (
                <button
                  type="button"
                  onClick={() => setCurrentStage(backStageId)}
                  className="flex items-center gap-1 rounded px-2 py-1 text-xs font-medium text-gray-600 transition-colors hover:bg-gray-100 dark:text-gray-400 dark:hover:bg-gray-800"
                  title={t("video_script_back_title")}
                >
                  <ArrowLeft className="h-3.5 w-3.5" />
                  {t("video_script_back")}
                </button>
              )}
              <Film className="h-4 w-4 text-gray-400" />
              <h3 className="text-base font-semibold text-gray-900 dark:text-gray-100">{t("video_script_title")}</h3>
            </div>
            {partIndices.length > 1 && (
              <select
                className="rounded-md border border-gray-300 bg-white px-2 py-1 text-xs text-gray-700 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-200"
                value={selectedPartIndex}
                onChange={(e) => handlePartChange(Number(e.target.value))}
              >
                {partIndices.map((index) => (
                  <option key={index} value={index}>
                    {t("video_script_part_prefix")} {index + 1}
                  </option>
                ))}
              </select>
            )}
          </div>
          <p className="text-sm text-gray-600 dark:text-gray-400">
            {t("video_script_description")}
          </p>
        </div>
      </section>

      {/* Part A — series-wide, above the scenes it governs (§3.5). Renders nothing
          when the project has no seriesId or the series has no frozen guide. */}
      <SeriesGuidePanel seriesId={currentProject?.seriesId} projectId={currentProjectId} />

      {scenes.length === 0 && (
        <div className="rounded-lg border border-gray-200 bg-gray-50 px-3 py-2 text-sm text-gray-700 dark:border-gray-800 dark:bg-gray-900/60 dark:text-gray-300">
          <span>{t("video_script_no_adaptation")}</span>
        </div>
      )}

      {scenes.length > 0 && (evs?.episodeGoal || evs?.emotionCurve) && (
        <section className="rounded-xl border border-gray-200 bg-white shadow-sm dark:border-gray-800 dark:bg-gray-900">
          <div className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-2">
            {evs?.episodeGoal && <Field label={t("video_script_episode_goal")} value={evs.episodeGoal} />}
            {evs?.emotionCurve && <Field label={t("video_script_emotion_curve")} value={evs.emotionCurve} />}
          </div>
        </section>
      )}

      {scenes.length > 0 && (
        <div className="flex flex-col gap-2">
          {scenes.map((scene, i) => (
            <ScenePanel
              key={i}
              scene={scene}
              evsScene={evs?.scenes[i]}
              sceneIndex={i}
              shots={shotsForScene(part?.shotPlan, i, evs?.scenes[i]?.sceneId)}
              isExpanded={expandedScenes.has(i)}
              onToggle={() => toggleScene(i)}
            />
          ))}
        </div>
      )}
    </div>
  );
}
