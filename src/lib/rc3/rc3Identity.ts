"use client";

/**
 * Audit P1.3 (intent rc3-a-character-is-one-busy-image): a character's identity assets.
 *
 * Crops cut from the sheet go to keyframes and clips in place of the whole sheet. The identity record
 * holds three things: which character this one is a variant of (child and adult), the age note, and
 * the source constraints (a face never shown).
 */

import { spellId } from "@/components/Mithril/Rc3Script/utils/entityLabels";

export type Rc3CropKind = "face" | "body" | "torso";

export interface Rc3IdentityCrops {
  key: string;
  status: "auto" | "approved" | "rejected";
  crops: Partial<Record<Rc3CropKind, string>>;
  errors?: string[];
  hairColour?: string | null;
  eyeColour?: string | null;
  printedText?: boolean;
}

export interface Rc3IdentityRecord {
  inheritsFrom: string | null;
  ageNote: string;
  constraints: Array<{ kind: "face_hidden"; note?: string }>;
  version?: number;
}

export interface Rc3IdentityRow {
  entityId: string;
  name: string;
  sheetImageRef: string;
  crops: Rc3IdentityCrops | null;
  usable: boolean;
  record: Rc3IdentityRecord | null;
}

export interface Rc3IdentityFinding {
  entityId: string;
  /** CC-12 (age switch): the base state's script ID compared with, in place of the `inheritsFrom` link. */
  inheritsFrom: string;
  /** CC-12 (age switch): the record both stand for. */
  recordKey?: string;
  code: "VARIANT_HAIR_COLOUR" | "VARIANT_EYE_COLOUR";
  detail: string;
}

/**
 * CC-12 (owner decision D-CC-2; the server's age switch): a variant of an approved Step 3 record (one person at another
 * age than its base), what its sheet is anchored on: the base state's first approved ID and its approved face crop.
 */
export interface Rc3VariantBase {
  baseId: string;
  recordKey: string;
  stateKey: string;
  baseState: string;
  /** The anchors the variant shares with its base (`rc4_age_variants.SHARED_ANCHORS`). */
  sharedAnchors: string[];
  /**
   * The base state's approved face crop, or null (then no anchor is used). D-1: never used for a face-hidden variant,
   * which is anchored on the base row's torso crop, else its sheet, with or without it.
   */
  faceUrl: string | null;
  /** Review M-1: the approved digest of `faceUrl`, which the server read and matched before giving it. */
  faceSha256?: string | null;
  /** Why there is no face: no approved crop, its bytes changed, or it could not be read. */
  faceRefused?: string;
}

