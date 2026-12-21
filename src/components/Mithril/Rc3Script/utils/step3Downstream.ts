import { cropStatus, pinStatus, type PicturePin } from '@/lib/rc4/picturePins';
import type { PersonView, VersionView } from './step3Records';
import type { Step3Cast, Step3PageRecord, Step3State } from './step3RecordsApi';

/**
 * G2 (audit 2026-12-19): the sheet card a version is drawn on: its own, else the card of the age it changes (cut hair and
 * a bandage are drawn on the person's own sheet). The server's rule is `rc4_picture_pins.sheet_of`.
 */
export function sheetCardOf(states: readonly Step3State[], state: Step3State | undefined): string | null {
  return state?.sheet?.cardId ?? states.find((s) => s.stateKey === state?.modifies)?.sheet?.cardId ?? null;
}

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
      const cardId = sheetCardOf(record.content?.states ?? [view.state], view.state);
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

/**
 * G2 (audit 2026-12-19): the picture on a person's sheet shows another version of them than this episode uses (long hair
 * on the card, cut hair in the story): `used` is the version the episode uses, `drawn` the one on the picture (null when
 * it is not known). Null when the picture shows a version the episode uses, when the episode uses none of this record, or
 * when the picture was drawn before the cards and the episode uses the age itself. The words of the two may still agree;
 * the server compares them before it holds a shot (`rc4_sheet_version`), so this is the page's reminder, not a hold.
 */
export function sheetOfOtherVersion(
  records: readonly Step3PageRecord[],
  cast: { scenes: Step3Cast['scenes'] | null } | null,
  cardId: string,
  source: { recordKey: string; stateKey: string | null } | null | undefined
): { used: Step3State; drawn: Step3State | null } | null {
  for (const record of records) {
    const states = record.content?.states ?? [];
    const here = new Set((cast?.scenes ?? []).flatMap((s) => s.cast).filter((c) => c.recordKey === record.recordKey).flatMap((c) => c.stateKeys));
    const used = states.filter((s) => here.has(s.stateKey) && sheetCardOf(states, s) === cardId);
    if (used.length === 0) continue;
    const drawn = source?.recordKey === record.recordKey ? states.find((s) => s.stateKey === source.stateKey) ?? null : null;
    if (drawn && used.includes(drawn)) return null;
    if (!source && used.some((s) => s.sheet?.cardId === cardId && !s.modifies)) return null;
    return { used: used[0], drawn };
  }
  return null;
}
