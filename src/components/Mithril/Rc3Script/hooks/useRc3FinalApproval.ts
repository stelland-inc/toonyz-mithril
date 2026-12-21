'use client';

import { useEffect, useMemo, useState } from 'react';

import { rc3SceneTextsForRun } from '@/lib/rc3/sceneText';
import {
  loadRc3ApprovalChain,
  subscribeToRc3FinalApprovals,
  type Rc3ApprovalChainData,
} from '../../services/firestore/rc3Runs';
import type {
  Rc3AssetSource,
  Rc3Cut,
  Rc3FinalApproval,
  Rc3FinalApprovalHead,
  Rc3VideoPlan,
} from '../../services/firestore/types';
import { finalApprovalChanges, type FinalApprovalChange } from '../utils/finalApproval';
import { buildFinalApprovalNow, type FinalApprovalChain } from '../utils/finalApprovalNow';
import { runSourceMatch, type SourceState } from '../utils/sourceVersion';

export type Rc3PartApprovalState = 'approved' | 'out_of_date' | 'not_approved';

/** What the Final Cut step already holds for the plan it shows (live, subscribed). */
export interface Rc3LiveFinalChain extends FinalApprovalChain {
  plan: Rc3VideoPlan;
  cuts: Rc3Cut[];
  assetSources: Record<string, Rc3AssetSource>;
  sheetsCurrent?: boolean;
}

export interface Rc3FinalApprovalOfPart {
  head: Rc3FinalApprovalHead | null;
  approval: Rc3FinalApproval | null;
  state: Rc3PartApprovalState;
  /** `null` while the chain is being read. */
  changes: FinalApprovalChange[] | null;
  chain: Rc3ApprovalChainData | null;
}

const idsOf = (a: Rc3FinalApproval) => a.cut;
const chainKey = (a: Rc3FinalApproval) =>
  [a.cut.runId, a.cut.directionId, a.cut.storyboardId, a.cut.planId, a.cut.cutId].join('/');

/**
 * #1105 R10: the final approval of each story part and whether it still holds. The picked chain is read from what
 * the step subscribes to; any other approved chain is read once (never subscribed), and again when its record changes.
 * `partCount` drops heads at or past it (D13).
 */
export function useRc3FinalApproval(args: {
  projectId: string | null;
  enabled: boolean;
  partCount: number;
  sourceState: SourceState | readonly string[] | null | undefined;
  live: Rc3LiveFinalChain | null;
}) {
  const { projectId, enabled, partCount, sourceState, live } = args;
  const [heads, setHeads] = useState<Rc3FinalApprovalHead[] | null>(null);
  const [loaded, setLoaded] = useState<Record<string, Rc3ApprovalChainData | 'failed'>>({});

  useEffect(() => {
    setHeads(null);
    setLoaded({});
    if (!enabled || !projectId) return;
    return subscribeToRc3FinalApprovals(projectId, setHeads);
  }, [enabled, projectId]);

  const visible = useMemo(
    () => (heads ?? []).filter((h) => h.partIndex >= 0 && (partCount <= 0 || h.partIndex < partCount)),
    [heads, partCount]
  );

  const liveKeyOf = (a: Rc3FinalApproval) =>
    live &&
    live.run?.id === a.cut.runId &&
    live.direction?.id === a.cut.directionId &&
    live.storyboard?.id === a.cut.storyboardId &&
    live.plan.id === a.cut.planId
      ? chainKey(a)
      : null;

  // One-shot reads for approved chains the step does not show, keyed by recordId so a new approval reads again.
  const wanted = visible
    .filter((h) => h.current && !liveKeyOf(h.current))
    .map((h) => ({ key: `${h.currentRecordId}:${chainKey(h.current as Rc3FinalApproval)}`, approval: h.current as Rc3FinalApproval }));
  const wantedKeys = wanted.map((w) => w.key).join('|');
  useEffect(() => {
    if (!projectId) return;
    let cancelled = false;
    for (const { key, approval } of wanted) {
      if (loaded[key]) continue;
      loadRc3ApprovalChain(projectId, idsOf(approval))
        .then((chain) => !cancelled && setLoaded((prev) => ({ ...prev, [key]: chain })))
        .catch(() => !cancelled && setLoaded((prev) => ({ ...prev, [key]: 'failed' })));
    }
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, wantedKeys]);

  const ofPart = (partIndex: number): Rc3FinalApprovalOfPart => {
    const head = visible.find((h) => h.partIndex === partIndex) ?? null;
    const approval = head?.current ?? null;
    if (!head || !approval) return { head, approval: null, state: 'not_approved', changes: [], chain: null };

    let chain: Rc3ApprovalChainData | null = null;
    let assetSources: Record<string, Rc3AssetSource> | undefined;
    let sheetsCurrent: boolean | undefined;
    if (liveKeyOf(approval) && live) {
      chain = {
        run: live.run,
        direction: live.direction,
        storyboard: live.storyboard,
        plan: live.plan,
        frames: live.frames,
        clips: live.clips,
        cut: live.cuts.find((c) => c.id === approval.cut.cutId) ?? null,
      };
      assetSources = live.assetSources;
      sheetsCurrent = live.sheetsCurrent;
    } else {
      const got = loaded[`${head.currentRecordId}:${chainKey(approval)}`];
      if (!got || got === 'failed') return { head, approval, state: 'approved', changes: null, chain: null };
      chain = got;
    }
    const run = chain.run;
    const now = buildFinalApprovalNow({
      ...chain,
      sourceCurrent: run ? runSourceMatch(run, sourceState) !== 'outdated' : false,
      sheetsCurrent,
      assetSources,
      sceneTexts: run && chain.direction ? rc3SceneTextsForRun(run, chain.direction.direction) : undefined,
    });
    const changes = finalApprovalChanges(approval, now);
    return { head, approval, state: changes.length ? 'out_of_date' : 'approved', changes, chain };
  };

  return { heads: heads ?? [], visible, loading: heads === null, ofPart };
}