export interface Rc3IdentityList {
  rows: Rc3IdentityRow[];
  records: Record<string, Rc3IdentityRecord>;
  findings: Rc3IdentityFinding[];
  /**
   * CC-12: sent only with the server's age switch on. When present, a variant's anchor comes from here alone, never
   * from `inheritsFrom` (an ID that is not in it has none).
   */
  variantBases?: Record<string, Rc3VariantBase>;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/rc3-identity${path}`, init);
  const data = (await response.json().catch(() => ({}))) as T & { error?: string; code?: string };
  if (!response.ok) {
    const error = new Error(data?.error || "Request failed") as Error & { code?: string };
    error.code = data?.code;
    throw error;
  }
  return data;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export function fetchRc3Identity(projectId: string, runId: string | null = null): Promise<Rc3IdentityList> {
  const run = runId ? `&runId=${encodeURIComponent(runId)}` : "";
  return call<Rc3IdentityList>(`?projectId=${encodeURIComponent(projectId)}${run}`);
}

export function cutRc3Crops(projectId: string, entityId: string, force = false) {
  return call<{ crops: Rc3IdentityCrops; usable: boolean }>("/crops", json("POST", { projectId, entityId, force }));
}

export function decideRc3Crops(projectId: string, entityId: string, decision: "approved" | "rejected") {
  return call<{ crops: Rc3IdentityCrops; usable: boolean }>("/decision", json("POST", { projectId, entityId, decision }));
}

/**
 * Step 3 M0 (S3-005, fix pass 5): `baseVersion` is the stored version the PD's form started from (0: no record yet);
 * the server writes nothing if the record was saved again since (409, code `record_changed`).
 */
export function saveRc3IdentityRecord(projectId: string, entityId: string, record: Rc3IdentityRecord, baseVersion?: number) {
  const { inheritsFrom, ageNote, constraints } = record;
  return call<{ record: Rc3IdentityRecord }>(
    "/record",
    json("PUT", { projectId, entityId, inheritsFrom, ageNote, constraints, ...(baseVersion === undefined ? {} : { baseVersion }) })
  );
}

/**
 * Step 3 M0 (S3-005): whether following the saved variant links from `start` reaches `target` (`start` included), as
 * the server's `rc3_identity.leads_to` does. Linking `target` to `start` would then make a loop. The walk stops at a
 * character already seen, so links already looping elsewhere never hang it.
 */
export function leadsTo(start: string | null | undefined, target: string, records: Record<string, Rc3IdentityRecord> | null | undefined): boolean {
  const seen = new Set<string>();
  for (let at = start ?? null; at && !seen.has(at); at = records?.[at]?.inheritsFrom ?? null) {
    if (at === target) return true;
    seen.add(at);
  }
  return false;
}

/** The server's refusal codes for a record (422 `invalid_record`, joined in the message). */
export const RECORD_LOOP = "INHERITS_FROM_LOOP";
export const RECORD_UNKNOWN_BASE = "INHERITS_FROM_UNKNOWN";
/** Fix pass 5: the record was saved again after the form started (409; the error's `code`). */
export const RECORD_CHANGED_CODE = "record_changed";
/** O-14: the save kept colliding with other saves of the project; nothing was written (503; the error's `code`). */
export const RECORD_BUSY_CODE = "record_busy";

export const isFaceHidden = (record: Rc3IdentityRecord | null | undefined): boolean =>
  Boolean(record?.constraints?.some((c) => c.kind === "face_hidden"));

/** M0 CP1.2: a variant anchor with what the page shows about it: whose identity it is, and which picture it is. */
export interface Rc3VariantAnchorDetails {
  /** The base character this row is linked to. */
  baseId: string;
  /** The name the sentence uses for the base. */
  baseName: string;
  /**
   * The picture sent first: the base's face crop, or its whole sheet when it has no usable crops. #1097 D14: for a row
   * whose face is hidden, the base's neck-down (torso) crop instead of its face, else its sheet.
   */
  imageUrl: string;
  /** Which of these `imageUrl` is. */
  source: "face" | "torso" | "sheet";
  /** The sentence added after the prompt. */
  sentence: string;
}

/** The first and last words of the same-person sentence (`withoutVariantSentence` finds it by them). */
const SAME_PERSON = "This is the same person as ";
const KEEP_IDENTITY =
  "Keep the identity anchor's hair colour, eye colour and face shape; change only what the age changes.";
/** CC-12: the same sentence for a variant whose record says its hair colour changes with the age. */
const KEEP_IDENTITY_NOT_HAIR = "Keep the identity anchor's eye colour and face shape; change only what the age changes.";
/** #1097 D14: the ending for a row whose face is hidden; nothing of the base's face is kept. */
const KEEP_IDENTITY_FACE_HIDDEN =
  "Keep the identity anchor's hair colour and build; take nothing of its face; change only what the age changes.";
/** D-1: the face-hidden ending for a variant whose record says its hair colour changes with the age (CC-12). */
const KEEP_IDENTITY_FACE_HIDDEN_NOT_HAIR =
  "Keep the identity anchor's build; take nothing of its face; change only what the age changes.";
const KEEPS = [KEEP_IDENTITY, KEEP_IDENTITY_NOT_HAIR, KEEP_IDENTITY_FACE_HIDDEN, KEEP_IDENTITY_FACE_HIDDEN_NOT_HAIR];

/**
 * VIS-08 / SER-04: what a variant's sheet draw is anchored on. The base character's face crop, or its
 * sheet when the base has no usable crops, plus one sentence that keeps the colours. Null when the
 * row is not a variant or its base has no drawn sheet. M0 CP1.2: with the base and which picture it is, so the page
 * shows exactly what a draw uses; `variantAnchor` is the same answer without them.
 */
export function variantAnchorDetails(
  entityId: string,
  list: Rc3IdentityList | null,
  baseNames: Record<string, string>
): Rc3VariantAnchorDetails | null {
  const record = list?.records?.[entityId];
  if (list?.variantBases) return recordAnchor(entityId, list, baseNames, record);
  const baseId = record?.inheritsFrom;
  if (!baseId) return null;
  const base = list?.rows.find((r) => r.entityId === baseId);
  if (!base) return null;
  // #1097 D14: a hidden face is anchored on the base's neck-down crop, as keyframes are (backend `rc3_identity.choose`).
  const hidden = isFaceHidden(record);
  const kind = hidden ? "torso" : "face";
  const crop = (base.usable && base.crops?.crops[kind]) || "";
  const imageUrl = crop || base.sheetImageRef;
  if (!imageUrl) return null;
  const name = baseNames[baseId] || base.name || baseId;
  const age = record?.ageNote?.trim();
  const sentence =
    `${SAME_PERSON}${name}${age ? `, ${age}` : " at another age"}. ${hidden ? KEEP_IDENTITY_FACE_HIDDEN : KEEP_IDENTITY}`;
  return { baseId, baseName: name, imageUrl, source: crop ? kind : "sheet", sentence };
}

/**
 * CC-12 (the server's age switch): a variant's anchor from its approved Step 3 record: the base state's approved face
 * crop, never a whole sheet and never `inheritsFrom`. Null when the ID is no variant or the base has no approved face.
 *
 * D-1 (#1097 D14 under the switch): a hidden face is an approved constraint, so a variant whose record is `face_hidden`
 * is never anchored on the base's face. It takes the record base's neck-down (torso) crop, else that base's sheet, with
 * the sentence that keeps hair colour (while the record shares it) and build only; no approved face is needed.
 */
function recordAnchor(
  entityId: string,
  list: Rc3IdentityList,
  baseNames: Record<string, string>,
  record: Rc3IdentityRecord | undefined
): Rc3VariantAnchorDetails | null {
  const base = list.variantBases?.[entityId];
  if (!base) return null;
  const hidden = isFaceHidden(record);
  const row = list.rows.find((r) => r.entityId === base.baseId);
  const torso = (row?.usable && row.crops?.crops.torso) || "";
  const imageUrl = hidden ? torso || row?.sheetImageRef : base.faceUrl;
  if (!imageUrl) return null;
  // Review L-1: a base the page and the list do not name is spelled out from its ID, never sent raw
  const name = baseNames[base.baseId] || row?.name || spellId(base.baseId);
  const age = record?.ageNote?.trim();
  const hair = base.sharedAnchors.includes("hairColour");
  const keep = hidden
    ? hair ? KEEP_IDENTITY_FACE_HIDDEN : KEEP_IDENTITY_FACE_HIDDEN_NOT_HAIR
    : hair ? KEEP_IDENTITY : KEEP_IDENTITY_NOT_HAIR;
  const sentence = `${SAME_PERSON}${name}${age ? `, ${age}` : " at another age"}. ${keep}`;
  const source = hidden ? (torso ? "torso" : "sheet") : "face";
  return { baseId: base.baseId, baseName: name, imageUrl, source, sentence };
}

/**
 * S3-005 review R-6: a prompt without the same-person sentence a linked character's draw adds at its end
 * (`variantAnchorDetails`), however many times an earlier draw stored it there; any other prompt as it is.
 */
export function withoutVariantSentence(prompt: string): string {
  let own = prompt;
  while (KEEPS.some((keep) => own.endsWith(keep))) {
    const at = own.lastIndexOf(` ${SAME_PERSON}`);
    if (at < 0) break;
    own = own.slice(0, at);
  }
  return own;
}

/**
 * A series sheet of the same person at another age, as the anchor of a character that has no link in the project:
 * the sentence of `variantAnchorDetails` without an age note.
 */
export function seriesSheetAnchor(entityId: string, name: string, imageUrl: string): Rc3VariantAnchorDetails {
  return {
    baseId: entityId,
    baseName: name,
    imageUrl,
    source: "sheet",
    sentence: `${SAME_PERSON}${name} at another age. ${KEEP_IDENTITY}`,
  };
}

/** The anchor picture and sentence of `variantAnchorDetails` (the shape S3-008's golden file pins). */
export function variantAnchor(
  entityId: string,
  list: Rc3IdentityList | null,
  baseNames: Record<string, string>
): { imageUrl: string; sentence: string } | null {
  const details = variantAnchorDetails(entityId, list, baseNames);
  return details ? { imageUrl: details.imageUrl, sentence: details.sentence } : null;
}
