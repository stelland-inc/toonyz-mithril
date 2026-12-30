'use client';

import { useEffect, useMemo, useState } from 'react';

import { useRc3Config } from '@/lib/rc3/useRc3Config';
import { subscribeToRc3Clips, subscribeToRc3Cuts, subscribeToRc3VideoPlans } from '../services/firestore/rc3Runs';
import type { Rc3Clip, Rc3Cut, Rc3VideoPlan } from '../services/firestore/types';
import type { Rc3Selection } from '../hooks/useRc3Selection';
import { subscribeToComicEpisodes, type ComicEpisode } from '../services/firestore/comic';
import { useRc3FinalApproval } from '../Rc3Script/hooks/useRc3FinalApproval';
import { useRc3Upstream } from '../Rc3Script/hooks/useRc3Upstream';
import type { SourceState } from '../Rc3Script/utils/sourceVersion';
import type { StorySetupBlock } from './gate';
import {
  rc3DirectionFacts,
  rc3FinalCutFacts,
  rc3ScriptFacts,
  rc3SheetsFacts,
  rc3StepOverview,
  rc3StoryboardFacts,
  rc3VideoFacts,
  type Rc3StepOverview,
} from './stepStatus';

/** Subscribes while `key` is set and reports what it read, or null until the first read for that key. */
function useKeyedSubscription<T>(key: string | null, subscribe: (onRead: (value: T) => void) => () => void): T | null {
  const [read, setRead] = useState<{ key: string; value: T } | null>(null);
  useEffect(() => {
    if (key === null) return;
    return subscribe((value) => setRead({ key, value }));
    // `subscribe` is rebuilt every render; `key` names everything it reads.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return read !== null && read.key === key ? read.value : null;
}

/**
 * The real state of every RC3 step, read once for the whole studio (the step bar, Next and Finish all use it). One set
 * of subscriptions at the shell: the runs, directions, storyboards and frames the step pickers read (useRc3Upstream at
 * depth 3), the video plans, clips and exports of the plan in use, and the final approvals. Each follows the step
 * picks, so the status describes the script, direction, storyboard and plan the producer works on.
 *
 * Off (`enabled` false, the old workflow) nothing is read and the overview is null.
 */
export function useRc3StepOverview(args: {
  projectId: string | null;
  enabled: boolean;
  selection: Rc3Selection;
  story: SourceState | null;
  setupBlock: StorySetupBlock | null;
  /** #1186: the last three steps are read from the direction's uploaded video. */
  videoStoryboard?: boolean;
  /** #1209: the project starts with the Comic step. */
  comic?: boolean;
}): Rc3StepOverview | null {
  const { projectId, enabled, selection, story, setupBlock, videoStoryboard, comic } = args;
  const live = enabled && projectId !== null;
  const episodes = useKeyedSubscription<ComicEpisode[]>(live && comic ? projectId : null, (onRead) =>
    subscribeToComicEpisodes(projectId as string, onRead)
  );
  // Stage 6 (the server's switch): the Video step opens with some pictures still open; the Final cut still needs every one.
  const up = useRc3Upstream(projectId, live, 3, selection, story, Boolean(useRc3Config()?.clipFromApproved));
  const picturesApproved = up.storyboardApproved !== false;

  const runId = up.run?.id ?? null;
  const directionId = up.direction?.id ?? null;
  const storyboardId = up.storyboard?.id ?? null;

  const chainKey = live && runId && directionId && storyboardId ? `${projectId}/${runId}/${directionId}/${storyboardId}` : null;
  const plans = useKeyedSubscription<Rc3VideoPlan[]>(chainKey, (onRead) =>
    subscribeToRc3VideoPlans(projectId as string, runId as string, directionId as string, storyboardId as string, onRead)
  );
  // The plan picked on the Video step, else the newest (as the Final cut step chooses).
  const plan = plans ? (plans.find((p) => p.id === selection.planId) ?? plans[0] ?? null) : null;
  const planKey = chainKey && plan ? `${chainKey}/${plan.id}` : null;
  const clips = useKeyedSubscription<Rc3Clip[]>(planKey, (onRead) =>
    subscribeToRc3Clips(projectId as string, runId as string, directionId as string, storyboardId as string, plan!.id, onRead)
  );
  const cuts = useKeyedSubscription<Rc3Cut[]>(planKey, (onRead) =>
    subscribeToRc3Cuts(projectId as string, runId as string, directionId as string, storyboardId as string, plan!.id, onRead)
  );

  // #1105: the final approval of every story part, compared with what it was made from.
  const partCount = story?.digests?.length ?? 0;
  const finalLive = useMemo(
    () =>
      up.run && up.direction && up.storyboard && picturesApproved && plan && clips && cuts
        ? {
            run: up.run,
            direction: up.direction,
            storyboard: up.storyboard,
            frames: up.frames,
            clips,
            plan,
            cuts,
            assetSources: up.assetSources,
            cut: null,
          }
        : null,
    [up.run, up.direction, up.storyboard, picturesApproved, up.frames, plan, clips, cuts, up.assetSources]
  );
  const finals = useRc3FinalApproval({ projectId, enabled: live, partCount, sourceState: story, live: finalLive });

  const sheetsLoaded = Boolean(up.sheetDocs?.loaded);
  const assetSources = sheetsLoaded ? up.assetSources : undefined;

  return useMemo(() => {
    if (!live) return null;
    const runs = up.runsLoaded ? (up.allRuns ?? []) : null;
    const script = rc3ScriptFacts(runs, story);
    const sheets = rc3SheetsFacts(up.run, up.sheetDocs ?? null);
    const direction = up.run
      ? rc3DirectionFacts({
          loaded: Boolean(up.directionsLoaded),
          directions: up.allDirections ?? [],
          picked: up.direction,
          unavailable: up.unavailableDirections ?? [],
        })
      : null;
    const storyboard = up.direction
      ? rc3StoryboardFacts({
          loaded: Boolean(up.storyboardsLoaded),
          direction: up.direction,
          storyboards: up.allStoryboards ?? [],
          framesById: up.framesById ?? {},
          picked: up.storyboard,
          pickedApproved: picturesApproved,
          assetSources,
          sceneTexts: up.sceneTexts,
        })
      : null;
    const video = up.storyboard
      ? rc3VideoFacts({
          storyboard: up.storyboard,
          frames: up.frames,
          plan,
          plansLoaded: plans !== null,
          clips: plan ? clips : [],
          assetSources,
          sceneTexts: up.sceneTexts,
        })
      : null;
    const partStates = finals.loading
      ? null
      : Array.from({ length: Math.max(partCount, 1) }, (_, i) => {
          const of = finals.ofPart(i);
          return { state: of.state, checked: of.state !== 'approved' || of.changes !== null };
        });
    const finalCut = up.storyboard ? rc3FinalCutFacts({ parts: partStates, cuts: plan ? cuts : [] }) : null;
    const finishedVideo = videoStoryboard ? (up.direction?.finishedVideo ?? null) : undefined;
    const used = (episodes ?? []).filter((e) => e.chapterId);
    return rc3StepOverview({
      setupBlock, script, sheets, direction, storyboard, video, finalCut, finishedVideo,
      comic: comic ? (episodes && { used: used.length > 0, stale: used.some((e) => e.stale) }) : undefined,
    });
    // `finals.ofPart` is rebuilt every render; its inputs are the ones listed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [live, up, story, setupBlock, plans, plan, clips, cuts, finals.loading, finals.visible, finalLive, partCount, assetSources, videoStoryboard, comic, episodes]);
}
