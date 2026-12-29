"use client";

import type { ImageModelChoice } from '@/components/Mithril/services/firestore/types';
import { useEffect, useMemo, useState } from "react";

/** Owner decision R3: the server's rates for estimating what a clip action may cost. */
export interface Rc3ClipCostRates {
  /** The per-second rate the budget reserves for one Seedance render. */
  usdPerSec: number;
  /** Renders a shot with a lip-synced line may take (first, regenerations, closed-mouth render). */
  dialogueRenders: number;
  ttsUsdPerChar: number;
  sttUsdPerHour: number;
}

/** Audit P0.3 (UX-07): the switches the backend runs, read once per page load. */
export interface Rc3ServerConfig {
  qualityProfile: string;
  reviewOverride: boolean;
  workflowContract: boolean;
  exportContract: boolean;
  providerReadiness: boolean;
  /** #1186 D1: a project may turn on the storyboard made from a finished video. Sent only while on. */
  videoStoryboard?: boolean;
  /** Audit P1.1: the fidelity contract (rc3.v2). */
  fidelityContract?: boolean;
  /** Audit P1.2: the ShotSpec (rc3.v2). */
  shotSpec?: boolean;
  /** Audit P1.3: identity assets: crops, text-free sheets, variants, constraints (rc3.v2). */
  identityAssets?: boolean;
  /**
   * Step 3 M0 (S3-001): the foundation switch. "No look stated" marks (S3-004 a) and the same-person suggestion
   * (S3-005, with identityAssets). Information only: it refuses nothing by itself. In no profile.
   */
  step3Foundation?: boolean;
  /**
   * Step 3 M0 (S3-004 b): the sheets step suggests personality and scene parts of a character's story description for
   * the producer to leave out; nothing leaves a request unless they accept (O-11). Off by default, in no profile.
   */
  step3SheetPromptGuard?: boolean;
  /**
   * Step 3 M0 (S3-007 SW-1, owner decision O-10): sheet image pinning is enforced. The server sends the foundation
   * and the enforcement switches ANDed. With it on, a direction marked `sheetPinImage` whose pinned image is no longer
   * on its sheet reads as changed. In no profile.
   */
  step3SheetPin?: boolean;
  /**
   * Stream G wave 1 (S3-201, M1-9): the character page on the Step 3 records (one card per person, each value with its
   * origin). The server sends its switch ANDed with the foundation switch. In no profile.
   */
  step3Records?: boolean;
  /**
   * C-12 (S3-202): character sheets are drawn from their approved Step 3 record versions (`/api/rc4-sheet-looks`).
   * The server sends its switch ANDed with the foundation and the Step 3 records switches. In no profile.
   */
  sheetFromRecord?: boolean;
  /**
   * CC-1: the owner pins the picture of each approved look (`/api/rc4-picture-pins`). The server sends its switch ANDed
   * with the foundation and Step 3 records switches. In no profile.
   */
  picturePins?: boolean;
  /** CC-2: the owner cuts and approves the crops of pinned pictures (Step 3). */
  approvedCrops?: boolean;
  /** CC-5 (D-CC-1): the owner may add outfits to an age, and approval asks for every field a drawing needs (Step 3). */
  outfitStates?: boolean;
  /** CC-12: the server's age switch (`rc4_age_variants_enabled`): variants anchored on their record's base. */
  ageVariants?: boolean;
  /**
   * CC-14: the character-identity switches that run, with the Step 3 records page on, so that page can say what an
   * approval there changes later (`step3Impact.ts`). Each name is sent only while its switch is on; the whole field only
   * while one is.
   */
  step3Effects?: { staleness?: boolean; voices?: boolean; videoPlanLook?: boolean; labels?: boolean; castIntegrity?: boolean };
  /** Slice 4: the render contract runs (with the fact gate); a frame can be rewritten from the Direction. Sent only
   * while on. */
  renderContract?: boolean;
  /** Slice 6: fact synchronisation runs (with the fact gate): the episode's out-of-date outputs are listed and a
   * finished video made from them is refused. Sent only while on. */
  factSync?: boolean;
  /**
   * E-04c (E04B-D3): the Step 3 planning switch (`rc3_step3_planning_enabled`). The server sends it only while it is
   * on. On, a direction started past the character approval check and a storyboard whose characters changed since its
   * direction are marked. In no profile.
   */
  step3Planning?: boolean;
  /**
   * Sandbox's #1027 per-shot currency (merge of integration/rc4-redesign, owner decision 2026-11-24; off by default).
   * Off: no frame or clip is copied from an earlier storyboard or plan, so the page does not say they carry over.
   */
  perShotCurrency?: boolean;
  /** Audit P2.5: the sheets step offers sheets other episodes of the series drew. */
  seriesAssets?: boolean;
  /** #1071: a character or item redraw after a text change edits the current picture. */
  sheetEditRedraw?: boolean;
  /** Audit P1.4: place sets: record, plates by wall, people checks (rc3.v2). */
  placeSets?: boolean;
  /**
   * S3-302: the room page (`rc4_room_records_enabled`). On, a background row of the sheets step shows the room page in
   * place of the room review, views and place-set panels. In no profile.
   */
  roomRecords?: boolean;
  /** The place plan's card (what is in each place, and what its doors open onto). Sent only while on. */
  placePlan?: boolean;
  /** Step 6 story audit: the music follows the approved direction's tension and sound notes. Sent only while on. */
  storyMusic?: boolean;
  /** Step 6 story audit, part 4: a finished cut can be shown to a first viewer. Sent only while on. */
  firstViewer?: boolean;
  /** The Final cut export makes no paid sound, so it is not asked about. Sent only while free. */
  exportFree?: boolean;
  /** Audit P1.5: the speech-first duration planner; speed stays 1x (rc3.v2). */
  durationPlanner?: boolean;
  /** Audit P1.6: voice identity enforced (Voice Bible approval or acknowledgement) (rc3.v2). */
  voiceIdentity?: boolean;
  /** Audit P3.1: one emotional take per line, and the PD's per-line direction. */
  voiceDelivery?: boolean;
  /** VS-8: one Voice Bible profile per life stage (glossary ageCategory). */
  voiceStages?: boolean;
  /** RC4 E4a: the owner's review answers (the v4 path), whether accepting is available, and the rules never accepted. */
  stateReview?: { enabled: boolean; accept: boolean; notAcceptable: string[] };
  /** Stage 4A: Step 4 asks about the positions the direction and the scene blocking tell differently. Sent only while on. */
  positionReview?: boolean;
  /** Stage 4B: one scene can be staged again with what was decided there. Sent only while on. */
  sceneRestage?: boolean;
  /** Stage 4C: the words of a shot can be written again as was decided. Sent only while on. */
  directionRewrite?: boolean;
  /** Stage 4D: a scene can be divided into shots again as was decided. Sent only while on. */
  sceneSplit?: boolean;
  /** Stage 6: a clip waits for its own picture, not for every one, and follows the approved positions. Sent only while on. */
  clipFromApproved?: boolean;
  /** #1059: the advisory meaning review beside the script approval. */
  semanticReview?: boolean;
  /** #1072: the script editor offers correction-category chips (the server keeps and checks the choice). */
  correctionSignals?: boolean;
  /** R-1: frames are drawn in order within a scene, so "redraw from here, in order" is offered. */
  sequentialKeyframes?: boolean;
  /** R-2: a redraw is sent its scene neighbours, so it waits while a neighbour is being drawn. */
  neighbourRedraw?: boolean;
  /** #1120: the frame check's judgements are reasons the director accepts by approving. Sent only while on. */
  keyframeWarn?: boolean;
  /** #1121: a background's English copy is a set-only rewrite (no people or story). Absent reads false. */
  backgroundSetText?: boolean;
  /** What writing one storyboard's text is estimated at (it draws no picture). */
  storyboardUsd?: number;
  /** What drawing one keyframe is estimated at. */
  frameUsd?: number;
  /** #1200: the server's own picture model, whether Seedream and OpenAI have a key there, and one keyframe's price per choice. */
  imageModels?: { default: string; seedream: boolean; openai?: boolean; frameUsd: Record<ImageModelChoice, number> };
  /** Owner decision R3: the rates Make again and Re-voice are estimated with. */
  clipCost?: Rc3ClipCostRates;
}

