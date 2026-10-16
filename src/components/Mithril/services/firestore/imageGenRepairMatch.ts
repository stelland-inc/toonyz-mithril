/**
 * Pure matching logic that repairs ImageGen frames saved with a wrong partIndex.
 *
 * Background: single-frame saves used to write `partIndex: input.partIndex ?? 0`,
 * so images generated for part >= 1 were stored as part 0 and Stage 8 (which
 * filters by part) never saw them. This module attributes such frames to their
 * real part WITHOUT guessing: every reassignment needs either an exact clipUid
 * match or several independent signals agreeing on exactly one part.
 *
 * No Firestore access here, so it is trivially unit-testable.
 */

/** Minimal frame shape (a subset of ImageGenFrameDocument). */
export interface RepairFrame {
  id: string;
  sceneIndex: number;
  clipIndex: number;
  partIndex?: number;
  frameLabel?: string;
  prompt?: string;
  backgroundId?: string;
  clipUid?: string;
  sceneUid?: string;
}

/** A storyboard clip, flattened for matching. */
export interface RepairClip {
  sceneIndex: number;
  clipIndex: number;
  clipUid?: string;
  sceneUid?: string;
  /** Every image prompt the clip carries (imagePrompt, imagePromptEnd, imagePromptA-D). */
  prompts: string[];
  /** Every backgroundId the clip carries (backgroundId, backgroundIdA-D). */
  backgroundIds: string[];
  /** Label suffixes the clip can produce: '' (digit-only), 'A'..'D'. Empty = unknown (neutral). */
  suffixes: string[];
}

export interface RepairPart {
  partIndex: number;
  clips: RepairClip[];
}

export type RepairReason = 'clipUid' | 'prompt' | 'collision';

export interface RepairAction {
  frameId: string;
  newPartIndex: number;
  reason: RepairReason;
  /** Identity of the matched clip, so the repair also backfills it onto the frame. */
  clipUid?: string;
  sceneUid?: string;
}

// ---- thresholds ---------------------------------------------------------------
/** Minimum prompt similarity for a prompt-based reassignment. */
export const PROMPT_MATCH_MIN = 0.6;
/** The winning part must beat every other part by at least this much. */
export const PROMPT_MARGIN_MIN = 0.15;
/** Weaker similarity floor, only usable together with the collision signal. */
export const COLLISION_MATCH_MIN = 0.3;
/** Margin used inside the collision logic. */
export const COLLISION_MARGIN_MIN = 0.1;
/** A part-0 frame whose similarity to part 0's clip is at least this is considered "claimed by part 0". */
export const PART0_CLAIM_MIN = 0.5;

// ---- text similarity ------------------------------------------------------------

export function normalizePrompt(text: string | null | undefined): string {
  return (text ?? '').toLowerCase().replace(/\s+/g, ' ').trim();
}

function tokens(normalized: string): Set<string> {
  return new Set(normalized.split(/[^\p{L}\p{N}]+/u).filter((tok) => tok.length > 0));
}

/**
 * Similarity in [0,1]. Equal or containment (one prompt is the other plus a
 * style prefix/suffix) counts as 1; otherwise token-set Jaccard.
 */
export function promptSimilarity(a: string | null | undefined, b: string | null | undefined): number {
  const na = normalizePrompt(a);
  const nb = normalizePrompt(b);
  if (!na || !nb) return 0;
  if (na === nb) return 1;
  const [short, long] = na.length <= nb.length ? [na, nb] : [nb, na];
  if (short.length >= 20 && long.includes(short)) return 1;
  const ta = tokens(na);
  const tb = tokens(nb);
  if (ta.size === 0 || tb.size === 0) return 0;
  let inter = 0;
  for (const tok of ta) if (tb.has(tok)) inter += 1;
  return inter / (ta.size + tb.size - inter);
}

function bestPromptSimilarity(frame: RepairFrame, clip: RepairClip): number {
  let best = 0;
  for (const p of clip.prompts) best = Math.max(best, promptSimilarity(frame.prompt, p));
  return best;
}

function labelSuffix(label: string | undefined): string {
  const last = (label ?? '').trim().slice(-1).toUpperCase();
  return last === 'A' || last === 'B' || last === 'C' || last === 'D' ? last : '';
}

/** Frame label is something this clip can produce (neutral when the clip lists no suffixes). */
function labelConsistent(frame: RepairFrame, clip: RepairClip): boolean {
  if (clip.suffixes.length === 0) return true;
  return clip.suffixes.includes(labelSuffix(frame.frameLabel));
}

