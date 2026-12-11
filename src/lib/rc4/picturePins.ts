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
  /** CC-2: the crops of the pinned picture (only with the approved crops switch). */
  crops?: PinCrops | null;
}

export type CropKind = 'face' | 'body' | 'torso';

/** CC-2: the pin's latest cut and the owner's decision on a cut. */
export interface PinCrops {
  cut: { cutId: string; imageRef: string; refs: Partial<Record<CropKind, string>>; errors?: string[]; at?: string } | null;
  decision: {
    status: 'approved' | 'rejected' | 'whole';
    cutId: string | null;
    imageRef: string;
    refs: Partial<Record<CropKind, string>>;
    at?: string;
  } | null;
  /** Whether a draw may use the approved crops (the server's own check). */
  usable: boolean;
}

/** CC-2: what the page says of a pin's crops. */
export type CropStatus = 'none' | 'waiting' | 'approved' | 'approvedNewCut' | 'whole' | 'rejected';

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

/**
 * CC-2: a pin's crops for the page: approved (a draw uses them), approved with a newer cut waiting (review L-1: a draw
 * still uses the approved ones until the new cut is approved; rejecting it keeps them), the latest cut rejected, a cut
 * waiting for the owner, or none. The page never shows "approved" for crops a draw would not use.
 */
export function cropStatus(pin: PicturePin | undefined): CropStatus {
  const crops = pin?.crops;
  if (!crops) return 'none';
  const latest = crops.cut?.cutId;
  // Phase review M-2: the owner chose to send the whole picture (a newer cut may wait beside it).
  if (crops.decision?.status === 'whole') return crops.usable ? 'whole' : crops.cut ? 'waiting' : 'none';
  if (crops.usable && crops.decision?.status === 'approved' && latest && crops.decision.cutId !== latest) return 'approvedNewCut';
  if (crops.decision && (!latest || crops.decision.cutId === latest)) {
    if (crops.decision.status === 'approved') return crops.usable ? 'approved' : 'waiting';
    return 'rejected';
  }
  return crops.cut ? 'waiting' : 'none';
}

const CUT_ID = /^[A-Za-z0-9_-]{1,64}$/;

/**
 * CC-2: the backend path and body of a crops action, from the page's body (only these keys), or null when one is missing
 * or malformed. `cut` cuts the pinned picture's crops (the picture the owner saw is a precondition); `decide` approves
 * or rejects exactly the cut the owner saw.
 */
export function cropActionBackend(
  body: unknown
): { path: 'crops' | 'crops/decision'; body: Record<string, string | boolean> } | null {
  const b = (body ?? {}) as Record<string, unknown>;
  const { action, projectId, recordKey, stateKey } = b;
  if (typeof projectId !== 'string' || !projectId) return null;
  if (typeof recordKey !== 'string' || !KEY.test(recordKey) || typeof stateKey !== 'string' || !KEY.test(stateKey)) return null;
  const base = { project_id: projectId, record_key: recordKey, state_key: stateKey };
  if (action === 'cut') {
    const { imageRef, force } = b;
    if (typeof imageRef !== 'string' || !imageRef || imageRef.length > 2048) return null;
    return { path: 'crops', body: { ...base, image_ref: imageRef, force: force === true } };
  }
  if (action === 'whole') {
    // Phase review M-2: send the pinned picture whole (the picture the owner saw is a precondition).
    const { imageRef } = b;
    if (typeof imageRef !== 'string' || !imageRef || imageRef.length > 2048) return null;
    return { path: 'crops/decision', body: { ...base, decision: 'whole', image_ref: imageRef } };
  }
  if (action === 'decide') {
    const { cutId, decision } = b;
    if (typeof cutId !== 'string' || !CUT_ID.test(cutId)) return null;
    if (decision !== 'approved' && decision !== 'rejected') return null;
    return { path: 'crops/decision', body: { ...base, cut_id: cutId, decision } };
  }
  return null;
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

export function cutPinCrops(
  projectId: string, recordKey: string, stateKey: string, imageRef: string, force: boolean
): Promise<{ crops: PinCrops | null }> {
  return call<{ crops: PinCrops | null }>('/api/rc4-picture-pins/crops', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action: 'cut', projectId, recordKey, stateKey, imageRef, force }),
  });
}

export function decidePinCrops(
  projectId: string, recordKey: string, stateKey: string, cutId: string, decision: 'approved' | 'rejected'
): Promise<{ crops: PinCrops | null }> {
  return call<{ crops: PinCrops | null }>('/api/rc4-picture-pins/crops', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action: 'decide', projectId, recordKey, stateKey, cutId, decision }),
  });
}

export function sendWholePicture(
  projectId: string, recordKey: string, stateKey: string, imageRef: string
): Promise<{ crops: PinCrops | null }> {
  return call<{ crops: PinCrops | null }>('/api/rc4-picture-pins/crops', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action: 'whole', projectId, recordKey, stateKey, imageRef }),
  });
}
