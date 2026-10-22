"use client";

import { useEffect, useMemo, useState } from "react";
import { ChevronDown, Clock, Film } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { AdaptationHookCheck, AdaptationOrderLint, AdaptationPlaceContext, AdaptedClip, AdaptedScene, ClipDocument } from "../../services/firestore/types";
import { loadStoryboardPart } from "../../services/firestore/storyboard";
import { ClipBody, Field } from "../StoryboardViewerPopup";
import { ReadingText } from "./ReadingText";
import { HookTypeBadge } from "./HookTypeBadge";
import { DirectionTypeBadge } from "./DirectionTypeBadge";
import { CallbackBadge } from "./CallbackBadge";
import { TimeFrameBadge } from "./TimeFrameBadge";
import { HookCallbackBadge, OutOfPartBadge, SourceOrderBadge, SourceOrderSummary } from "./SourceOrderBadge";
import { ClipCallbackLine } from "./ClipCallbackLine";
import { buildClipPositionMap } from "../utils/clipCallback";
import { callbackTargets, findDisplacedSceneUids, findHookWithoutNewMeaning, findOutOfPartScenes } from "../utils/sourceOrder";
import { buildHookHints, findHookWarnings } from "../utils/hookLabels";
import { HookHintLine, HookLabelWarning } from "./HookLabelNotices";
import { DirectionArchetypeBadge } from "./DirectionArchetypeBadge";
import { ScenePlaceBadge } from "./ScenePlaceBadge";
import { ScenePlaceControl } from "./ScenePlaceControl";
import { placeName, scenePlaceState } from "../utils/scenePlace";
import { formatSeconds, sceneSeconds } from "../utils/storyboardPopup";
import { humanizeIdTokens } from "../../shared/displayName";

/**
 * The default way to read an adaptation: plain scene cards you can skim, one clip per line
 * (what happens + what is said). Production detail — emotions, background notes and, once the
 * storyboard exists, each clip's image / video prompts — sits behind a per-clip "Details" toggle,
 * for the people who want it.
 *
 * Script (what happens) and storyboard (how it is made) are the same scenes and clips at two
 * levels of detail, so they live in one list instead of two screens.
 */

type DetailTab = "script" | "image" | "video" | "background";

interface Props {
  scenes: AdaptedScene[];
  projectId: string | null;
  partIndex: number;
  /** Whether a storyboard has been generated for this part (enables the production tabs). */
  hasStoryboard: boolean;
  /** #944: source-order lint of the AI draft; the flag is recomputed from the current order. */
  orderLint?: AdaptationOrderLint | null;
  /** #950: the backend hook check; the hook-callback badge shows only when it carries `hookCallback` (v16+). */
  hookCheck?: AdaptationHookCheck | null;
  /** #970: the place this part starts in; the place badge and select read it. */
  placeContext?: AdaptationPlaceContext | null;
  /** #945: edit `hookType` (re-derives tier + clip lengths). Without it the badge is read-only. */
  onChangeHookType?: (index: number, hookType: AdaptedScene["hookType"]) => void;
  /** #945: edit the directing archetype. */
  onUpdateScene?: (index: number, patch: Partial<AdaptedScene>) => void;
  /** #945: scene uids a move put at, or took from, position 1; they get a one-line hint. */
  hintSceneUids?: ReadonlySet<string>;
  onDismissHint?: (sceneUid: string) => void;
}

