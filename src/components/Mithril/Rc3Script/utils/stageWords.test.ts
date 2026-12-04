/* eslint-disable mithril/no-raw-hangul -- Korean particles and story names under test, not UI copy */
import { describe, expect, it } from 'vitest';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import { changeText, doorWord, nuanceWord, objectWord, particles, sizeWord, stanceWords, thingsText, transitionWord } from './stageWords';
import { sceneNames } from './stageNames';
import { stagedScene, verifiedScene, type StageActor, type StageChange } from './stagePlan';
import { ROOMS, WALLS_ENTRY, WALLS_PLAN, sceneEntry } from './stageFixture';

const staged = stagedScene('S01_DOOR', WALLS_ENTRY())!;
const walls = verifiedScene(WALLS_PLAN(), staged)!;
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
    const { name, zone } = sceneNames(en, staged, walls, null, { C_ANA: 'Ana' });
    const word = (id: string | null | undefined) => (id && walls.zones.some((z) => z.id === id) ? zone(id) : name(id));
    expect(changeText(en, walls.shots[0].changes[0], word)).toBe('Ana moves: Bed → Door area');
    expect(changeText(en, walls.shots[1].changes[0], word)).toBe('Bo comes in: Beyond the door');
    const change = (extra: Partial<StageChange>): StageChange => ({ kind: 'item', verb: 'put_down', actor: 'C_ANA', target: 'p_bag', from: null, to: 'p_bag', applied: true, waiting: false, atCut: false, ...extra });
    expect(changeText(en, change({}), word, () => true)).toContain('into');
    expect(changeText(en, change({ kind: 'move', verb: 'move', from: 'z_bed', to: 'z_bed' }), word)).toContain('within');
    expect(changeText(en, change({ kind: 'other', verb: '', target: null, to: null }), word)).toBe(interpolate(en('rc3_stage_change_unnamed'), { who: 'Ana' }));
    expect(changeText(en, change({ kind: 'reblock', verb: 'reblock', from: 'z_bed', to: 'z_bed' }), word)).toBe(interpolate(en('rc3_stage_change_adjust'), { who: 'Ana' }));
    expect(changeText(en, change({ kind: 'reblock', verb: 'reblock', from: 'z_bed', to: 'z_door' }), word)).toContain('Bed → Door area');
    expect(changeText(en, change({ kind: 'other', verb: 'do_magic', target: null, to: null }), word)).toContain('do magic');
    expect(changeText(en, change({ kind: 'move', verb: 'move', from: null, to: 'z_bed' }), word)).toContain(`${en('rc3_stage_unknown')} →`);
  });

  it('says what someone is doing before how they stand; unknown stays unknown', () => {
    const actor: StageActor = { id: 'C_ANA', present: true, zone: 'z_bed', posture: 'standing', movement: null, facing: null, doing: { kind: 'lying_on', with: 'obj_bed' }, holding: [], worn: [], pocket: [] };
    expect(stanceWords(en, actor, () => 'the bed')).toBe('Lying on the bed');
    expect(stanceWords(en, { ...actor, doing: null, movement: 'running' }, () => '')).toBe('Running');
    expect(stanceWords(en, { ...actor, doing: undefined, movement: undefined }, () => '')).toBe('Standing');
    expect(stanceWords(en, { ...actor, doing: null, posture: null }, () => '')).toBe(en('rc3_stage_unknown'));
    expect(doorWord(en, null)).toBe(en('rc3_stage_unknown'));
    expect(thingsText(en, { ...actor, holding: ['a'], worn: ['b', 'c'], pocket: ['d'] }, (id) => id ?? '')).toEqual(['Holding: a', 'Wearing: b, c', 'Put away: d']);
    expect(thingsText(en, actor, () => '')).toEqual([]);
  });
});

