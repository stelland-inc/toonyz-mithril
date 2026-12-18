/* eslint-disable mithril/no-raw-hangul -- Korean values stand in for record data (QA-S1 synthetic cast), not UI copy */
import { describe, expect, it } from 'vitest';

import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import { stageKey } from '@/lib/rc3/voiceStages';
import { alikeNotes, sceneWords } from './step3AlikeNotes';
import { personViews } from './step3Records';
import type { Step3CastScene } from './step3RecordsApi';
import { FakeStep3Store, ageState, fact, person, storyFact } from './step3RecordsFake.testkit';

/** S3-207 (G-03): two people who share a scene and look alike, said on both of their cards, in plain words. */

type Lang = 'ko' | 'en';
const t = (key: TranslationKey, lang: Lang = 'en') => translate(key, lang);
const design = (ko: string) => fact('design', { ko }, { by: 'owner:u1' });
const ALIKE = {
  hairColour: storyFact({ ko: '검은 머리' }, '검은 머리'),
  hairStyle: design('긴 생머리'),
  build: fact('suggested', { ko: '마른 체형' }),
  eyes: design('갈색 눈'),
};
const SCENES: Step3CastScene[] = [
  { sceneId: 'S01_SCHOOL', number: 1, cast: ['chr_hayun', 'chr_mira', 'chr_dogyeom'].map((recordKey) => ({ recordKey, stateKeys: ['st_now'] })) },
  { sceneId: 'S03_STATION', number: 3, cast: [{ recordKey: 'chr_mira', stateKeys: ['st_now'] }, { recordKey: 'chr_hayun', stateKeys: [] }] },
];

function notes(dogyeom = { ...ALIKE, build: design('큰 키'), outfit: design('교복') }, scenes: Step3CastScene[] | null = SCENES, lang: Lang = 'en') {
  const store = new FakeStep3Store();
  store.add(person('chr_hayun', { ko: '하윤', en: 'Hayun' }, [ageState('st_now', 'teenager', ALIKE)]));
  store.add(person('chr_mira', { ko: '미라', en: 'Mira' }, [ageState('st_now', 'teenager', { ...ALIKE, eyes: design('파란 눈') })]));
  store.add(person('chr_dogyeom', { ko: '도겸', en: 'Dogyeom' }, [ageState('st_now', 'teenager', dogyeom), ageState('st_child', 'young_child')]));
  return alikeNotes(personViews(store.list().records), scenes, { S01_SCHOOL: 'School — day' }, lang, (key) => t(key, lang));
}

describe('alikeNotes', () => {
  it.each(['en', 'ko'] as Lang[])('both cards say who, in which scenes, in what, and what would help (%s)', (lang) => {
    const said = notes(undefined, SCENES, lang);
    const facts = ['rc3_s3rec_field_hairColour', 'rc3_s3rec_field_hairStyle', 'rc3_s3rec_field_build', 'rc3_s3cast_age_group']
      .map((key) => t(key as TranslationKey, lang))
      .join(', ');
    const scenes = `${interpolate(t('rc3_s3cast_scene_named', lang), { number: 1, place: 'School — day' })}, ${interpolate(t('rc3_s3cast_scene', lang), { number: 3 })}`;
    const tail = [t('rc3_s3cast_alike_outfit_open', lang), t('rc3_s3cast_alike_marks_none', lang), t('rc3_s3cast_alike_fix', lang)].join(' ');
    const line = (name: string) => `${interpolate(t('rc3_s3cast_alike', lang), { name, scenes, facts })} ${tail}`;
    expect(said.get('chr_hayun')).toEqual([line(lang === 'ko' ? '미라' : 'Mira')]);
    expect(said.get('chr_mira')).toEqual([line(lang === 'ko' ? '하윤' : 'Hayun')]);
    expect(said.has('chr_dogyeom')).toBe(false); // tall, in a uniform
  });

  it('three alike: each card names the other two, and a person with several versions is named with theirs', () => {
    const said = notes(ALIKE as never);
    expect([...said.values()].map((n) => n.length)).toEqual([2, 2, 2]);
    const named = interpolate(t('rc3_s3rec_candidate'), { name: 'Dogyeom', version: t(stageKey('teenager')) });
    expect(said.get('chr_hayun')!.some((n) => n.includes(named))).toBe(true);
  });

  it('people who never share a scene, or scenes that could not be read: no note', () => {
    expect(notes(undefined, [{ sceneId: 'S2', number: 2, cast: [{ recordKey: 'chr_mira', stateKeys: [] }] }]).size).toBe(0);
    expect(notes(undefined, null).size).toBe(0);
  });

  it('names at most three scenes, then how many more', () => {
    const scenes = [1, 2, 3, 4, 5].map((number) => ({ sceneId: `S${number}`, number }));
    expect(sceneWords(scenes, {}, (key) => t(key))).toBe('Scene 1, Scene 2, Scene 3 and 2 more scenes');
  });
});
