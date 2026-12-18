import { interpolate, type TranslationKey } from '@/lib/i18n';
import { lookAlikes, notesFor, type AlikeFact, type LookAlike } from './step3Cast';
import { personName, type PersonView } from './step3Records';
import type { Step3CastScene } from './step3RecordsApi';
import { FIELD_KEYS, versionName } from '../components/Step3CharacterRecords';

/**
 * S3-207 (G-03): two people who share a scene and look alike, said on both of their cards. Owner decision 2026-12-19: the
 * cast is no longer drawn a second time above the cards; only these notes are left of it. They save and approve nothing.
 */

type Translate = (key: TranslationKey) => string;

const MOST_SCENES = 3; // a note names this many scenes, then says how many more

function factWord(fact: AlikeFact, t: Translate): string {
  return fact === 'ageGroup' ? t('rc3_s3cast_age_group') : t(FIELD_KEYS[fact]);
}

/** The scenes of a note, in plain words: "Scene 2 (School — day), Scene 5 and 2 more scenes". Never a scene ID. */
export function sceneWords(scenes: LookAlike['scenes'], labels: Record<string, string>, t: Translate): string {
  const named = scenes.slice(0, MOST_SCENES).map(({ sceneId, number }) =>
    labels[sceneId]
      ? interpolate(t('rc3_s3cast_scene_named'), { number, place: labels[sceneId] })
      : interpolate(t('rc3_s3cast_scene'), { number })
  );
  const more = scenes.length - named.length;
  return more > 0 ? `${named.join(', ')} ${interpolate(t('rc3_s3cast_more_scenes'), { count: more })}` : named.join(', ');
}

function sideName(people: PersonView[], side: LookAlike['a'], language: string, t: Translate): string {
  const person = people.find((p) => p.record.recordKey === side.recordKey);
  if (!person) return t('rc3_s3rec_unnamed');
  const name = personName(person.record, language) || t('rc3_s3rec_unnamed');
  const view = person.versions.find((v) => v.state.stateKey === side.stateKey);
  // A version is named only where the person has more than one.
  return person.versions.length > 1 && view
    ? interpolate(t('rc3_s3rec_candidate'), { name, version: versionName(view, language, t) })
    : name;
}

/** What each person's card says, by record: who they look like, in which scenes, in what, and what would tell them apart. */
export function alikeNotes(
  people: PersonView[],
  scenes: Step3CastScene[] | null,
  sceneLabels: Record<string, string>,
  language: string,
  t: Translate
): Map<string, string[]> {
  const notes = new Map<string, string[]>();
  const alikes = scenes ? lookAlikes(people, scenes) : [];
  if (alikes.length === 0) return notes;
  for (const person of people) {
    const said = notesFor(person.record.recordKey, alikes).map(({ other, alike }) =>
      [
        interpolate(t('rc3_s3cast_alike'), {
          name: sideName(people, other, language, t),
          scenes: sceneWords(alike.scenes, sceneLabels, t),
          facts: alike.same.map((fact) => factWord(fact, t)).join(', '),
        }),
        t(alike.outfit === 'same' ? 'rc3_s3cast_alike_outfit_same' : 'rc3_s3cast_alike_outfit_open'),
        t(alike.marks === 'same' ? 'rc3_s3cast_alike_marks_same' : 'rc3_s3cast_alike_marks_none'),
        t('rc3_s3cast_alike_fix'),
      ].join(' ')
    );
    if (said.length > 0) notes.set(person.record.recordKey, [...new Set(said)]);
  }
  return notes;
}
