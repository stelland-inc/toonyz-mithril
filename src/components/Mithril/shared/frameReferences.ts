/**
 * The reference images for one scene frame, and what each one is for (#967).
 *
 * Replaces five copies of `collectReferenceUrls`. Sheets come from the adaptation clip's roster first
 * (so a prompt that names a character in plain text still gets the sheet), then from the prompt text;
 * every reference carries a role; the list is capped at what the backend accepts and drops the lowest
 * priority first. Pure: the components resolve their own assets and hand them in.
 */

import { characterBaseKey, type SheetLike } from './sheetMatching';
import { humanizeIdTokens, shortDisplayName } from './displayName';
import { selectReferenceSheets, type ClipCharacters } from './referenceSelection';

export type ReferenceRole = 'sheet' | 'background' | 'master' | 'ref_frame' | 'prior_frame' | 'upload';
export type PriorFramePolicy = 'legacy' | 'identity_only' | 'off';

export const REFERENCE_ROLES: readonly ReferenceRole[] = ['sheet', 'background', 'master', 'ref_frame', 'prior_frame', 'upload'];

/** Backend `max_reference_images`. */
export const MAX_FRAME_REFERENCES = 10;
/** The most earlier frames `legacy` attaches (today's behaviour). */
export const LEGACY_PRIOR_FRAME_LIMIT = 4;
const IDENTITY_ONLY_PRIOR_FRAME_LIMIT = 2;
const MASTERS_PER_CHARACTER = 2;
export const MAX_LABEL_CHARS = 80;

export interface FrameReference {
  url: string;
  role: ReferenceRole;
  /** Glossary token when one applies (C_/I_/B_), else null. */
  id: string | null;
  /** Sent to the model: "C_SEOLYONGHO_ADULT (설용호)": token first, readable name second. */
  label: string;
}

export interface FrameSheetInput {
  id: string;
  name: string;
  imageUrl: string;
  /** `local`: the user replaced or added it on this stage. `propdesigner`: the generated sheet. */
  source: 'local' | 'propdesigner';
  /** A local entry the user removed: it blocks the PropDesigner sheet with the same id. */
  isRemoved?: boolean;
}

export interface MasterReferenceInput {
  url: string;
  /** Matches a sheet's character key (`characterBaseKey`), or the master id upper-cased. */
  characterKey: string;
  name: string;
}

export interface PriorFrameInput {
  url: string;
  characterKey: string;
  partIndex: number;
  /** "2A": what the card calls this frame. */
  frameLabel: string;
}

export interface BuildFrameReferencesInput {
  prompt: string;
  /** The frame's adaptation clip, or null/undefined when none could be joined (the prompt decides). */
  clip?: ClipCharacters | null;
  sheets: FrameSheetInput[];
  background?: { url: string; name: string } | null;
  masterRefs: MasterReferenceInput[];
  /** Newest first. */
  priorFrames: PriorFrameInput[];
  refFrame?: { url: string; label: string } | null;
  partIndex: number;
  policy: PriorFramePolicy;
  /** Defaults to the backend limit. */
  cap?: number;
}

/** One line, no control characters, capped. The backend cleans again; neither side trusts the other. */
export function sanitizeReferenceLabel(label: string): string {
  const isControl = (code: number) => code < 32 || (code >= 127 && code <= 159) || code === 8232 || code === 8233;
  const cleaned = Array.from(label, (ch) => (isControl(ch.codePointAt(0) ?? 0) ? ' ' : ch)).join('');
  return cleaned.replace(/ {2,}/g, ' ').trim().slice(0, MAX_LABEL_CHARS).trim();
}

const GLOSSARY_TOKEN = /^[CIB]_/i;
/** The glossary token at the start of an id or name, without the description the converter can glue on. */
const TOKEN_IN_TEXT = /^[CIB]_[A-Za-z0-9가-힣]+(?:_[A-Za-z0-9가-힣]+)*/i;

function sheetLabel(sheet: FrameSheetInput, boundId: string): string {
  const token = [boundId, sheet.id, sheet.name].map((v) => TOKEN_IN_TEXT.exec(v)?.[0] ?? '').find(Boolean) ?? '';
  const readable = humanizeIdTokens(shortDisplayName(sheet.name) || sheet.id) || sheet.name || sheet.id;
  const label = token && readable !== token ? `${token} (${readable})` : readable || token;
  return sanitizeReferenceLabel(label);
}

