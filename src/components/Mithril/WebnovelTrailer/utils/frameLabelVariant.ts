export type ClipVariant = 'A' | 'B' | 'C' | 'D';

/**
 * Maps a Stage 7 frameLabel to the Stage 8 start-image variant slot.
 * - Labels ending with A-D (case-insensitive), e.g. "3A" / "3B": that letter.
 * - Digit-only labels (single-image clips, e.g. "3"): 'A' (the clip's start image).
 * - Empty / missing / any other trailing character: null.
 *
 * NOTE: this is a pure label parser. Whether a trailing A/B means a directing
 * variant or a start/end frame depends on the generator — use resolveFrameRole.
 */
export function variantFromFrameLabel(label: string | null | undefined): ClipVariant | null {
  const trimmed = (label ?? '').trim();
  if (!trimmed) return null;
  const last = trimmed.slice(-1).toUpperCase();
  if (last === 'A' || last === 'B' || last === 'C' || last === 'D') return last;
  if (/[0-9]/.test(last)) return 'A';
  return null;
}

/**
 * What a Stage 7 frame is for the Stage 8 clip card.
 * - 'single':  the only image of a clip (webnovel generator, label "3")
 * - 'start':   start frame of a start/end pair (webnovel generator, label "3A")
 * - 'end':     end frame of a start/end pair (webnovel generator, label "3B")
 * - 'variant': one of the directing variants A-D (regular ImageGenerator, label "3A".."3D")
 */
export type FrameRole = 'single' | 'start' | 'end' | 'variant';

/** Which Stage 7 generator produced the frame. */
export type FrameGenerator = 'webnovel' | 'regular';

export interface FrameRoleInput {
  frameLabel?: string | null;
  /** Persisted role (new docs). Wins over inference. */
  frameRole?: FrameRole | null;
  /** Persisted variant letter (role 'variant'). */
  variant?: ClipVariant | null;
  /** Only the regular ImageGenerator sets this (Device/Action/Expression/Mood). */
  attentionLabel?: string | null;
}

export interface ResolvedFrameRole {
  role: FrameRole;
  /** Variant slot for role 'variant'; null for single/start/end. */
  variant: ClipVariant | null;
}

const ROLES: FrameRole[] = ['single', 'start', 'end', 'variant'];

/**
 * Resolves a frame's role. Persisted `frameRole` wins; otherwise inferred from
 * the generator (`hint`, which Stage 8 knows from the project's stage config).
 * Without a hint, a frame carrying `attentionLabel` is regular-generator
 * (only that generator sets it); everything else is treated as webnovel.
 */
export function resolveFrameRole(
  frame: FrameRoleInput,
  hint?: FrameGenerator | null,
): ResolvedFrameRole | null {
  const label = (frame.frameLabel ?? '').trim();
  if (frame.frameRole && ROLES.includes(frame.frameRole)) {
    if (frame.frameRole !== 'variant') return { role: frame.frameRole, variant: null };
    return { role: 'variant', variant: frame.variant ?? variantFromFrameLabel(label) ?? 'A' };
  }
  if (!label) return null;
  const last = label.slice(-1).toUpperCase();
  const isDigit = /[0-9]/.test(last);
  const isLetter = last === 'A' || last === 'B' || last === 'C' || last === 'D';
  if (!isDigit && !isLetter) return null;

  const generator: FrameGenerator = hint ?? (frame.attentionLabel ? 'regular' : 'webnovel');
  if (generator === 'regular') {
    return { role: 'variant', variant: isDigit ? 'A' : (last as ClipVariant) };
  }
  if (isDigit) return { role: 'single', variant: null };
  if (last === 'A') return { role: 'start', variant: null };
  if (last === 'B') return { role: 'end', variant: null };
  return { role: 'variant', variant: last as ClipVariant };
}
