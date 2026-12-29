'use client';

import { useEffect, useMemo, useState } from 'react';
import { rc3SceneTextsForRun } from '@/lib/rc3/sceneText';

import {
  isRc3DirectionApproved,
  isRc3DirectionCurrent,
  isRc3DirectionSheetsCurrent,
  isRc3ScriptApproved,
  isRc3StoryboardApproved,
  isRc3StoryboardCurrent,
  rc3PicturesNotReady,
  rc3LiveAssetSources,
  rc3DirectionSheetChanges,
  subscribeToRc3Directions,
  subscribeToRc3Frames,
  subscribeToRc3Runs,
  subscribeToRc3Storyboards,
} from '../../services/firestore/rc3Runs';
import type {
  Rc3AssetSource,
  Rc3Direction,
  Rc3Frame,
  Rc3Run,
  Rc3Storyboard,
} from '../../services/firestore/types';
import type { ReadState } from '../../services/firestore/liveList';
import type { Rc3Selection } from '../../hooks/useRc3Selection';
import { pickApproved } from '../utils/selection';
import { rc3RunTags, seqById, type Rc3RunTag } from '../utils/runLabel';
import { useRc3SheetDocs } from './useRc3SheetDocs';
import { runSourceMatch, withoutOutdated, type SourceState } from '../utils/sourceVersion';

/**
 * S3-007 R-M3: an approved direction the pickers leave out, and why: it was made on an earlier script, or sheets it
 * read changed since (their asset ids; shown by name). Both can hold.
 */
export interface Rc3UnavailableDirection {
  direction: Rc3Direction;
  scriptChanged: boolean;
  changedSheets: string[];
}

/**
 * What an RC3 stepper step can work on (#991 D6): the approved items of each earlier level,
 * and the one in use (the user's pick while still approved, else the newest approved).
 * `depth` limits subscriptions to what the step needs: 1 = runs, 2 = + directions,
 * 3 = + storyboards and their frames.
 */
export interface Rc3Upstream {
  runs: Rc3Run[];
  run: Rc3Run | null;
  /** Part + per-part number for every run, approved or not (stable labels). */
  runTags: Record<string, Rc3RunTag>;
  directions: Rc3Direction[];
  direction: Rc3Direction | null;
  storyboards: Rc3Storyboard[];
  storyboard: Rc3Storyboard | null;
  /** Every picture of `storyboard` is approved. Only with `ownPictures` can it be false while there is a `storyboard`. */
  storyboardApproved?: boolean;
  /** Audit P1.7 (UX-09): every direction's and storyboard's stable number, as their tabs show it. */
  directionSeq: Record<string, number>;
  storyboardSeq: Record<string, number>;
  /**
   * `direction`'s assets with each image read from the sheet docs now (#1027 S9). Frame and clip
   * currency compare their recorded references against these. Empty until a direction is picked.
   */
  assetSources: Record<string, Rc3AssetSource>;
  /**
   * S3-007 R-M3: the approved directions left out of `directions`, with the reason, so a step can say why. Exactly the
   * approved ones `directions` leaves out; while the sheet docs load nothing is left out for its sheets, as before.
   * Optional so a step's tests may leave it out.
   */
  unavailableDirections?: Rc3UnavailableDirection[];
  /** S3-007 R-M3: the direction the PD picked, when it is one of those; the step then shows `direction` instead. */
  droppedDirectionId?: string | null;
  /** Frames of `storyboard`; empty until one is selected. */
  frames: Rc3Frame[];
  /**
   * Whether `runs`, `directions` (of `run`) and `storyboards` (of `direction`, with their frames) have been answered:
   * an empty list means "there is none" only while its state is `ready`. While `loading` a step says so and asks for
   * nothing; `error` is a list that cannot be read. Optional so a step's tests may leave them out (then `ready`).
   */
  runsState?: ReadState;
  directionsState?: ReadState;
  storyboardsState?: ReadState;
  /**
   * CC-14 review M-1: whether the directions of `run` have been read at least once (so an empty `directions` means
   * none, not "not read yet"). Optional so a step's tests may leave it out.
   */
  directionsLoaded?: boolean;
  /**
   * What the step bar's status reads (storySetup/stepStatus.ts), from the same subscriptions: every run (and whether
   * they were read), the sheet docs, every direction of `run`, every storyboard of `direction` with their frames
   * (and whether the storyboards were read), and the shots' texts now. Optional so a step's tests may leave them out.
   */
  allRuns?: Rc3Run[];
  runsLoaded?: boolean;
  sheetDocs?: ReturnType<typeof useRc3SheetDocs>;
  allDirections?: Rc3Direction[];
  allStoryboards?: Rc3Storyboard[];
  framesById?: Record<string, Rc3Frame[]>;
  storyboardsLoaded?: boolean;
  sceneTexts?: ReturnType<typeof rc3SceneTextsForRun>;
}

