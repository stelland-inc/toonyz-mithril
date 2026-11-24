"use client";

import { useEffect, useState } from "react";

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
  /** Audit P2.5: the sheets step offers sheets other episodes of the series drew. */
  seriesAssets?: boolean;
  /** Audit P1.4: place sets: record, plates by wall, people checks (rc3.v2). */
  placeSets?: boolean;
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
  /** R-1: frames are drawn in order within a scene, so "redraw from here, in order" is offered. */
  sequentialKeyframes?: boolean;
  /** R-2: a redraw is sent its scene neighbours, so it waits while a neighbour is being drawn. */
  neighbourRedraw?: boolean;
  /** Owner decision R3: the rates Make again and Re-voice are estimated with. */
  clipCost?: Rc3ClipCostRates;
}

let cached: Promise<Rc3ServerConfig | null> | null = null;

export function loadRc3Config(): Promise<Rc3ServerConfig | null> {
  if (!cached) {
    cached = fetch("/api/rc3-config")
      .then((response) => (response.ok ? (response.json() as Promise<Rc3ServerConfig>) : null))
      .catch(() => null);
  }
  return cached;
}

/** Test seam: forget the cached config. */
export function resetRc3ConfigForTests(): void {
  cached = null;
}

/** The server's switches, or null while loading or when the server cannot say. */
export function useRc3Config(): Rc3ServerConfig | null {
  const [config, setConfig] = useState<Rc3ServerConfig | null>(null);
  useEffect(() => {
    let live = true;
    loadRc3Config().then((value) => {
      if (live) setConfig(value);
    });
    return () => {
      live = false;
    };
  }, []);
  return config;
}