describe('stageNames', () => {
  const { name, zone, space, room } = sceneNames(en, staged, walls, null, { C_ANA: 'Ana', I_PHONE: 'Phone', L_ROOM: "Ana's room" });

  it('names people, things, doors, areas and furniture, and the space beyond a door', () => {
    expect(name('C_ANA')).toBe('Ana');
    expect(name('I_PHONE')).toBe('Phone');
    expect(name('obj_door')).toBe(en('rc3_stage_the_door'));
    expect(zone('z_bed')).toBe('Bed');
    expect(zone('ext_z_door')).toBe('Beyond the door');
    expect(name('obj_bed')).toBe('bed');
    expect(zone(null)).toBe(en('rc3_stage_unknown'));
  });

  it('names a space: the room by its place, beyond a door, or another room', () => {
    expect(room).toBe("Ana's room");
    expect(space('z_bed')).toBe("Ana's room");
    expect(space('ext_z_door')).toBe('Beyond the door');
    expect(space('z_counter')).toBe('Another room: counter');
    expect(space(null)).toBe(en('rc3_stage_unknown'));
  });

  it('uses the room\'s own words when they are given', () => {
    const words = { roomId: 'room', version: 3, zones: { z_bed: 'KO BED' }, objects: { obj_bed: 'KO THING' } };
    const own = sceneNames(ko, staged, walls, words, {});
    expect(own.zone('z_bed')).toBe('KO BED');
    expect(own.name('obj_bed')).toBe('KO THING');
  });

  it('keeps free words, and puts names where ids stand in them', () => {
    expect(name('up')).toBe(en('rc3_stage_word_up'));
    expect(name('camera')).toBe(en('rc3_stage_the_camera'));
    expect(name("the children's hands")).toBe("the children's hands");
    expect(name('C_ANA and obj_bed')).toBe('Ana and bed');
    expect(name('C_UNKNOWN_PERSON')).toBe('Unknown Person');
  });

  it('uses the page\'s label for an id the scene does not hold, and spells any other id', () => {
    const labelled = sceneNames(en, staged, walls, null, { HERO: 'The hero', HERO_A: 'Hero', ITEM_SWORD: 'Sword', E_DOCTOR_01: 'Doctor' });
    expect(['HERO_A', 'ITEM_SWORD', 'E_DOCTOR_01', 'PROP_LAMP'].map((id) => labelled.name(id))).toEqual(['Hero', 'Sword', 'Doctor', 'Prop Lamp']);
    expect(labelled.name('HERO')).toBe('The hero'); // an id with no underscore in it
    expect(labelled.name('behind E_DOCTOR_01 and PROP_LAMP')).toBe('behind Doctor and Prop Lamp');
    const odd = verifiedScene({ ...WALLS_PLAN(), layout: { ...WALLS_PLAN().layout!, objects: [{ id: 'big_wardrobe_2', label: '', wall: 'E', order: 1 }], zones: [{ id: 'z_bed', label: 'near obj_bed', boundary: false, anchors: [], outside: false, wall: 'W' }] } }, staged)!;
    const names = sceneNames(en, staged, odd, null, {});
    expect(names.name('big_wardrobe_2')).not.toContain('_');
    expect(names.zone('z_bed')).toBe('near bed');
  });

  it('never shows an id, with or without a plan', () => {
    const { plan, sceneGraphs } = ROOMS();
    for (const planned of plan.scenes) {
      const own = stagedScene(planned.sceneId, sceneGraphs[planned.sceneId])!;
      for (const scene of [verifiedScene(planned, own), null]) {
        const names = sceneNames(ko, own, scene, null, {});
        const ids = [...own.cast, ...own.things, 'z_counter', 'ext_z_entry', 'obj_front_door', 'o_gate', 'L_KITCHEN', ...(planned.layout?.zones ?? []).map((z) => z.id)];
        for (const id of ids) for (const say of [names.name, names.zone, names.space]) expect(say(id)).not.toMatch(/^[A-Za-z]+_|_/);
      }
    }
    expect(sceneNames(en, stagedScene('S', sceneEntry())!, null, null, {}).name('C_BO')).toBe('Bo'); // its stored name is only the id
  });
});