/** What was heard for the list a key names; nothing heard for the key asked about means it is still loading. */
type ReadMark = { key: string; state: 'ready' | 'error' } | null;
const stateFor = (mark: ReadMark, key: string | null): ReadState =>
  mark !== null && key !== null && mark.key === key ? mark.state : 'loading';

export function useRc3Upstream(
  projectId: string | null,
  enabled: boolean,
  depth: 1 | 2 | 3,
  selection: Rc3Selection,
  /** The current story (MithrilContext.storySourceState, or just its part digests). A script written from an
   *  earlier story is left out, so no later step builds on it without the user noticing; by default a step takes
   *  a script verified as current over one whose source cannot be checked (audit RC3-03). */
  sourceDigests?: SourceState | readonly string[] | null,
  /** Stage 6: also list a storyboard with only some pictures ready; each clip then waits for its own. One with every picture
   *  approved is still taken first. */
  ownPictures = false
): Rc3Upstream {
  const [allRuns, setAllRuns] = useState<Rc3Run[]>([]);
  const [runsRead, setRunsRead] = useState<ReadMark>(null);
  const [allDirections, setAllDirections] = useState<Rc3Direction[]>([]);
  const [directionsRead, setDirectionsRead] = useState<ReadMark>(null);
  const [allStoryboards, setAllStoryboards] = useState<Rc3Storyboard[]>([]);
  const [storyboardsRead, setStoryboardsRead] = useState<ReadMark>(null);
  const [framesById, setFramesById] = useState<Record<string, Rc3Frame[]>>({});
  const [framesRead, setFramesRead] = useState<Record<string, 'ready' | 'error'>>({});

  const live = enabled && projectId !== null;
  // #1000 D10: directions need the sheet docs only from depth 2 up (the pickers that list them).
  const sheetDocs = useRc3SheetDocs(projectId, live && depth >= 2);

  useEffect(() => {
    // Another project: never its runs under the last one's name while they load.
    setAllRuns([]);
    setRunsRead(null);
    if (!live) return;
    return subscribeToRc3Runs(
      projectId,
      (read, answered) => {
        setAllRuns(read);
        if (answered !== false) setRunsRead({ key: projectId, state: 'ready' });
      },
      () => setRunsRead({ key: projectId, state: 'error' })
    );
  }, [live, projectId]);

  const { options: runs, selected: run } = useMemo(() => {
    const inPart = (r: Rc3Run) => selection.partIndex === null || r.source?.partIndex === selection.partIndex;
    const picked = pickApproved(
      withoutOutdated(allRuns, sourceDigests),
      isRc3ScriptApproved,
      selection.runId,
      (r) => inPart(r) && runSourceMatch(r, sourceDigests) === 'current'
    );
    // No verified script in this part: fall back to the part's newest approved one, as before.
    const chosen =
      picked.selected && (picked.selected.id === selection.runId || runSourceMatch(picked.selected, sourceDigests) === 'current')
        ? picked.selected
        : picked.options.find(inPart) ?? picked.selected;
    return { options: picked.options, selected: chosen };
  }, [allRuns, sourceDigests, selection.runId, selection.partIndex]);
  const runTags = useMemo(() => rc3RunTags(allRuns), [allRuns]);
  const runId = run?.id ?? null;

  useEffect(() => {
    setAllDirections([]);
    setDirectionsRead(null);
    if (!live || depth < 2 || !runId) return;
    return subscribeToRc3Directions(
      projectId,
      runId,
      (read, answered) => {
        setAllDirections(read);
        if (answered !== false) setDirectionsRead({ key: runId, state: 'ready' });
      },
      () => setDirectionsRead({ key: runId, state: 'error' })
    );
  }, [live, depth, projectId, runId]);

  const { options: directions, selected: direction } = useMemo(
    // #995 D5: approved AND made on the run's current script, so a stale direction drops out
    // of the stepper pickers. The direction step's own section still lists and labels it.
    // #1000 D10: likewise one whose pinned sheets changed (open while the docs load).
    () =>
      pickApproved(
        allDirections,
        (d) =>
          isRc3DirectionApproved(d) &&
          (run === null || isRc3DirectionCurrent(d, run)) &&
          isRc3DirectionSheetsCurrent(d, sheetDocs),
        selection.directionId
      ),
    [allDirections, run, selection.directionId, sheetDocs]
  );
  const directionId = direction?.id ?? null;
  // S3-007 R-M3: the approved directions the memo above leaves out, and why; the same tests, so the same directions.
  // Nothing here changes `directions` or `direction`.
  const unavailableDirections = useMemo(() => {
    const out: Rc3UnavailableDirection[] = [];
    for (const d of allDirections) {
      if (!isRc3DirectionApproved(d)) continue;
      const scriptChanged = run !== null && !isRc3DirectionCurrent(d, run);
      const changedSheets = sheetDocs.loaded
        ? rc3DirectionSheetChanges(d, sheetDocs.props, sheetDocs.backgrounds, { pinImage: sheetDocs.pinImage })
        : [];
      if (scriptChanged || changedSheets.length > 0) out.push({ direction: d, scriptChanged, changedSheets });
    }
    return out;
  }, [allDirections, run, sheetDocs]);
  const picked = selection.directionId ?? null;
  const droppedDirectionId =
    picked !== null && unavailableDirections.some((u) => u.direction.id === picked) ? picked : null;

  useEffect(() => {
    setAllStoryboards([]);
    setStoryboardsRead(null);
    if (!live || depth < 3 || !runId || !directionId) return;
    const key = `${runId}/${directionId}`;
    return subscribeToRc3Storyboards(
      projectId,
      runId,
      directionId,
      (read, answered) => {
        setAllStoryboards(read);
        if (answered !== false) setStoryboardsRead({ key, state: 'ready' });
      },
      () => setStoryboardsRead({ key, state: 'error' })
    );
  }, [live, depth, projectId, runId, directionId]);

  // A storyboard counts as approved only with its frames, so every storyboard's frames are read.
  const storyboardKey = allStoryboards.map((s) => s.id).join('|');
  useEffect(() => {
    setFramesById({});
    setFramesRead({});
    if (!live || depth < 3 || !runId || !directionId) return;
    const stops = allStoryboards.map((storyboard) =>
      subscribeToRc3Frames(
        projectId,
        runId,
        directionId,
        storyboard.id,
        (frames, answered) => {
          setFramesById((prev) => ({ ...prev, [storyboard.id]: frames }));
          if (answered !== false) setFramesRead((prev) => ({ ...prev, [storyboard.id]: 'ready' }));
        },
        () => setFramesRead((prev) => ({ ...prev, [storyboard.id]: 'error' }))
      )
    );
    return () => stops.forEach((stop) => stop());
    // allStoryboards is represented by storyboardKey.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [live, depth, projectId, runId, directionId, storyboardKey]);

  // #1027 S9: a sheet redraw reaches frames through the live sheet images, not a new direction.
  // While the docs load the direction's own snapshot is used, so nothing flickers stale.
  const assetSources = useMemo(
    () => (direction ? rc3LiveAssetSources(direction, sheetDocs.props, sheetDocs.backgrounds) : {}),
    [direction, sheetDocs.props, sheetDocs.backgrounds]
  );

  // #1037 D9: the on-screen texts each shot shows now; undefined until the run has the feature.
  const sceneTexts = useMemo(() => rc3SceneTextsForRun(run, direction?.direction), [run, direction]);

  const { options: storyboards, selected: storyboard, approved: storyboardApproved } = useMemo(() => {
    const sources = sheetDocs.loaded ? assetSources : undefined;
    const approved = (s: Rc3Storyboard) => isRc3StoryboardApproved(s, framesById[s.id] ?? [], sources, sceneTexts);
    const begun = (s: Rc3Storyboard) =>
      ownPictures && rc3PicturesNotReady(s, framesById[s.id] ?? [], direction?.stagingRecord, sources, sceneTexts).size < (s.storyboard?.frames ?? []).length;
    const picked = pickApproved(
      allStoryboards,
      (s) => (approved(s) || begun(s)) && (!direction || isRc3StoryboardCurrent(s, direction)),
      selection.storyboardId,
      approved
    );
    return { ...picked, approved: picked.selected !== null && approved(picked.selected) };
  }, [allStoryboards, framesById, selection.storyboardId, direction, assetSources, sceneTexts, sheetDocs.loaded, ownPictures]);

  const runsState = stateFor(runsRead, live ? projectId : null);
  const directionsState = stateFor(directionsRead, runId);
  const storyboardListState = stateFor(storyboardsRead, runId && directionId ? `${runId}/${directionId}` : null);
  // Whether a storyboard is approved is in its frames, so "none approved" is known only when all of them are read.
  const storyboardsState: ReadState =
    storyboardListState !== 'ready'
      ? storyboardListState
      : allStoryboards.some((s) => framesRead[s.id] === 'error')
        ? 'error'
        : allStoryboards.every((s) => framesRead[s.id] === 'ready')
          ? 'ready'
          : 'loading';

  return {
    runs,
    run,
    runTags,
    directions,
    direction,
    storyboards,
    storyboard,
    storyboardApproved,
    directionSeq: seqById(allDirections),
    storyboardSeq: seqById(allStoryboards),
    assetSources,
    unavailableDirections,
    droppedDirectionId,
    frames: storyboard ? framesById[storyboard.id] ?? [] : [],
    runsState,
    directionsState,
    storyboardsState,
    directionsLoaded: directionsState === 'ready',
    allRuns,
    runsLoaded: runsState === 'ready',
    sheetDocs,
    allDirections,
    allStoryboards,
    framesById,
    storyboardsLoaded: storyboardListState === 'ready',
    sceneTexts,
  };
}
