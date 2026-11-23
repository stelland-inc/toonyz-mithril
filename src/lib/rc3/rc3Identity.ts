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

export const isFaceHidden = (record: Rc3IdentityRecord | null | undefined): boolean =>
  Boolean(record?.constraints?.some((c) => c.kind === "face_hidden"));

/**
 * VIS-08 / SER-04: what a variant's sheet draw is anchored on. The base character's face crop, or its
 * sheet when the base has no usable crops, plus one sentence that keeps the colours. Null when the
 * row is not a variant or its base has no drawn sheet.
 */
export function variantAnchor(
  entityId: string,
  list: Rc3IdentityList | null,
  baseNames: Record<string, string>
): { imageUrl: string; sentence: string } | null {
  const record = list?.records?.[entityId];
  const baseId = record?.inheritsFrom;
  if (!baseId) return null;
  const base = list?.rows.find((r) => r.entityId === baseId);
  if (!base) return null;
  const imageUrl = (base.usable && base.crops?.crops.face) || base.sheetImageRef;
  if (!imageUrl) return null;
  const name = baseNames[baseId] || base.name || baseId;
  const age = record?.ageNote?.trim();
  const sentence =
    `This is the same person as ${name}${age ? `, ${age}` : " at another age"}. ` +
    `Keep the identity anchor's hair colour, eye colour and face shape; change only what the age changes.`;
  return { imageUrl, sentence };
}