/** Both sides name a background and none of them agree = conflict. */
function backgroundConflict(frame: RepairFrame, clip: RepairClip): boolean {
  const fb = (frame.backgroundId ?? '').trim();
  const cbs = clip.backgroundIds.map((b) => b.trim()).filter(Boolean);
  if (!fb || cbs.length === 0) return false;
  return !cbs.includes(fb);
}

// ---- helpers ---------------------------------------------------------------------

const effectivePart = (f: RepairFrame) => f.partIndex ?? 0;

function clipAt(part: RepairPart, frame: RepairFrame): RepairClip | undefined {
  return part.clips.find((c) => c.sceneIndex === frame.sceneIndex && c.clipIndex === frame.clipIndex);
}

function findPartsByClipUid(parts: RepairPart[], clipUid: string): Array<{ part: RepairPart; clip: RepairClip }> {
  const hits: Array<{ part: RepairPart; clip: RepairClip }> = [];
  for (const part of parts) {
    const clip = part.clips.find((c) => c.clipUid === clipUid);
    if (clip) hits.push({ part, clip });
  }
  return hits;
}

interface Candidate {
  part: RepairPart;
  clip: RepairClip;
  sim: number;
  labelOk: boolean;
  bgConflict: boolean;
}

function candidatesFor(frame: RepairFrame, parts: RepairPart[]): Candidate[] {
  const out: Candidate[] = [];
  for (const part of parts) {
    const clip = clipAt(part, frame);
    if (!clip) continue;
    out.push({
      part,
      clip,
      sim: bestPromptSimilarity(frame, clip),
      labelOk: labelConsistent(frame, clip),
      bgConflict: backgroundConflict(frame, clip),
    });
  }
  return out;
}

const groupKey = (f: RepairFrame) => `${f.sceneIndex}|${f.clipIndex}|${(f.frameLabel ?? '').trim().toUpperCase()}`;

// ---- main planner ------------------------------------------------------------------

/**
 * Plans partIndex corrections. Never mutates; returns only the frames to move.
 *
 * 1. clipUid (deterministic): a frame carrying a clipUid that exists in exactly
 *    one part belongs to that part.
 * 2. prompt (legacy, stored as part 0, no clipUid): reassigned only when the
 *    best part has similarity >= PROMPT_MATCH_MIN, a consistent label, no
 *    background conflict and beats all other parts by PROMPT_MARGIN_MIN, and
 *    that part is not 0.
 * 3. collision: two things cannot both be (part 0, same clip, same label). With
 *    exactly two claimants (counting a clipUid-verified part-0 frame), the one
 *    that fits part 0 less moves, but only to a part that clears the weaker
 *    COLLISION_MATCH_MIN floor with a clear margin.
 * Anything else is left alone.
 */