function ClipDetail({ clip, storyboardClip, hasStoryboard }: { clip: AdaptedClip; storyboardClip?: ClipDocument; hasStoryboard: boolean }) {
  const { t, language } = useLanguage();
  const tr = (key: string) => (t as unknown as (k: string) => string)(key);
  const lang = language === "ko" ? "ko" : "en";
  const [tab, setTab] = useState<DetailTab>("script");
  const tabs: { id: DetailTab; label: string }[] = [
    { id: "script", label: tr("ov_tab_script") },
    ...(hasStoryboard && storyboardClip
      ? ([
          { id: "image", label: tr("sbv_tab_image") },
          { id: "video", label: tr("sbv_tab_video") },
          { id: "background", label: tr("sbv_tab_background") },
        ] as { id: DetailTab; label: string }[])
      : []),
  ];

  return (
    <div className="mt-2 rounded-lg border border-gray-200 bg-gray-50 p-3 dark:border-gray-800 dark:bg-gray-900/60">
      {tabs.length > 1 && (
        <div role="tablist" className="mb-3 inline-flex flex-wrap gap-1 rounded-md border border-gray-200 p-0.5 dark:border-gray-700">
          {tabs.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={tab === item.id}
              onClick={() => setTab(item.id)}
              className={`rounded px-2.5 py-1 text-xs font-medium transition-colors ${
                tab === item.id
                  ? "bg-[#619CD1] text-white"
                  : "text-gray-500 hover:bg-gray-100 dark:text-gray-400 dark:hover:bg-gray-800"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
      )}

      {tab === "script" || !storyboardClip ? (
        <div className="space-y-3 text-gray-900 dark:text-gray-100">
          <Field label={tr("story_adaptation_clip_emotional_beat")} value={clip.emotionalBeat} />
          <Field label={tr("story_adaptation_popup_narration")} value={clip.internalThought} />
          <Field label={tr("story_adaptation_clip_background_context")} value={clip.backgroundContext} />
          <Field label={tr("story_adaptation_clip_atmosphere")} value={clip.atmosphere} />
          <Field label={tr("story_adaptation_clip_prop_notes")} value={clip.propNotes} />
        </div>
      ) : (
        <ClipBody tab={tab as Exclude<DetailTab, "script">} clip={storyboardClip} lang={lang} tr={tr} />
      )}
    </div>
  );
}

export function AdaptationOverview({
  scenes,
  projectId,
  partIndex,
  hasStoryboard,
  orderLint,
  hookCheck,
  placeContext,
  onChangeHookType,
  onUpdateScene,
  hintSceneUids,
  onDismissHint,
}: Props) {
  const { t } = useLanguage();
  const tr = (key: string) => (t as unknown as (k: string) => string)(key);
  const [openScene, setOpenScene] = useState<number | null>(0);
  const [openClips, setOpenClips] = useState<Set<string>>(new Set());
  const [storyboardByClipUid, setStoryboardByClipUid] = useState<Map<string, ClipDocument>>(new Map());

  useEffect(() => {
    if (!hasStoryboard || !projectId) {
      setStoryboardByClipUid(new Map());
      return;
    }
    let cancelled = false;
    loadStoryboardPart(projectId, partIndex)
      .then((data) => {
        if (cancelled) return;
        const map = new Map<string, ClipDocument>();
        for (const sceneClips of data.clips) for (const clip of sceneClips) if (clip.clipUid) map.set(clip.clipUid, clip);
        setStoryboardByClipUid(map);
      })
      .catch(() => { if (!cancelled) setStoryboardByClipUid(new Map()); });
    return () => { cancelled = true; };
  }, [hasStoryboard, projectId, partIndex]);

  const totals = useMemo(
    () => ({
      scenes: scenes.length,
      clips: scenes.reduce((n, s) => n + (s.clips?.length ?? 0), 0),
      seconds: scenes.reduce((n, s) => n + sceneSeconds(s), 0),
    }),
    [scenes]
  );

  // #929: the default view a director reviews in, so the bookend line must be here too.
  const clipPositions = useMemo(() => buildClipPositionMap(scenes), [scenes]);
  // #944: the default view, so the order flag must be here, not only in the edit table.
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

  const toggleClip = (key: string) =>
    setOpenClips((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-xs text-gray-500 dark:text-gray-400">
        <span className="inline-flex items-center gap-1 rounded-full bg-gray-100 px-2.5 py-1 dark:bg-gray-800">
          <Film className="h-3 w-3" /> {totals.scenes} {tr("story_adaptation_scenes_suffix")} · {totals.clips} {tr("story_adaptation_clips_suffix")}
        </span>
        <span className="inline-flex items-center gap-1 rounded-full bg-gray-100 px-2.5 py-1 dark:bg-gray-800">
          <Clock className="h-3 w-3" /> {formatSeconds(totals.seconds)}
        </span>
        <span className="ml-1">{tr("ov_hint")}</span>
      </div>
      <SourceOrderSummary count={displacedUids.size} />
      <HookLabelWarning warnings={hookWarnings} />

      {scenes.map((scene, sceneIndex) => {
        const isOpen = openScene === sceneIndex;
        const clips = scene.clips ?? [];
        const placeState = scenePlaceState(scene, placeContext);
        return (
          <div key={scene.sceneUid ?? sceneIndex} className="overflow-hidden rounded-xl border border-gray-200 dark:border-gray-800">
            <button
              type="button"
              onClick={() => setOpenScene(isOpen ? null : sceneIndex)}
              aria-expanded={isOpen}
              className="flex w-full items-start gap-3 bg-white px-4 py-3 text-left transition-colors hover:bg-gray-50 dark:bg-gray-900 dark:hover:bg-gray-800/70"
            >
              <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-[#619CD1]/15 text-xs font-semibold text-[#619CD1]">
                {sceneIndex + 1}
              </span>
              <span className="min-w-0 flex-1">
                <span className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold text-gray-900 dark:text-gray-100">
                    {scene.sceneTitle ? <ReadingText text={scene.sceneTitle} /> : `${tr("story_adaptation_scene")} ${sceneIndex + 1}`}
                  </span>
                  {!onChangeHookType && <HookTypeBadge hookType={scene.hookType} />}
                  <DirectionTypeBadge scene={scene} />
                  <TimeFrameBadge scene={scene} />
                  <CallbackBadge scene={scene} targets={callbackScenes} scenes={scenes} />
                  {scene.sceneUid && displacedUids.has(scene.sceneUid) && <SourceOrderBadge />}
                  {scene.sceneUid && outOfPart.has(scene.sceneUid) && <OutOfPartBadge partIndex={outOfPart.get(scene.sceneUid) as number} />}
                  {scene.sceneUid && scene.sceneUid === hookNoMeaningUid && <HookCallbackBadge />}
                  {(placeState === "outside" || placeState === "none") && (
                    <ScenePlaceBadge state={placeState} place={scene.placeId ? placeName(scene.placeId, placeContext) : undefined} />
                  )}
                  <span className="text-[11px] text-gray-500">
                    {clips.length} {tr("story_adaptation_clips_suffix")} · {formatSeconds(sceneSeconds(scene))}
                  </span>
                </span>
                {scene.narrativeBeat && (
                  <span className="mt-1 line-clamp-2 block text-sm leading-relaxed text-gray-600 dark:text-gray-400">
                    <ReadingText text={scene.narrativeBeat} />
                  </span>
                )}
              </span>
              <ChevronDown className={`mt-1 h-4 w-4 shrink-0 text-gray-400 transition-transform ${isOpen ? "rotate-180" : ""}`} />
            </button>

            {/* Selects cannot live inside the header <button>, so the editable labels sit beside it. */}
            {(onChangeHookType || onUpdateScene) && (
              <div className="flex flex-wrap items-center gap-2 border-t border-gray-100 bg-white px-4 py-1.5 dark:border-gray-800 dark:bg-gray-900">
                {onChangeHookType && (
                  <HookTypeBadge
                    hookType={scene.hookType}
                    onChange={(next) => onChangeHookType(sceneIndex, next)}
                  />
                )}
                {onUpdateScene && (
                  <DirectionArchetypeBadge
                    archetype={scene.directionArchetype}
                    onChange={(next) => onUpdateScene(sceneIndex, { directionArchetype: next })}
                  />
                )}
                {onUpdateScene && placeContext && placeState !== "unknown" && (
                  <ScenePlaceControl
                    placeId={scene.placeId}
                    placeContext={placeContext}
                    onChange={(patch) => onUpdateScene(sceneIndex, patch)}
                  />
                )}
              </div>
            )}
            {scene.sceneUid && hookHints.get(scene.sceneUid) && onChangeHookType && (
              <HookHintLine
                hint={hookHints.get(scene.sceneUid)!}
                onApply={(next) => onChangeHookType(sceneIndex, next)}
                onDismiss={() => onDismissHint?.(scene.sceneUid!)}
              />
            )}

            {isOpen && (
              <ol className="divide-y divide-gray-100 border-t border-gray-100 bg-white dark:divide-gray-800 dark:border-gray-800 dark:bg-gray-950/40">
                {clips.map((clip, clipIndex) => {
                  const key = `${sceneIndex}-${clipIndex}`;
                  const detailOpen = openClips.has(key);
                  const storyboardClip = clip.clipUid ? storyboardByClipUid.get(clip.clipUid) : undefined;
                  const characters = (clip.charactersFeatured ?? []).map((c) => humanizeIdTokens(c)).filter(Boolean);
                  return (
                    <li key={clip.clipUid ?? key} className="px-4 py-3">
                      <div className="flex items-start gap-3">
                        <span className="mt-0.5 w-10 shrink-0 rounded bg-gray-100 px-1.5 py-0.5 text-center text-[11px] font-medium text-gray-500 dark:bg-gray-800">
                          {formatSeconds(Number(clip.estimatedDurationSeconds) || 0)}
                        </span>
                        <div className="min-w-0 flex-1 space-y-1">
                          <p className="text-sm leading-relaxed text-gray-800 dark:text-gray-200">
                            <ReadingText text={clip.action ?? ""} />
                          </p>
                          {clip.dialogue && (
                            <p className="border-l-2 border-[#619CD1]/50 pl-2 text-sm italic text-gray-600 dark:text-gray-400">
                              “<ReadingText text={clip.dialogue} />”
                            </p>
                          )}
                          <ClipCallbackLine clip={clip} positions={clipPositions} />
                          {characters.length > 0 && (
                            <p className="text-[11px] text-gray-500">{characters.join(", ")}</p>
                          )}
                        </div>
                        <button
                          type="button"
                          onClick={() => toggleClip(key)}
                          aria-expanded={detailOpen}
                          className="shrink-0 rounded-md px-2 py-1 text-xs font-medium text-[#619CD1] hover:bg-[#619CD1]/10"
                        >
                          {detailOpen ? tr("ov_detail_hide") : tr("ov_detail_show")}
                        </button>
                      </div>
                      {detailOpen && <ClipDetail clip={clip} storyboardClip={storyboardClip} hasStoryboard={hasStoryboard} />}
                    </li>
                  );
                })}
              </ol>
            )}
          </div>
        );
      })}
    </div>
  );
}
