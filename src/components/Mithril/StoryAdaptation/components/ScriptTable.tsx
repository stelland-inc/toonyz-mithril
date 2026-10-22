"use client";

import { useMemo } from "react";
import { ChevronDown, ChevronRight, ArrowUp, ArrowDown, Trash2 } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { SceneDetailPanel } from "./SceneDetailPanel";
import { HookTypeBadge } from "./HookTypeBadge";
import { CallbackBadge } from "./CallbackBadge";
import { TimeFrameBadge } from "./TimeFrameBadge";
import { HookCallbackBadge, OutOfPartBadge, SourceOrderBadge, SourceOrderSummary } from "./SourceOrderBadge";
import { callbackTargets, findDisplacedSceneUids, findHookWithoutNewMeaning, findOutOfPartScenes } from "../utils/sourceOrder";
import { buildHookHints, findHookWarnings } from "../utils/hookLabels";
import { HookHintLine, HookLabelWarning } from "./HookLabelNotices";
import { DirectionArchetypeBadge } from "./DirectionArchetypeBadge";
import { DirectionGoalPatternControl } from "./DirectionGoalPatternControl";
import { ScenePlaceBadge } from "./ScenePlaceBadge";
import { ScenePlaceControl } from "./ScenePlaceControl";
import { placeName, scenePlaceState } from "../utils/scenePlace";
import type {
  AdaptationHookCheck,
  AdaptationOrderLint,
  AdaptationPlaceContext,
  AdaptedScene,
  AdaptedClip,
  DirectionValidationMessage,
  RagReference,
} from "../../services/firestore/types";
import type { DirectionGoal } from "../../config/directionGrammar";
import { Button } from "@/components/shadcnUI/Button";
import { ReadingText } from "./ReadingText";
import { findGlossaryIds, splitGlossaryIds } from "../../shared/glossaryIds";

/** Normalize a hook label for taxonomy matching: lowercase, trim,
 *  and treat spaces/hyphens as underscores. */
function normalizeHook(s: string | undefined | null): string {
  return (s ?? "").toLowerCase().trim().replace(/[\s-]+/g, "_");
}

interface ScriptTableProps {
  scenes: AdaptedScene[];
  /** Scene whose detail panel is open, or null when every scene shows its clips. */
  openSceneIndex: number | null;
  onToggleScene: (index: number) => void;
  onSaveSceneClips: (index: number, clips: AdaptedClip[]) => void | Promise<void>;
  onUpdateScene?: (index: number, patch: Partial<AdaptedScene>) => void;
  onReorderScene?: (fromIndex: number, toIndex: number) => void;
  /** Optional so the read-only consumers of the sibling AdaptedStoryTable surface
   *  show no delete affordance. The handler owns the confirmation. */
  onDeleteScene?: (sceneIndex: number) => void;
  directionValidation?: DirectionValidationMessage[];
  /** Approved-hook taxonomy; a match marks the badge as conformant. */
  references?: RagReference[];
  /** #944: source-order lint of the AI draft. Warn-only; the flag is recomputed from the current order. */
  orderLint?: AdaptationOrderLint | null;
  /** #950: the backend hook check; the hook-callback badge shows only when it carries `hookCallback` (v16+). */
  hookCheck?: AdaptationHookCheck | null;
  /** #970: the place this part starts in; the place badge and select read it. Without it, or on a
   *  draft with no place data, neither shows. */
  placeContext?: AdaptationPlaceContext | null;
  /** #945: edit `hookType` (re-derives tier + clip lengths). Without it the badge is read-only. */
  onChangeHookType?: (index: number, hookType: AdaptedScene["hookType"]) => void;
  /** #945: scene uids a move put at, or took from, position 1; they get a one-line hint. */
  hintSceneUids?: ReadonlySet<string>;
  onDismissHint?: (sceneUid: string) => void;
}

/**
 * 스크립트 table (#594 STEP2): 클립 / 스토리 / 대사 columns with a header row per
 * scene. Clicking a scene header swaps that scene's clip rows for the
 * scene-detail editor; the other scenes stay as they are.
 *
 * This is the only script surface on the stage — the per-clip editor it
 * replaced rendered the same scenes and clips a second time.
 */
