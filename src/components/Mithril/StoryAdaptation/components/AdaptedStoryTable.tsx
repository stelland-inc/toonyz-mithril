"use client";

import { useMemo } from "react";
import { ChevronDown, ChevronRight, ArrowUp, ArrowDown } from "lucide-react";
import { HookTypeBadge } from "./HookTypeBadge";
import { DirectionTypeBadge } from "./DirectionTypeBadge";
import { TimeFrameBadge } from "./TimeFrameBadge";
import { DirectionArchetypeBadge } from "./DirectionArchetypeBadge";
import { DirectionGoalPatternControl } from "./DirectionGoalPatternControl";
import { ClipRow } from "./ClipRow";
import { SceneReasoningPanel } from "./SceneReasoningPanel";
import { useLanguage } from "../../../../contexts/LanguageContext";
import type { AdaptedScene, AdaptedClip, ImportanceRanking, RagReference, DirectionValidationMessage } from "../../services/firestore/types";
import { joinActionScript } from "../../services/firestore/types";
import type { DirectionGoal } from "../../config/directionGrammar";
import { Button } from "@/components/shadcnUI/Button";
import { ReadingText } from "./ReadingText";
import { buildClipPositionMap } from "../utils/clipCallback";

interface AdaptedStoryTableProps {
  scenes: AdaptedScene[];
  expandedScenes: Set<number>;
  onToggleScene: (index: number) => void;
  onSetAllScenes: (next: Set<number>) => void;
  onUpdateClip: (sceneIndex: number, clipIndex: number, patch: Partial<AdaptedClip>) => void;
  onUpdateScene?: (sceneIndex: number, patch: Partial<AdaptedScene>) => void;
  onReorderScene?: (fromIndex: number, toIndex: number) => void;
  references?: RagReference[];
  directionValidation?: DirectionValidationMessage[];
}

/** Normalize a hook label for taxonomy matching: lowercase, trim,
 *  and treat spaces/hyphens as underscores. */
function normalizeHook(s: string | undefined | null): string {
  return (s ?? "").toLowerCase().trim().replace(/[\s-]+/g, "_");
}

