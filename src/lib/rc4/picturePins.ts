/**
 * CC-1 (character consistency audit 2026-12-11): the owner's picture pins for approved character states
 * (`/api/rc4-picture-pins`). A pin names the picture the state's sheet held when the owner pinned it, under one approved
 * version of the record; a newer approval of the record makes it old (pin again).
 */

export interface PicturePin {
  recordKey: string;
  stateKey: string;
  version: number;
  cardId: string;
  imageRef: string;
  drawnAt?: number | null;
  at?: string | null;
}

export type PinStatus = 'pinned' | 'changed' | 'old' | 'none';

const KEY = /^[A-Za-z0-9_-]{1,128}$/;

/** The backend query for a list, from the page's query, or null without a usable project. */
export function picturePinsBackendQuery(params: URLSearchParams): string | null {
  const project = params.get('projectId');
  if (!project) return null;
  return new URLSearchParams({ project_id: project }).toString();
}

/**
 * The backend body of a pin, from the page's body (only these keys), or null when one is missing or malformed. The
 * picture and the version are what the owner saw: the server refuses when either changed, and pins its own read.
 */
export function picturePinBackendBody(body: unknown): Record<string, string | number> | null {
  const b = (body ?? {}) as Record<string, unknown>;
  const { projectId, recordKey, stateKey, imageRef, version } = b;
  if (typeof projectId !== 'string' || !projectId) return null;
  if (typeof recordKey !== 'string' || !KEY.test(recordKey) || typeof stateKey !== 'string' || !KEY.test(stateKey)) return null;
  if (typeof imageRef !== 'string' || !imageRef || imageRef.length > 2048) return null;
  if (typeof version !== 'number' || !Number.isInteger(version) || version < 1) return null;
  return { project_id: projectId, record_key: recordKey, state_key: stateKey, image_ref: imageRef, version };
}

/**
 * A pin's standing for one state: pinned under the record's current approved version for the picture the sheet shows
 * now (`currentImage`), pinned but the sheet now shows another picture (`changed`), pinned under an older approval, or
 * none. Review M-4: the page never says "approved" while the sheet shows another picture than the pinned one.
 */
export function pinStatus(
  pins: PicturePin[], recordKey: string, stateKey: string, approvedVersion: number | null, currentImage: string | null = null
): PinStatus {
  const pin = pins.find((p) => p.recordKey === recordKey && p.stateKey === stateKey);
  if (!pin) return 'none';
  if (approvedVersion === null || pin.version !== approvedVersion) return 'old';
  return pin.imageRef === currentImage ? 'pinned' : 'changed';
}

export class PicturePinError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | undefined
  ) {
    super(code || `status ${status}`);
    this.name = 'PicturePinError';
  }
}

async function call<T>(input: string, init?: RequestInit): Promise<T> {
  const response = await fetch(input, init);
  const data = (await response.json().catch(() => ({}))) as T & { code?: string };
  if (!response.ok) throw new PicturePinError(response.status, (data as { code?: string })?.code);
  return data;
}

export function listPicturePins(projectId: string): Promise<{ pins: PicturePin[] }> {
  return call<{ pins: PicturePin[] }>(`/api/rc4-picture-pins?projectId=${encodeURIComponent(projectId)}`);
}

export function pinStatePicture(
  projectId: string, recordKey: string, stateKey: string, imageRef: string, version: number
): Promise<{ pin: PicturePin }> {
  return call<{ pin: PicturePin }>('/api/rc4-picture-pins', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ projectId, recordKey, stateKey, imageRef, version }),
  });
}