export function ScriptTable({
  scenes,
  openSceneIndex,
  onToggleScene,
  onSaveSceneClips,
  onUpdateScene,
  onReorderScene,
  onDeleteScene,
  directionValidation,
  references,
  orderLint,
  hookCheck,
  placeContext,
  onChangeHookType,
  hintSceneUids,
  onDismissHint,
}: ScriptTableProps) {
  const { t } = useLanguage();
  const callbackScenes = useMemo(() => callbackTargets(scenes), [scenes]);
  const displacedUids = useMemo(() => findDisplacedSceneUids(orderLint, scenes), [orderLint, scenes]);
  const outOfPart = useMemo(() => findOutOfPartScenes(orderLint, scenes), [orderLint, scenes]);
  const hookWarnings = useMemo(() => findHookWarnings(scenes), [scenes]);
  const hookNoMeaningUid = useMemo(
    () => findHookWithoutNewMeaning(orderLint, scenes, hookCheck),
    [orderLint, scenes, hookCheck],
  );
  const hookHints = useMemo(
    () => (hintSceneUids ? buildHookHints(scenes, hintSceneUids) : new Map()),
    [scenes, hintSceneUids],
  );

  // #939: clips whose dialogue still holds a glossary ID (live, not the persisted record).
  // Dialogue only — the table has no thought column, so a thought-only leak could be
  // counted here but never found; ClipRow / SceneDetailPanel warn on thoughts.
  const leakingClips = scenes.reduce(
    (n, scene) =>
      n + (scene.clips ?? []).filter((c) => findGlossaryIds(c.dialogue).length > 0).length,
    0,
  );

  return (
    <div className="overflow-hidden rounded-lg border border-gray-200 dark:border-gray-800">
      {leakingClips > 0 && (
        <p role="status" className="bg-amber-50 px-3 py-1.5 text-xs text-amber-700 dark:bg-amber-950/30 dark:text-amber-400">
          {t("story_adaptation_glossary_id_count").replace("{count}", String(leakingClips))}
        </p>
      )}
      <SourceOrderSummary count={displacedUids.size} />
      <HookLabelWarning warnings={hookWarnings} />
      {/* Column header */}
      <div className="flex bg-gray-100 text-sm font-medium text-gray-700 dark:bg-gray-900/60 dark:text-gray-300">
        <div className="w-16 shrink-0 border-r border-gray-200 px-2 py-2 text-center dark:border-gray-800">
          {t("story_adaptation_col_clip")}
        </div>
        <div className="flex-1 border-r border-gray-200 px-3 py-2 text-center dark:border-gray-800">
          {t("story_adaptation_col_story")}
        </div>
        <div className="flex-1 px-3 py-2 text-center">
          {t("story_adaptation_col_dialogue")}
        </div>
      </div>

      {scenes.map((scene, sceneIndex) => {
        const isOpen = openSceneIndex === sceneIndex;
        const clips = scene.clips ?? [];
        const sceneMessages = (directionValidation ?? []).filter((m) => m.sceneIndex === sceneIndex);
        const placeState = scenePlaceState(scene, placeContext);

        // Tier 2 — conformance: match this scene's hookType to an approved
        // taxonomy reference by its normalized hookTypeEn.
        const matchedRef = references?.find(
          (ref) => normalizeHook(ref.hookTypeEn) === normalizeHook(scene.hookType),
        );
        const hookDefinition = matchedRef?.hookDefinition || undefined;

        return (
          <div key={sceneIndex} className="border-t border-gray-200 dark:border-gray-800">
            {/* Scene header */}
            <div
              role="button"
              tabIndex={0}
              aria-expanded={isOpen}
              className="flex cursor-pointer items-center gap-2 bg-gray-50 px-3 py-2.5 transition-colors hover:bg-gray-100 dark:bg-gray-900/40 dark:hover:bg-gray-900/70"
              onClick={() => onToggleScene(sceneIndex)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onToggleScene(sceneIndex);
                }
              }}
            >
              {onReorderScene && (
                <div className="-my-1 flex shrink-0 flex-col">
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

              {onDeleteScene && (
                <Button
                  type="button"
                  size="icon"
                  variant="ghost"
                  aria-label={t("story_adaptation_delete_scene")}
                  className="h-auto w-auto p-0.5 shrink-0 text-gray-400 hover:text-red-500 hover:bg-transparent dark:text-gray-500"
                  onClick={(e) => {
                    e.stopPropagation();
                    onDeleteScene(sceneIndex);
                  }}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              )}

              <span className="shrink-0 text-gray-500 dark:text-gray-400">
                {isOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
              </span>

              <span className="flex-1 truncate text-sm font-bold text-gray-900 dark:text-gray-100">
                {t("story_adaptation_scene")} {sceneIndex + 1}: <ReadingText text={scene.sceneTitle} />
              </span>

              <div className="flex shrink-0 items-center gap-2">
                <HookTypeBadge
                  hookType={scene.hookType}
                  conformant={Boolean(hookDefinition)}
                  title={hookDefinition}
                  onChange={onChangeHookType ? (next) => onChangeHookType(sceneIndex, next) : undefined}
                />
                <TimeFrameBadge scene={scene} />
                <CallbackBadge scene={scene} targets={callbackScenes} scenes={scenes} />
                {scene.sceneUid && displacedUids.has(scene.sceneUid) && <SourceOrderBadge />}
                {scene.sceneUid && outOfPart.has(scene.sceneUid) && <OutOfPartBadge partIndex={outOfPart.get(scene.sceneUid) as number} />}
                {scene.sceneUid && scene.sceneUid === hookNoMeaningUid && <HookCallbackBadge />}
                {(placeState === "outside" || placeState === "none") && (
                  <ScenePlaceBadge state={placeState} place={scene.placeId ? placeName(scene.placeId, placeContext) : undefined} />
                )}
                {onUpdateScene && placeContext && placeState !== "unknown" && (
                  <ScenePlaceControl
                    placeId={scene.placeId}
                    placeContext={placeContext}
                    onChange={(patch) => onUpdateScene(sceneIndex, patch)}
                  />
                )}
                {(scene.directionArchetype || onUpdateScene) && (
                  <DirectionArchetypeBadge
                    archetype={scene.directionArchetype}
                    onChange={
                      onUpdateScene
                        ? (next) => onUpdateScene(sceneIndex, { directionArchetype: next })
                        : undefined
                    }
                  />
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
                    className={`cursor-help rounded-full px-2 py-0.5 text-[10px] font-bold ${
                      msg.severity === "HARD"
                        ? "bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300"
                        : msg.severity === "WARNING"
                          ? "bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300"
                          : "bg-gray-100 text-gray-500 dark:bg-gray-800 dark:text-gray-400"
                    }`}
                  >
                    {msg.severity === "HARD"
                      ? t("story_adaptation_severity_hard")
                      : msg.severity === "WARNING"
                        ? t("story_adaptation_severity_warn")
                        : t("story_adaptation_severity_info")}
                  </span>
                ))}
              </div>
            </div>

            {scene.sceneUid && hookHints.get(scene.sceneUid) && onChangeHookType && (
              <HookHintLine
                hint={hookHints.get(scene.sceneUid)!}
                onApply={(next) => onChangeHookType(sceneIndex, next)}
                onDismiss={() => onDismissHint?.(scene.sceneUid!)}
              />
            )}

            {isOpen ? (
              <SceneDetailPanel
                scene={scene}
                sceneIndex={sceneIndex}
                scenes={scenes}
                onSave={(clips) => onSaveSceneClips(sceneIndex, clips)}
                onClose={() => onToggleScene(sceneIndex)}
              />
            ) : clips.length === 0 ? (
              <p className="px-3 py-3 text-xs text-gray-400 dark:text-gray-600">
                {t("story_adaptation_no_clips")}
              </p>
            ) : (
              clips.map((clip, clipIndex) => (
                <div
                  key={clipIndex}
                  className="flex border-t border-gray-200 text-sm text-gray-700 dark:border-gray-800 dark:text-gray-300"
                >
                  <div className="w-16 shrink-0 border-r border-gray-200 px-2 py-2.5 text-center font-mono text-xs text-gray-500 dark:border-gray-800 dark:text-gray-500">
                    {sceneIndex + 1}-{clipIndex + 1}
                    {/* Read-only: set by Stage 05 grid snap + budget rebalance, and fed
                        verbatim to the storyboard `length`. */}
                    {typeof clip.estimatedDurationSeconds === "number" && (
                      <div className="mt-0.5 text-[10px] text-gray-400 dark:text-gray-500">
                        {clip.estimatedDurationSeconds}s
                      </div>
                    )}
                  </div>
                  <div className="flex-1 whitespace-pre-wrap break-words border-r border-gray-200 px-3 py-2.5 dark:border-gray-800">
                    <ReadingText text={clip.action} />
                  </div>
                  <div className="flex-1 whitespace-pre-wrap break-words px-3 py-2.5">
                    {clip.dialogue?.trim() ? (
                      splitGlossaryIds(clip.dialogue).map((part, i) =>
                        part.isId ? (
                          <mark key={i} className="rounded bg-amber-200 px-0.5 font-mono text-amber-900 dark:bg-amber-500/30 dark:text-amber-200">
                            {part.text}
                          </mark>
                        ) : (
                          <span key={i}>{part.text}</span>
                        ),
                      )
                    ) : (
                      <span className="text-gray-400 dark:text-gray-600">
                        {t("story_adaptation_empty")}
                      </span>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        );
      })}
    </div>
  );
}