export function planImageGenPartRepair(frames: RepairFrame[], parts: RepairPart[]): RepairAction[] {
  const actions = new Map<string, RepairAction>();
  if (parts.length < 2) return [];

  // Step 1: clipUid frames.
  const certainPart0: RepairFrame[] = [];
  const legacyPart0: RepairFrame[] = [];
  for (const f of frames) {
    if (f.clipUid) {
      const hits = findPartsByClipUid(parts, f.clipUid);
      if (hits.length === 1) {
        const { part, clip } = hits[0];
        if (part.partIndex !== effectivePart(f)) {
          actions.set(f.id, {
            frameId: f.id,
            newPartIndex: part.partIndex,
            reason: 'clipUid',
            clipUid: clip.clipUid,
            sceneUid: clip.sceneUid,
          });
        } else if (part.partIndex === 0) {
          certainPart0.push(f);
        }
      }
      continue; // frames with a clipUid never go through heuristics
    }
    if (effectivePart(f) === 0) legacyPart0.push(f);
  }

  // Step 2: prompt-based, one frame at a time.
  const unresolved: RepairFrame[] = [];
  for (const f of legacyPart0) {
    const cands = candidatesFor(f, parts);
    const eligible = cands
      .filter((c) => c.sim >= PROMPT_MATCH_MIN && c.labelOk && !c.bgConflict)
      .sort((a, b) => b.sim - a.sim);
    const best = eligible[0];
    if (best) {
      const others = cands.filter((c) => c !== best);
      const secondSim = others.reduce((m, c) => Math.max(m, c.sim), 0);
      if (best.sim - secondSim >= PROMPT_MARGIN_MIN) {
        if (best.part.partIndex !== 0) {
          actions.set(f.id, {
            frameId: f.id,
            newPartIndex: best.part.partIndex,
            reason: 'prompt',
            clipUid: best.clip.clipUid,
            sceneUid: best.clip.sceneUid,
          });
        }
        continue; // clear winner (part 0 included): resolved
      }
    }
    unresolved.push(f);
  }

  // Step 3: collisions on (scene, clip, label) among part-0 claimants.
  const groups = new Map<string, RepairFrame[]>();
  for (const f of unresolved) {
    const key = groupKey(f);
    groups.set(key, [...(groups.get(key) ?? []), f]);
  }
  for (const [key, legacy] of groups) {
    const certain = certainPart0.filter((c) => groupKey(c) === key).length;
    if (certain + legacy.length !== 2) continue; // only the unambiguous pair case
    let mover: RepairFrame | undefined;
    if (certain === 1 && legacy.length === 1) {
      mover = legacy[0];
    } else if (certain === 0 && legacy.length === 2) {
      const part0 = parts.find((p) => p.partIndex === 0);
      const clip0 = part0 ? clipAt(part0, legacy[0]) : undefined;
      if (!clip0) continue;
      const s0 = bestPromptSimilarity(legacy[0], clip0);
      const s1 = bestPromptSimilarity(legacy[1], clip0);
      if (Math.abs(s0 - s1) < COLLISION_MARGIN_MIN) continue;
      mover = s0 > s1 ? legacy[1] : legacy[0];
    }
    if (!mover) continue;
    const nonZero = candidatesFor(mover, parts)
      .filter((c) => c.part.partIndex !== 0 && c.labelOk && !c.bgConflict)
      .sort((a, b) => b.sim - a.sim);
    const top = nonZero[0];
    if (!top || top.sim < COLLISION_MATCH_MIN) continue;
    const runnerUp = nonZero[1];
    if (runnerUp && top.sim - runnerUp.sim < COLLISION_MARGIN_MIN) continue;
    actions.set(mover.id, {
      frameId: mover.id,
      newPartIndex: top.part.partIndex,
      reason: 'collision',
      clipUid: top.clip.clipUid,
      sceneUid: top.clip.sceneUid,
    });
  }

  return [...actions.values()];
}

/**
 * Frames still stored as part 0 that cannot be attributed automatically but whose
 * (scene, clip) exists in `selectedPart` and are not claimed by part 0's own clips.
 * Used by the manual "assign to this part" banner. Call it with the frames AFTER
 * the automatic repair has been applied.
 */
export function findUnattributedFrames(
  frames: RepairFrame[],
  parts: RepairPart[],
  selectedPart: number,
): string[] {
  if (selectedPart <= 0) return [];
  const sel = parts.find((p) => p.partIndex === selectedPart);
  if (!sel) return [];
  const part0 = parts.find((p) => p.partIndex === 0);

  const certain = new Map<string, number>();
  const legacy: RepairFrame[] = [];
  for (const f of frames) {
    if (effectivePart(f) !== 0) continue;
    if (f.clipUid) {
      const hits = findPartsByClipUid(parts, f.clipUid);
      if (hits.length === 1 && hits[0].part.partIndex === 0) {
        certain.set(groupKey(f), (certain.get(groupKey(f)) ?? 0) + 1);
      }
      continue; // identity known: never "unattributed"
    }
    legacy.push(f);
  }

  const byKey = new Map<string, RepairFrame[]>();
  for (const f of legacy) {
    if (!clipAt(sel, f)) continue;
    const key = groupKey(f);
    byKey.set(key, [...(byKey.get(key) ?? []), f]);
  }

  const result: string[] = [];
  for (const [key, group] of byKey) {
    const selClip = clipAt(sel, group[0])!;
    const usable = group.filter((f) => labelConsistent(f, selClip));
    if (usable.length === 0) continue;
    const clip0 = part0 ? clipAt(part0, usable[0]) : undefined;
    // How many of these can legitimately be part 0's own frame?
    const slots = clip0 ? Math.max(0, 1 - (certain.get(key) ?? 0)) : 0;
    const sim0 = (f: RepairFrame) => (clip0 ? bestPromptSimilarity(f, clip0) : 0);
    const ranked = [...usable].sort((a, b) => sim0(b) - sim0(a));
    ranked.forEach((f, i) => {
      const claimed = !!clip0 && i < slots && sim0(f) >= PART0_CLAIM_MIN;
      if (!claimed) result.push(f.id);
    });
  }
  return result;
}
