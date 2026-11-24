/* eslint-disable mithril/no-raw-hangul -- Korean particles and story names under test, not UI copy */
import { describe, expect, it } from 'vitest';
import { translate, type TranslationKey } from '@/lib/i18n';
import { changeText, nuanceWord, objectWord, particles, sizeWord, stanceWords, transitionWord } from './stageWords';
import { sceneNames } from './stageNames';
import { stageScene, type StageChange } from './stagePlan';
import { LAYOUT, ROOM_ENTRY, sceneEntry } from './stageFixture';

const ko = (key: TranslationKey) => translate(key, 'ko');
const en = (key: TranslationKey) => translate(key, 'en');

describe('stageWords', () => {
  it('picks the particle a Korean name needs, and leaves other names alone', () => {
    expect(particles('문을(를) 엶')).toBe('문을 엶');
    expect(particles('가방을(를) 집음, 전화기을(를) 놓음')).toBe('가방을 집음, 전화기를 놓음');
    expect(particles('나린이(가) 백은호와(과)')).toBe('나린이 백은호와');
    expect(particles('나린와(과)')).toBe('나린과');
    expect(particles('small bag을(를)')).toBe('small bag을(를)');
  });

  it('never shows a code: known values in words, unknown ones spelled out, missing ones as unspecified', () => {
    expect(sizeWord(ko, 'MCU')).not.toContain('MCU');
    expect(transitionWord(en, 'shot_reverse_shot')).toBe('Shot / reverse shot');
    expect(nuanceWord(en, 'fear.panic', 'anger.open')).toBe('Panic → Open anger');
    expect(nuanceWord(en, 'fear.panic', 'fear.panic')).toBe('Panic');
    expect(nuanceWord(en, 'new.kind', 'new.kind')).toBe('new kind');
    expect(sizeWord(en, null)).toBe(en('rc3_stage_unspecified'));
    expect(objectWord(en, 'Bed')).toBe('Bed');
    expect(objectWord(en, 'harp')).toBe('harp');
  });

  it('says a change as a sentence with readable names', () => {
    const scene = stageScene('S', ROOM_ENTRY())!;
    const { name, zone } = sceneNames(en, scene, LAYOUT, { C_ANA: 'Ana' });
    const word = (id: string | null | undefined) => (id && LAYOUT.zones.some((z) => z.id === id) ? zone(id) : name(id));
    expect(changeText(en, scene.shots[0].changes[0], word)).toBe('Ana moves: Bed → Door area');
    expect(changeText(en, scene.shots[1].changes[0], word)).toBe('C_BO comes in: Beyond the door'); // staging's own name when the story has none
    const change = (extra: Partial<StageChange>): StageChange => ({ kind: 'item', verb: 'put_down', actor: 'C_ANA', target: 'p_bag', from: null, to: 'p_bag', applied: true, atCut: false, ...extra });
    expect(changeText(en, change({}), word, () => true)).toContain('into');
    expect(changeText(en, change({ kind: 'move', verb: 'move', from: 'z_bed', to: 'z_bed' }), word)).toContain('within');
    expect(changeText(en, change({ kind: 'other', verb: 'do_magic', target: null, to: null }), word)).toContain('do magic');
  });

  it('says what someone is doing before how they stand', () => {
    const scene = stageScene('S', sceneEntry())!;
    const actor = { ...scene.entry.actors.C_ANA, doing: { kind: 'lying_on', with: 'obj_bed' } };
    expect(stanceWords(en, actor, () => 'the bed')).toBe('Lying on the bed');
    expect(stanceWords(en, { ...actor, doing: null, movement: 'running' }, () => '')).toBe('Running');
  });
});

describe('stageNames', () => {
  const scene = stageScene('S', ROOM_ENTRY())!;
  const { name, zone } = sceneNames(en, scene, LAYOUT, { C_ANA: 'Ana', I_PHONE: 'Phone' });

  it('names people, things, doors, areas and furniture, and the space beyond a door', () => {
    expect(name('C_ANA')).toBe('Ana');
    expect(name('I_PHONE')).toBe('Phone');
    expect(name('obj_door')).toBe(en('rc3_stage_the_door'));
    expect(zone('z_bed')).toBe('Bed');
    expect(zone('ext_z_door')).toBe('Beyond the door');
    expect(name('obj_bed')).toBe('bed');
    expect(zone(null)).toBe(en('rc3_stage_unspecified'));
  });

  it('keeps free words, and puts names where ids stand in them', () => {
    expect(name('up')).toBe(en('rc3_stage_word_up'));
    expect(name('camera')).toBe(en('rc3_stage_the_camera'));
    expect(name("the children's hands")).toBe("the children's hands");
    expect(name('C_ANA and obj_bed')).toBe('Ana and bed');
    expect(name('C_UNKNOWN_PERSON')).toBe('Unknown Person');
  });
});
