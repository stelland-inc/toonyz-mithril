import { cropStatus, pinStatus, type PicturePin } from '@/lib/rc4/picturePins';
import type { PersonView, VersionView } from './step3Records';

/**
 * CC-14: the approved looks that still need the writer before later steps can draw them, in the page's order:
 * - `picture`: the look has no approved picture for its approved version, or the sheet now shows another one (CC-1:
 *   shots with it wait);
 * - `crops`: the picture is approved, but neither its crops nor the whole picture are (CC-2: shots with it wait).
 * Only looks the page offers a picture for count: approved, or changed since approval. With pins off, nothing is listed.
 */
export interface LookTodo {
  person: PersonView;
  view: VersionView;
  need: 'picture' | 'crops';
}

export function lookTodos(
  people: PersonView[],
  pins: PicturePin[] | null,
  pictureOf: ((cardId: string) => string | null) | undefined,
  cropsOn: boolean
): LookTodo[] {
  if (!pins) return [];
  const todos: LookTodo[] = [];
  for (const person of people) {
    const { record } = person;
    for (const view of person.versions) {
      if (view.approval === 'notApproved') continue;
      const cardId = view.state.sheet?.cardId ?? null;
      const current = cardId && pictureOf ? pictureOf(cardId) : null;
      const status = pinStatus(pins, record.recordKey, view.state.stateKey, record.approvedVersion, current);
      if (status !== 'pinned') {
        todos.push({ person, view, need: 'picture' });
        continue;
      }
      if (!cropsOn) continue;
      const pin = pins.find((p) => p.recordKey === record.recordKey && p.stateKey === view.state.stateKey);
      const crops = cropStatus(pin);
      // `approvedNewCut`: a draw still uses the approved crops; a newer cut waits but holds nothing.
      if (crops !== 'approved' && crops !== 'approvedNewCut' && crops !== 'whole') todos.push({ person, view, need: 'crops' });
    }
  }
  return todos;
}

/** How many looks the page offers a picture for (approved, or changed since approval). */
export function approvedLookCount(people: PersonView[]): number {
  return people.reduce((n, person) => n + person.versions.filter((v) => v.approval !== 'notApproved').length, 0);
}

/** Whether an approval waits for this person now (one of their looks, or their own part): approving it makes a version. */
export function approvalWaits(person: PersonView): boolean {
  return person.versions.some((v) => v.canApprove) || (person.recordWaits && person.record.pendingVersion !== null);
}

/**
 * CC-14 (audit: the older-text warning is not shown for a sheet drawn from a record): the version of the record a picture
 * was drawn from (`source`, the draw's `fromRecord.source`) approved now, when it is newer than the one it was drawn from;
 * else null (the same version, no source, a record not approved, or one the page cannot read).
 */
export function newerApprovedVersion(
  records: Array<{ recordKey: string; readable: boolean; approvedVersion: number | null }>,
  source: { recordKey: string; version: number | null } | null | undefined
): number | null {
  // Review L-5: only a whole version number is compared.
  if (!source || !Number.isInteger(source.version)) return null;
  const now = records.find((r) => r.readable && r.recordKey === source.recordKey)?.approvedVersion ?? null;
  return now !== null && Number.isInteger(now) && now > (source.version as number) ? now : null;
}
