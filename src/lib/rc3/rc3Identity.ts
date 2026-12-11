"use client";

/**
 * Audit P1.3 (intent rc3-a-character-is-one-busy-image): a character's identity assets.
 *
 * Crops cut from the sheet go to keyframes and clips in place of the whole sheet. The identity record
 * holds three things: which character this one is a variant of (child and adult), the age note, and
 * the source constraints (a face never shown).
 */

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
  inheritsFrom: string;
  code: "VARIANT_HAIR_COLOUR" | "VARIANT_EYE_COLOUR";
  detail: string;
}

export interface Rc3IdentityList {
  rows: Rc3IdentityRow[];
  records: Record<string, Rc3IdentityRecord>;
  findings: Rc3IdentityFinding[];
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

export function fetchRc3Identity(projectId: string): Promise<Rc3IdentityList> {
  return call<Rc3IdentityList>(`?projectId=${encodeURIComponent(projectId)}`);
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
/** #1097 D14: the ending for a row whose face is hidden; nothing of the base's face is kept. */
const KEEP_IDENTITY_FACE_HIDDEN =
  "Keep the identity anchor's hair colour and build; take nothing of its face; change only what the age changes.";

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
 * S3-005 review R-6: a prompt without the same-person sentence a linked character's draw adds at its end
 * (`variantAnchorDetails`), however many times an earlier draw stored it there; any other prompt as it is.
 */
export function withoutVariantSentence(prompt: string): string {
  let own = prompt;
  while (own.endsWith(KEEP_IDENTITY) || own.endsWith(KEEP_IDENTITY_FACE_HIDDEN)) {
    const at = own.lastIndexOf(` ${SAME_PERSON}`);
    if (at < 0) break;
    own = own.slice(0, at);
  }
  return own;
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