let cached: Promise<Rc3ServerConfig | null> | null = null;
/**
 * S3-007 R-M1 (owner decision of 2026-11-24): a failed read is tried again, at most this many times per page load and
 * after these waits; then the page keeps "the server cannot say" (null) until it is loaded again. No other trigger.
 */
export const RC3_CONFIG_RETRY_DELAYS_MS: readonly number[] = [2_000, 8_000];
let failures = 0;
/** When the last failed read may be tried again (ms since the epoch); null when none failed or no retry is left. */
let retryAt: number | null = null;

export function loadRc3Config(): Promise<Rc3ServerConfig | null> {
  // A failed read is kept until its wait is over, whoever asks, so a reader that mounts meanwhile does not spend a retry.
  if (!cached || (retryAt !== null && Date.now() >= retryAt)) {
    retryAt = null;
    cached = fetch("/api/rc3-config")
      .then((response) => (response.ok ? (response.json() as Promise<Rc3ServerConfig>) : null))
      .catch(() => null)
      .then((value) => {
        if (value === null) {
          failures += 1;
          const wait = RC3_CONFIG_RETRY_DELAYS_MS[failures - 1];
          retryAt = wait === undefined ? null : Date.now() + wait;
        }
        return value;
      });
  }
  return cached;
}

/** How long until the last failed read may be tried again, or null when no retry is left (or nothing failed). */
export function rc3ConfigRetryDelay(): number | null {
  return retryAt === null ? null : Math.max(0, retryAt - Date.now());
}

