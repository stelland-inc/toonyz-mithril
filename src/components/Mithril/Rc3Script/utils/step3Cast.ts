/**
 * S3-207 (G-03): the cast side by side, and the look-alike rule. Pure: no I/O, no model, no clock, no randomness.
 *
 * The Step 3 proposal (revision 3), section 11.4 ("The cast side by side") and section 12.4 (Q2): the recorded runs show
 * attributes passing between two characters in one frame (C-08, C-14), so the page says when two characters who share a
 * scene look too much alike, and names the scenes and the facts, so the PD can make them distinct. It is an aid: it
 * writes nothing, approves nothing and changes no request for a picture.
 *
 * **The rule.** Two versions of two different people look alike when they share at least one scene and
 * - their hair colour, hairstyle and build are each known on both and the same, and so is their age group (the life
 *   stage when both versions have one, else the stated age), and
 * - no outfit tells them apart (the same outfit, or one not decided on either side), and
 * - no lasting mark tells them apart (neither has one, or they have the same ones), and every mark on both is known (a
 *   mark the story states two ways, or one not stated, is not known, so no note follows: S207-R-M1).
 *
 * A key fact counts when the character page counts or proposes it: a story fact, a design, a design that differs from
 * the story, a shared trait, or a suggestion. A fact not stated, or one the story states two ways, is not known, and an
 * unknown fact never makes a likeness (the card marks it "not decided yet" instead). Values are compared word for word
 * after `plain` (case, spaces, punctuation and width ignored), in a language both values are written in; nothing is
 * translated or guessed, so values with no language in common are not compared. The eyes, face, skin and accessories do
 * not tell people apart here: in one frame, hair, build, age and outfit are what separates two people.
 *
 * **Which versions.** The scene's IDs name the versions (states) in it; a person the scene names with no version is
 * compared by the version their card shows first (`referenceVersion`).
 */

import type { FactRow, PersonView, VersionView } from './step3Records';
import type { Step3CastScene, Step3Text } from './step3RecordsApi';

/** One scene of the script, with the records in it and the versions its IDs stand for (`GET /rc3-step3-records/cast`). */
export type CastScene = Step3CastScene;

/** The facts that must all be the same, in the order a note names them. */
export const ALIKE_FACTS = ['hairColour', 'hairStyle', 'build', 'ageGroup'] as const;
export type AlikeFact = (typeof ALIKE_FACTS)[number];

/** One version of one person. */
export interface CastSide {
  recordKey: string;
  stateKey: string;
}

export interface LookAlike {
  /** The person whose card comes first, and the other one. */
  a: CastSide;
  b: CastSide;
  /** The scenes both are in, in the script's order. */
  scenes: Array<{ sceneId: string; number: number }>;
  same: AlikeFact[];
  /** Why the outfit does not tell them apart. */
  outfit: 'same' | 'notDecided';
  /** Why no mark tells them apart. */
  marks: 'none' | 'same';
}

export type Compared = 'same' | 'different' | 'unknown';

const LANGUAGES = ['ko', 'en'] as const;
const COUNTED: ReadonlySet<FactRow['kind']> = new Set(['stated', 'design', 'differs', 'shared', 'suggestion']);

/** A value as it is compared: width folded, lower case, with no spaces, punctuation or symbols. */
export function plain(text: string): string {
  return text.normalize('NFKC').toLowerCase().replace(/[\s\p{P}\p{S}]+/gu, '');
}

/**
 * Two values compared in every language both are written in: `unknown` when there is none (or a value is missing),
 * `same` when they agree in each, else `different`.
 */
export function comparePlain(a: Step3Text | null | undefined, b: Step3Text | null | undefined): Compared {
  let compared = 0;
  for (const language of LANGUAGES) {
    const left = plain(a?.[language] ?? '');
    const right = plain(b?.[language] ?? '');
    if (!left || !right) continue;
    if (left !== right) return 'different';
    compared += 1;
  }
  return compared > 0 ? 'same' : 'unknown';
}

/** The value a row holds as a key fact (approved or proposed), or null when it is not known. */
export function valueOf(row: FactRow | undefined): Step3Text | null {
  return row && COUNTED.has(row.kind) ? row.value : null;
}

/** The version a person's card shows first: the visual reference when it names a version, else the first one. */
export function referenceVersion(person: PersonView): VersionView | null {
  const chosen = person.record.content?.visualReference;
  return person.versions.find((v) => v.state.stateKey === chosen) ?? person.versions[0] ?? null;
}

/**
 * The person's versions a scene names (in the card's order). Only a scene that names no version at all compares the
 * version the card shows; one that names versions the person does not have (a link to a removed state) compares none
 * (S207-R-L4).
 */
export function castSides(person: PersonView, stateKeys: string[]): VersionView[] {
  if (stateKeys.length > 0) return person.versions.filter((v) => stateKeys.includes(v.state.stateKey));
  const shown = referenceVersion(person);
  return shown ? [shown] : [];
}

/** Every lasting-mark row of a version, known or not: the person's shared ones, then the version's own. */
export function markRows(person: PersonView, view: VersionView): FactRow[] {
  return [...person.shared, ...view.lists].filter((row) => row.field === 'marks');
}

/** The lasting marks of a version that are known (approved or proposed). */
export function marksOf(person: PersonView, view: VersionView): Step3Text[] {
  return markRows(person, view)
    .map(valueOf)
    .filter((value): value is Step3Text => value !== null);
}

