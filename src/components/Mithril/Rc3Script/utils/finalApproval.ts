/**
 * The "out of date" rule for an RC3 final approval (#1105 R9).
 *
 * Mirror of `final_approval_changes` in `mithril-backend/app/core/rc3_final_approval.py`; both read
 * `mithril-backend/tests/fixtures/rc3_final_approval_cases.json`. Pure: the page builds `now` with its own readers.
 * Change one side, change the other.
 */

export type FinalApprovalPinKind = 'script' | 'direction' | 'storyboard' | 'frame' | 'draw';

export interface FinalApprovalPin {
  kind: FinalApprovalPinKind;
  id: string;
  pin: string;
}

export interface FinalApprovalRuleRecord {
  cut?: { videoKey?: string | null } | null;
  /** ISO string, `Date`, Firestore-like `{ toMillis() }` / `{ seconds }`, or epoch milliseconds. */
  cutMadeAt?: unknown;
  pins?: FinalApprovalPin[] | null;
}

export interface FinalApprovalNow {
  cut?: { exists?: boolean; status?: string | null; videoKey?: string | null } | null;
  sourceCurrent?: boolean;
  script?: { digest?: string | null; approved?: boolean } | null;
  direction?: { digest?: string | null; approved?: boolean; current?: boolean } | null;
  storyboard?: { digest?: string | null; current?: boolean } | null;
  frames?: Record<string, { imageKey?: string | null; approved?: boolean } | undefined> | null;
  clips?: Record<string, { drawKeys?: string[] | null; drawnAt?: unknown } | undefined> | null;
}

export type FinalApprovalChangeKind = 'cut' | 'source' | 'script' | 'direction' | 'storyboard' | 'frame' | 'shot';

export interface FinalApprovalChange {
  kind: FinalApprovalChangeKind;
  id?: string;
}

/** A time as UTC milliseconds; `null` when missing or unreadable. Same reading as `to_ms` in the backend. */
export function toMs(value: unknown): number | null {
  if (value === null || value === undefined || typeof value === 'boolean') return null;
  if (typeof value === 'number') return Number.isFinite(value) ? Math.trunc(value) : null;
  if (typeof value === 'string') {
    const text = value.trim();
    if (!text) return null;
    // A bare date-time without an offset is UTC (the backend treats a naive datetime as UTC).
    const hasZone = /(?:[zZ]|[+-]\d{2}(?::?\d{2})?)$/.test(text);
    const ms = Date.parse(hasZone || !/T/.test(text) ? text : `${text}Z`);
    return Number.isNaN(ms) ? null : ms;
  }
  if (value instanceof Date) {
    const ms = value.getTime();
    return Number.isNaN(ms) ? null : ms;
  }
  if (typeof value === 'object') {
    const v = value as { toMillis?: () => number; seconds?: number; nanoseconds?: number };
    if (typeof v.toMillis === 'function') return v.toMillis();
    if (typeof v.seconds === 'number') return v.seconds * 1000 + Math.floor((v.nanoseconds ?? 0) / 1e6);
  }
  return null;
}

/** What no longer matches the approval, in spec §5 order. Empty = the approval is final. A missing entry counts as changed. */
export function finalApprovalChanges(record: FinalApprovalRuleRecord, now: FinalApprovalNow): FinalApprovalChange[] {
  const changes: FinalApprovalChange[] = [];
  const pins = record.pins ?? [];
  const pinOf = (kind: FinalApprovalPinKind) => pins.find((p) => p.kind === kind)?.pin;
  const pinsOf = (kind: FinalApprovalPinKind) => pins.filter((p) => p.kind === kind);

  const cut = now.cut ?? {};
  if (!cut.exists || cut.status !== 'completed' || cut.videoKey !== record.cut?.videoKey) {
    changes.push({ kind: 'cut' });
  }

  if (!now.sourceCurrent) changes.push({ kind: 'source' });

  const script = now.script ?? {};
  if (pinOf('script') !== script.digest || !script.approved) changes.push({ kind: 'script' });

  const direction = now.direction ?? {};
  if (pinOf('direction') !== direction.digest || !direction.approved || !direction.current) {
    changes.push({ kind: 'direction' });
  }

  const storyboard = now.storyboard ?? {};
  if (pinOf('storyboard') !== storyboard.digest || !storyboard.current) changes.push({ kind: 'storyboard' });

  const frames = now.frames ?? {};
  for (const pin of pinsOf('frame')) {
    const frame = frames[pin.id];
    if (!frame || frame.imageKey !== pin.pin || !frame.approved) changes.push({ kind: 'frame', id: pin.id });
  }

  const clips = now.clips ?? {};
  const cutMadeMs = toMs(record.cutMadeAt);
  for (const pin of pinsOf('draw')) {
    const clip = clips[pin.id];
    if (!clip || !(clip.drawKeys ?? []).includes(pin.pin)) {
      changes.push({ kind: 'shot', id: pin.id });
      continue;
    }
    const drawnMs = toMs(clip.drawnAt);
    if (drawnMs !== null && cutMadeMs !== null && drawnMs > cutMadeMs) changes.push({ kind: 'shot', id: pin.id });
  }
  return changes;
}