const urlKey = (url: string) => url.split('?')[0];

const keysOf = (sheet: SheetLike) =>
  [characterBaseKey(sheet.id), characterBaseKey(sheet.name)].filter((k): k is string => !!k);

export function buildFrameReferences(input: BuildFrameReferencesInput): FrameReference[] {
  const cap = input.cap ?? MAX_FRAME_REFERENCES;
  const out: FrameReference[] = [];
  const seen = new Set<string>();
  const add = (ref: FrameReference) => {
    if (!ref.url || out.length >= cap) return;
    const key = urlKey(ref.url);
    if (seen.has(key)) return;
    seen.add(key);
    out.push({ ...ref, label: sanitizeReferenceLabel(ref.label) });
  };

  // Local entries replace a PropDesigner sheet with the same id; a removed one blocks it.
  const byId = new Map<string, FrameSheetInput>();
  for (const sheet of input.sheets) {
    const existing = byId.get(sheet.id);
    if (!existing || (sheet.source === 'local' && existing.source !== 'local')) byId.set(sheet.id, sheet);
  }
  const candidates = [...byId.values()];
  const selected = selectReferenceSheets(input.prompt, candidates, input.clip);

  const rosterIds = new Set([input.clip?.focusCharacter, ...(input.clip?.charactersFeatured ?? [])].filter((v): v is string => !!v));
  const usable = selected.filter(({ sheet }) => !sheet.isRemoved && !!sheet.imageUrl);
  // selectReferenceSheets already lists roster characters before the prompt-only matches.
  const ordered = [
    ...usable.filter(({ id }) => rosterIds.has(id)),
    ...usable.filter(({ id }) => !rosterIds.has(id)),
  ];
  const attachedKeys = new Set<string>();
  for (const { sheet, id } of ordered) {
    if (out.length >= cap) break;
    add({
      url: sheet.imageUrl,
      role: sheet.source === 'local' ? 'upload' : 'sheet',
      id: GLOSSARY_TOKEN.test(id) ? id : null,
      label: sheetLabel(sheet, id),
    });
    keysOf(sheet).forEach((k) => attachedKeys.add(k));
    if (GLOSSARY_TOKEN.test(id)) {
      const k = characterBaseKey(id);
      if (k) attachedKeys.add(k);
    }
  }

  if (input.background?.url) {
    add({ url: input.background.url, role: 'background', id: null, label: `Background: ${input.background.name}` });
  }

  const perMaster = new Map<string, number>();
  for (const m of input.masterRefs) {
    const n = perMaster.get(m.characterKey) ?? 0;
    if (n >= MASTERS_PER_CHARACTER) continue;
    perMaster.set(m.characterKey, n + 1);
    add({ url: m.url, role: 'master', id: null, label: `Character: ${m.name}` });
  }

  if (input.refFrame?.url) {
    add({ url: input.refFrame.url, role: 'ref_frame', id: null, label: input.refFrame.label });
  }

  for (const prior of selectPriorFrames(input.priorFrames, input.policy, input.partIndex, attachedKeys)) {
    add({ url: prior.url, role: 'prior_frame', id: null, label: `Frame ${prior.frameLabel}` });
  }
  return out;
}

function selectPriorFrames(
  frames: PriorFrameInput[],
  policy: PriorFramePolicy,
  partIndex: number,
  attachedKeys: Set<string>,
): PriorFrameInput[] {
  if (policy === 'off') return [];
  if (policy === 'legacy') return frames.slice(0, LEGACY_PRIOR_FRAME_LIMIT);

  // identity_only: this part only, at most 2 in all; a character that already has a sheet gets 1.
  const perKey = new Map<string, number>();
  const picked: PriorFrameInput[] = [];
  for (const frame of frames) {
    if (picked.length >= IDENTITY_ONLY_PRIOR_FRAME_LIMIT) break;
    if (frame.partIndex !== partIndex) continue;
    const used = perKey.get(frame.characterKey) ?? 0;
    const allowed = attachedKeys.has(frame.characterKey) ? 1 : IDENTITY_ONLY_PRIOR_FRAME_LIMIT;
    if (used >= allowed) continue;
    perKey.set(frame.characterKey, used + 1);
    picked.push(frame);
  }
  return picked;
}