const rowOf = (view: VersionView, field: FactRow['field']) => view.rows.find((row) => row.field === field);

function ageGroups(x: VersionView, y: VersionView): Compared {
  const [left, right] = [x.state.ageCategory, y.state.ageCategory];
  if (left && right) return left === right ? 'same' : 'different';
  return comparePlain(valueOf(rowOf(x, 'apparentAge')), valueOf(rowOf(y, 'apparentAge')));
}

function sameMarks(left: Step3Text[], right: Step3Text[]): boolean {
  const covered = (from: Step3Text[], to: Step3Text[]) => from.every((m) => to.some((n) => comparePlain(m, n) === 'same'));
  return covered(left, right) && covered(right, left);
}

/** Whether two versions look alike by the rule (the module's docstring), and why nothing tells them apart. */
function compare(
  p: PersonView,
  x: VersionView,
  q: PersonView,
  y: VersionView
): Pick<LookAlike, 'same' | 'outfit' | 'marks'> | null {
  for (const field of ['hairColour', 'hairStyle', 'build'] as const) {
    if (comparePlain(valueOf(rowOf(x, field)), valueOf(rowOf(y, field))) !== 'same') return null;
  }
  if (ageGroups(x, y) !== 'same') return null;
  const [ownOutfit, otherOutfit] = [valueOf(rowOf(x, 'outfit')), valueOf(rowOf(y, 'outfit'))];
  const outfit = comparePlain(ownOutfit, otherOutfit);
  // Two outfits that cannot be compared (no language in common) may well differ: only a missing one is "not decided".
  if (outfit === 'different' || (outfit === 'unknown' && ownOutfit && otherOutfit)) return null;
  // A mark that is not known may tell them apart: unknown never makes a likeness (D-9, S207-R-M1).
  if ([...markRows(p, x), ...markRows(q, y)].some((row) => valueOf(row) === null)) return null;
  const [ownMarks, otherMarks] = [marksOf(p, x), marksOf(q, y)];
  if (!sameMarks(ownMarks, otherMarks)) return null;
  return {
    same: [...ALIKE_FACTS],
    outfit: outfit === 'same' ? 'same' : 'notDecided',
    marks: ownMarks.length === 0 && otherMarks.length === 0 ? 'none' : 'same',
  };
}

/**
 * Every pair of versions of two different people who share a scene and look alike. One entry per pair, ordered by the
 * cards (the first person, the second, then their versions' order), each with the scenes they share in script order.
 * Records with no card (not a person, unreadable) and people with no version are left out.
 */
export function lookAlikes(people: PersonView[], scenes: CastScene[]): LookAlike[] {
  const place = new Map(people.map((person, index) => [person.record.recordKey, index]));
  const seen = new Set<string>();
  const ordered = [...scenes]
    .sort((s, t) => s.number - t.number || (s.sceneId < t.sceneId ? -1 : s.sceneId > t.sceneId ? 1 : 0))
    .filter((scene) => !seen.has(scene.sceneId) && Boolean(seen.add(scene.sceneId)));

  type Side = { index: number; order: number; view: VersionView };
  const pairs = new Map<string, { a: Side; b: Side; scenes: LookAlike['scenes'] }>();
  for (const scene of ordered) {
    const present: Side[] = [];
    for (const member of scene.cast) {
      const index = place.get(member.recordKey);
      if (index === undefined) continue;
      const person = people[index];
      for (const view of castSides(person, member.stateKeys)) {
        if (!present.some((side) => side.index === index && side.view === view)) {
          present.push({ index, order: person.versions.indexOf(view), view });
        }
      }
    }
    for (const first of present) {
      for (const second of present) {
        if (first.index >= second.index) continue; // one pair once, and never a person with themself
        const key = `${first.index}:${first.order}|${second.index}:${second.order}`;
        const pair = pairs.get(key) ?? { a: first, b: second, scenes: [] };
        pair.scenes.push({ sceneId: scene.sceneId, number: scene.number });
        pairs.set(key, pair);
      }
    }
  }

  const found: Array<{ rank: number[]; alike: LookAlike }> = [];
  for (const { a, b, scenes: shared } of pairs.values()) {
    const [p, q] = [people[a.index], people[b.index]];
    const why = compare(p, a.view, q, b.view);
    if (!why) continue;
    found.push({
      rank: [a.index, b.index, a.order, b.order],
      alike: {
        a: { recordKey: p.record.recordKey, stateKey: a.view.state.stateKey },
        b: { recordKey: q.record.recordKey, stateKey: b.view.state.stateKey },
        scenes: shared,
        ...why,
      },
    });
  }
  const byRank = (x: number[], y: number[]) => x.reduce((d, v, i) => d || v - y[i], 0);
  return found.sort((x, y) => byRank(x.rank, y.rank)).map((f) => f.alike);
}

/** The notes one card shows: each look-alike pair it is in, read from its side. */
export function notesFor(
  recordKey: string,
  alikes: LookAlike[]
): Array<{ own: CastSide; other: CastSide; alike: LookAlike }> {
  return alikes.flatMap((alike) =>
    alike.a.recordKey === recordKey
      ? [{ own: alike.a, other: alike.b, alike }]
      : alike.b.recordKey === recordKey
        ? [{ own: alike.b, other: alike.a, alike }]
        : []
  );
}
