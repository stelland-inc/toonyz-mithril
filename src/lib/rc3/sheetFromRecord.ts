/**
 * C-12 (S3-202, M2): the looks the RC3 sheets step draws character sheets from, as the server answers them
 * (`GET /api/rc4-sheet-looks`, backend `app/api/routes/rc4_sheet_looks.py`), and what a draw records of them.
 *
 * The server composes each look from the script ID's approved Step 3 record version only; the page never composes one
 * (C-06's builder is the one place, `app/core/rc4_approved_look.py`). An answer that is not exactly as the server
 * writes it counts as no answer: every sheet is then drawn as today.
 */

import type { Rc3SheetFromRecord } from '@/components/Mithril/services/firestore/types';

export const SHEET_FROM_RECORD_SCHEMA = 'rc4.sheet_from_record.v1';

/** Why a sheet was drawn as today because the page had no answer (the server's own reasons come from its answer). */
export const READ_FAILED = 'page_read_failed';
export const NO_RUN = 'page_no_run';

/** Where one approved look came from. */
export interface Rc3SheetLookSource {
  recordKey: string;
  stateKey: string | null;
  version: number | null;
  digest: string | null;
  /** Why the face is hidden for the sheet ('source', 'rule', 'undecided'); empty when it is not. */
  faceHiddenBy: string[];
}

/** One script ID's approved sheet look: the words the sheet is drawn from, and where they came from. */
export interface Rc3SheetLook {
  text: string;
  source: Rc3SheetLookSource;
}

/** The server's answer for one run. */
export interface Rc3SheetLooks {
  /** Why no look was made at all (the Step 3 gate, a read that failed), or null. */
  refused: string | null;
  looks: Record<string, Rc3SheetLook>;
  /** Why each other script ID of the episode's links is drawn as today. */
  fallback: Record<string, string>;
}

const isMap = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);
const text = (value: unknown): string | null => (typeof value === 'string' && value.trim() !== '' ? value : null);
const orNull = <T>(value: unknown, ok: (v: unknown) => v is T): T | null => (ok(value) ? value : null);
const isString = (v: unknown): v is string => typeof v === 'string';
const isNumber = (v: unknown): v is number => typeof v === 'number' && Number.isInteger(v);

function sourceOf(value: unknown): Rc3SheetLookSource | null {
  if (!isMap(value) || !text(value.recordKey) || !Array.isArray(value.faceHiddenBy)) return null;
  if (!value.faceHiddenBy.every(isString)) return null;
  return {
    recordKey: value.recordKey as string,
    stateKey: orNull(value.stateKey, isString),
    version: orNull(value.version, isNumber),
    digest: orNull(value.digest, isString),
    faceHiddenBy: [...(value.faceHiddenBy as string[])],
  };
}

/** The server's answer as the page uses it, or null when it is not one (wrong schema, a look with no words or source). */
export function parseSheetLooks(body: unknown): Rc3SheetLooks | null {
  if (!isMap(body) || body.schema !== SHEET_FROM_RECORD_SCHEMA || !isMap(body.looks) || !Array.isArray(body.fallback)) {
    return null;
  }
  const looks: Record<string, Rc3SheetLook> = {};
  for (const [id, look] of Object.entries(body.looks)) {
    const words = isMap(look) ? text(look.text) : null;
    const source = isMap(look) ? sourceOf(look.source) : null;
    if (!words || !source) return null;
    looks[id] = { text: words, source };
  }
  const fallback: Record<string, string> = {};
  for (const item of body.fallback) {
    if (isMap(item) && text(item.id) && text(item.reason)) fallback[item.id as string] = item.reason as string;
  }
  return { refused: orNull(body.refused, isString), looks, fallback };
}

/** Read the answer for one run. Throws when it cannot be read or is not an answer. */
export async function fetchRc3SheetLooks(projectId: string, runId: string): Promise<Rc3SheetLooks> {
  const query = new URLSearchParams({ projectId, runId });
  const res = await fetch(`/api/rc4-sheet-looks?${query}`);
  const body = (await res.json().catch(() => null)) as unknown;
  if (!res.ok) throw new Error((isMap(body) && text(body.error)) || 'The approved looks could not be read.');
  const looks = parseSheetLooks(body);
  if (!looks) throw new Error('The approved looks could not be read.');
  return looks;
}

/** The backend's query for the proxy (`src/app/api/rc4-sheet-looks/route.ts`): the project and the run, nothing else. */
export function sheetLooksBackendQuery(params: URLSearchParams): URLSearchParams {
  return new URLSearchParams({ project_id: params.get('projectId') || '', run_id: params.get('runId') || '' });
}

/** The approved look of one script ID, or null (none, or no answer). */
export function sheetLookFor(looks: Rc3SheetLooks | null, id: string): Rc3SheetLook | null {
  if (!looks || !Object.prototype.hasOwnProperty.call(looks.looks, id)) return null;
  return looks.looks[id];
}

/**
 * What a draw records (`fromRecord` on its pending record and its landed `sheetDraw`): where its look came from, or why
 * it was drawn as today. `looks` is the answer the draw used; a string is why the page had none (`READ_FAILED`,
 * `NO_RUN`). An ID the answer does not name has no record (`no_record`, the server's word for it).
 */
export function fromRecordOf(looks: Rc3SheetLooks | string, id: string): Rc3SheetFromRecord {
  const base = { schema: SHEET_FROM_RECORD_SCHEMA };
  if (typeof looks === 'string') return { ...base, source: null, fallback: looks };
  const look = sheetLookFor(looks, id);
  if (look) return { ...base, source: { ...look.source, faceHiddenBy: [...look.source.faceHiddenBy] }, fallback: null };
  return { ...base, source: null, fallback: looks.refused ?? looks.fallback[id] ?? 'no_record' };
}