export function AdaptedStoryTable({
  scenes,
  expandedScenes,
  onToggleScene,
  onSetAllScenes,
  onUpdateClip,
  onUpdateScene,
  onReorderScene,
  references,
  directionValidation,
}: AdaptedStoryTableProps) {
  const { t } = useLanguage();
  const clipPositions = useMemo(() => buildClipPositionMap(scenes), [scenes]);
  const allExpanded = scenes.length > 0 && scenes.every((_, i) => expandedScenes.has(i));

  const handleToggleAll = () => {
    if (allExpanded) {
      onSetAllScenes(new Set());
    } else {
      onSetAllScenes(new Set(scenes.map((_, i) => i)));
    }
  };

  return (
    <div className="space-y-2">
      {/* Expand / Collapse all */}
      <div className="flex justify-end">
        <Button
          type="button"
          variant="ghost"
          className="h-auto p-0 text-xs font-medium text-[#619CD1] hover:underline hover:bg-transparent"
          onClick={handleToggleAll}
        >
          {allExpanded ? t("story_adaptation_collapse_all") : t("story_adaptation_expand_all")}
        </Button>
      </div>

      {/* Scene list */}
      <div className="space-y-2 rounded-lg border border-gray-200 dark:border-gray-800 overflow-hidden">
        {scenes.map((scene, sceneIndex) => {
          const isExpanded = expandedScenes.has(sceneIndex);
          const clips = scene.clips ?? [];
          const sceneMessages = (directionValidation ?? []).filter(m => m.sceneIndex === sceneIndex);

          // Tier 2 — conformance: match this scene's hookType to an approved
          // taxonomy reference by its normalized hookTypeEn.
          const normalizedHook = normalizeHook(scene.hookType);
          const matchedRef = references?.find(
            (ref) => normalizeHook(ref.hookTypeEn) === normalizedHook,
          );
          const hookDefinition =
            matchedRef && matchedRef.hookDefinition ? matchedRef.hookDefinition : undefined;
          const hookConformant = Boolean(hookDefinition);

          return (
            <div key={sceneIndex} className="border-b border-gray-200 dark:border-gray-800 last:border-b-0">
              {/* Scene header */}
              <div
                role="button"
                tabIndex={0}
                className="w-full flex items-center gap-3 bg-gray-100 px-4 py-3 text-left hover:bg-gray-200 dark:bg-gray-900/60 dark:hover:bg-gray-900/80 transition-colors cursor-pointer"
                onClick={() => onToggleScene(sceneIndex)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onToggleScene(sceneIndex);
                  }
                }}
              >
                {/* Reorder controls */}
                {onReorderScene && (
                  <div className="flex shrink-0 flex-col -my-1">
                    <Button
                      type="button"
                      size="icon"
                      variant="ghost"
                      aria-label={t("story_adaptation_move_scene_up")}
                      className="h-auto w-auto p-0.5 text-gray-400 hover:text-[#619CD1] hover:bg-transparent disabled:cursor-not-allowed disabled:opacity-30 dark:text-gray-500"
                      disabled={sceneIndex === 0}
                      onClick={(e) => {
                        e.stopPropagation();
                        onReorderScene(sceneIndex, sceneIndex - 1);
                      }}
                    >
                      <ArrowUp className="h-3.5 w-3.5" />
                    </Button>
                    <Button
                      type="button"
                      size="icon"
                      variant="ghost"
                      aria-label={t("story_adaptation_move_scene_down")}
                      className="h-auto w-auto p-0.5 text-gray-400 hover:text-[#619CD1] hover:bg-transparent disabled:cursor-not-allowed disabled:opacity-30 dark:text-gray-500"
                      disabled={sceneIndex === scenes.length - 1}
                      onClick={(e) => {
                        e.stopPropagation();
                        onReorderScene(sceneIndex, sceneIndex + 1);
                      }}
                    >
                      <ArrowDown className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                )}

                {/* Expand icon */}
                <span className="shrink-0 text-gray-400 dark:text-gray-500">
                  {isExpanded ? (
                    <ChevronDown className="h-4 w-4" />
                  ) : (
                    <ChevronRight className="h-4 w-4" />
                  )}
                </span>

                {/* Scene number */}
                <span className="shrink-0 font-mono text-xs text-gray-500 dark:text-gray-500">
                  {sceneIndex + 1}
                </span>

                {/* Scene title */}
                <span className="flex-1 text-sm font-semibold text-gray-900 dark:text-gray-100 truncate">
                  <ReadingText text={scene.sceneTitle} />
                </span>

                {/* Badges + clip count */}
                <div className="flex shrink-0 items-center gap-2">
                  <HookTypeBadge
                    hookType={scene.hookType}
                    conformant={hookConformant}
                    title={hookDefinition}
                  />
                  <DirectionTypeBadge scene={scene} />
                  <TimeFrameBadge scene={scene} />
                  {scene.directionArchetype && (
                    <DirectionArchetypeBadge archetype={scene.directionArchetype} />
                  )}
                  {(scene.directionGoal || onUpdateScene) && (
                    <DirectionGoalPatternControl
                      goal={scene.directionGoal}
                      patternId={scene.directionPatternId}
                      onChange={
                        onUpdateScene
                          ? (goal: DirectionGoal, patternId: string) =>
                              onUpdateScene(sceneIndex, { directionGoal: goal, directionPatternId: patternId })
                          : undefined
                      }
                    />
                  )}
                  <span className="rounded-full bg-[#619CD1]/15 px-2 py-0.5 text-[10px] font-semibold text-[#619CD1]">
                    {clips.length}{" "}
                    {clips.length === 1
                      ? t("story_adaptation_clip_singular")
                      : t("story_adaptation_clips_suffix")}
                  </span>
                  {sceneMessages.map((msg, i) => (
                    <span
                      key={i}
                      title={msg.message}
                      className={`rounded-full px-2 py-0.5 text-[10px] font-bold cursor-help ${
                        msg.severity === 'HARD'
                          ? 'bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300'
                          : msg.severity === 'WARNING'
                          ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300'
                          : 'bg-gray-100 text-gray-500 dark:bg-gray-800 dark:text-gray-400'
                      }`}
                    >
                      {msg.severity === 'HARD'
                        ? t("story_adaptation_severity_hard")
                        : msg.severity === 'WARNING'
                          ? t("story_adaptation_severity_warn")
                          : t("story_adaptation_severity_info")}
                    </span>
                  ))}
                </div>
              </div>

              {/* Clip rows — visible when expanded */}
              {isExpanded && (
                <div className="bg-white px-4 py-3 space-y-2 dark:bg-gray-950/40">
                  {/* Scene meta — read-only brief */}
                  {(scene.narrativeBeat || scene.cinematicApproach) && (
                    <div className="rounded bg-gray-50 px-3 py-2 text-xs text-gray-600 dark:bg-gray-800/60 dark:text-gray-400 space-y-0.5">
                      {scene.narrativeBeat && (
                        <p><span className="font-semibold text-gray-500 dark:text-gray-500">{t("story_adaptation_beat")}</span><ReadingText text={scene.narrativeBeat} /></p>
                      )}
                      {scene.cinematicApproach && (
                        <p><span className="font-semibold text-gray-500 dark:text-gray-500">{t("story_adaptation_cinematic")}</span>{scene.cinematicApproach}</p>
                      )}
                    </div>
                  )}

                  {/* Action Script — read-only continuous action-line prose (Pass A).
                      Hidden on legacy scenes where the field is absent/empty. */}
                  {joinActionScript(scene.actionScript).trim() && (
                    <div className="rounded border border-gray-200 bg-gray-50 px-3 py-2 dark:border-gray-800 dark:bg-gray-800/60">
                      <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-500">
                        {t("story_adaptation_action_script")}
                      </div>
                      <p className="whitespace-pre-wrap text-xs leading-relaxed text-gray-700 dark:text-gray-300">
                        {joinActionScript(scene.actionScript)}
                      </p>
                    </div>
                  )}

                  <SceneReasoningPanel
                    scene={scene}
                    onUpdateImportance={
                      onUpdateScene
                        ? (patch: Partial<ImportanceRanking>) =>
                            onUpdateScene(sceneIndex, {
                              importance: { ...(scene.importance ?? { primaryFocus: "" }), ...patch },
                            })
                        : undefined
                    }
                  />

                  {clips.length === 0 ? (
                    <p className="text-xs text-gray-400 dark:text-gray-600">{t("story_adaptation_no_clips")}</p>
                  ) : (
                    clips.map((clip, clipIndex) => (
                      <ClipRow
                        key={clipIndex}
                        clip={clip}
                        number={clipIndex + 1}
                        clipPositions={clipPositions}
                        onChange={(patch) => onUpdateClip(sceneIndex, clipIndex, patch)}
                      />
                    ))
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