/** Test seam: forget the cached config, the failures counted and the wait. */
export function resetRc3ConfigForTests(): void {
  cached = null;
  failures = 0;
  retryAt = null;
}

/** The server's switches, or null while loading or when the server cannot say. */
export function useRc3Config(): Rc3ServerConfig | null {
  const [config, setConfig] = useState<Rc3ServerConfig | null>(null);
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const read = () => {
      loadRc3Config().then((value) => {
        if (!live) return;
        setConfig(value);
        // S3-007 R-M1: a failed read is tried again a bounded number of times (shared by every reader).
        const delay = value === null ? rc3ConfigRetryDelay() : null;
        if (delay !== null) timer = setTimeout(read, delay);
      });
    };
    read();
    return () => {
      live = false;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, []);
  return config;
}

/**
 * The server's switches with the room page answered for this project: it is opened project by project, and where it is not,
 * the place tools stay. Until the answer is here (or when it cannot be read) the room page counts as off.
 */
export function useRc3ProjectConfig(projectId: string | null | undefined): Rc3ServerConfig | null {
  const config = useRc3Config();
  const [answer, setAnswer] = useState<{ projectId: string; rooms: boolean } | null>(null);
  const ask = Boolean(config?.roomRecords && projectId);
  useEffect(() => {
    if (!ask || !projectId) return;
    let live = true;
    fetch(`/api/rc3-config?projectId=${encodeURIComponent(projectId)}`)
      .then((response) => (response.ok ? (response.json() as Promise<Rc3ServerConfig>) : null))
      .catch(() => null)
      .then((value) => {
        if (live) setAnswer({ projectId, rooms: value?.roomRecords === true });
      });
    return () => {
      live = false;
    };
  }, [ask, projectId]);
  const rooms = answer?.projectId === projectId && answer?.rooms === true;
  return useMemo(() => (config?.roomRecords ? { ...config, roomRecords: rooms } : config), [config, rooms]);
}
