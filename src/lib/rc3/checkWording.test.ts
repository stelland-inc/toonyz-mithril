import { describe, expect, it } from 'vitest';
import { TRANSLATIONS } from '@/lib/i18n/translations.generated';
import { checkFamily, familyKey, FAMILY_CODES, severityKey, shotNumber, type CheckFamily } from './checkWording';

// The checklist's table (docs/audit/rc4/E1/continuity_list_review/CONTINUITY_LIST_CHECKLIST.md §2), written out on its
// own so a code moved to another family, or dropped, fails here.
const EXPECTED: Record<Exclude<CheckFamily, 'other'>, string[]> = {
  position: ['ENTRY_DEPARTURE', 'CT01', 'CT02', 'CT03', 'CT05', 'CT07', 'CT24', 'NOT_PRESENT', 'ACTOR_ABSENT',
    'ENTER_WHILE_PRESENT', 'NOT_REACHABLE', 'CONTACT_NOT_ADJACENT'],
  reblock: ['REBLOCK_WITHOUT_REASON', 'REBLOCK_NOT_AT_CUT', 'REBLOCK_NO_SETUP_CHANGE', 'REBLOCK_UNSOURCED',
    'REBLOCK_REASON_NOT_ALLOWED', 'REBLOCK_OUT_OF_SCOPE', 'CT23'],
  side: ['SIDE_CHANGE', 'SIDE_CHANGE_WITHOUT_CROSSING', 'REBLOCK_CROSSES_SIDE', 'CT15'],
  door: ['DOOR_PASSAGE_CLOSED', 'CT04', 'ALREADY_OPEN', 'ALREADY_CLOSED', 'DOOR_BLOCKED', 'BLOCK_CLOSED_DOOR', 'NOT_BLOCKING',
    'BOUNDARY_WITHOUT_DOOR'],
  places: ['ZONE_UNMAPPED', 'OPENING_UNMAPPED', 'UNKNOWN_ZONE', 'UNKNOWN_OPENING', 'OPENING_NOT_ADJACENT', 'CT06', 'CT17', 'CT18'],
  objects: ['NEW_PROP_IN_CONTINUOUS_ENTRY', 'PROP_ID_REPLACED', 'NOT_HOLDING', 'HELD_BY_OTHER', 'HOLDER_CONFLICT',
    'CARRY_INVALID', 'CONTAINER_CYCLE', 'CT10', 'CT14', 'CT25', 'ITEM_DESTROYED'],
  clothing: ['OUTFIT_WITHOUT_SOURCE', 'OUTFIT_CHANGE_WITHOUT_SKIP'],
  condition: ['CONDITION_WITHOUT_SOURCE', 'CONDITION_KIND_INVALID', 'CONDITION_KIND_MISSING', 'PHYSICAL_WITHOUT_EVIDENCE',
    'PERMANENT_WITHOUT_EVIDENCE', 'HEAL_WITHOUT_INJURY', 'HEAL_TARGET_AMBIGUOUS', 'ACTS_AGAINST_CONDITION',
    'SCRIPT_SEES_WHILE_BLIND', 'ENTRY_CONTRADICTS_STATE'],
  change: ['WORLD_CHANGE_WITHOUT_SOURCE', 'CHANGE_WITHOUT_SOURCE', 'CT12', 'CT13'],
  ability: ['ABILITY_WITHOUT_ID', 'IDENTITY_WITHOUT_ID', 'ABILITY_UNAVAILABLE', 'ABILITY_UNKNOWN'],
  camera: ['SIDES_SWAPPED', 'CONTINUOUS_SETUP_CHANGED', 'CT16'],
  opening: ['SCENE_OPENS_CONTINUOUS', 'CT22'],
  acting: ['EMOTION_JUMP', 'MISSING_REACTION', 'NO_PERFORMANCE', 'NO_SHEET', 'NUANCE_PATH', 'EXPRESSION_AGAINST_LINE'],
  address: ['WRONG_ADDRESS'],
  series: ['LEDGER_POSSESSION', 'LEDGER_CONDITION'],
  flashback: ['FLASHBACK_UNANCHORED', 'FLASHBACK_PRESENT_VARIANT'],
  repair: ['REPAIR_UNSUPPORTED_CHANGE'],
  unchecked: ['ENGINE_ERROR', 'ROOM_UNAVAILABLE', 'UNKNOWN_ENTITY', 'UNKNOWN_VERB', 'SHOTS_MISMATCH'],
  note: ['DESCRIPTION_KEPT', 'STATE_DEMOTED'],
};
const FAMILIES = [...Object.keys(EXPECTED), 'other'] as CheckFamily[];

describe('checkWording (CL-3): rule codes in plain words', () => {
  it('puts every code of the checklist in its family, and nothing else in any family', () => {
    for (const [family, codes] of Object.entries(EXPECTED)) {
      for (const code of codes) expect([code, checkFamily(code)]).toEqual([code, family]);
    }
    const mapped = Object.values(FAMILY_CODES).flat();
    expect([...mapped].sort()).toEqual(Object.values(EXPECTED).flat().sort());
    expect(new Set(mapped).size).toBe(mapped.length); // no code in two families
  });

  it('gives any code it does not know, or none, the "other" family, so no code ever shows bare', () => {
    expect(checkFamily('A_RULE_ADDED_LATER')).toBe('other');
    expect(checkFamily('entry_departure')).toBe('other'); // codes are exact
    expect(checkFamily('')).toBe('other');
    expect(checkFamily(null)).toBe('other');
    expect(checkFamily(undefined)).toBe('other');
  });

  it('has a Korean and an English sentence for every family, with no code or underscore in either', () => {
    for (const family of FAMILIES) {
      const entry = TRANSLATIONS[familyKey(family)] as Record<string, string>;
      for (const language of ['ko', 'en']) {
        const sentence = entry?.[language] ?? '';
        expect([family, language, sentence.length > 0]).toEqual([family, language, true]);
        expect(sentence).not.toMatch(/_|\b[A-Z]{2,}\d*\b/);
      }
    }
    expect(new Set(FAMILIES.map(familyKey)).size).toBe(FAMILIES.length);
  });

  it('says how serious a line is in a word (CL-7)', () => {
    expect(severityKey('error')).toBe('rc3_check_severity_error');
    expect(severityKey('warning')).toBe('rc3_check_severity_warning');
    expect(severityKey(undefined)).toBe('rc3_check_severity_warning');
  });

  it('reads a shot number from the shot ID forms in use, and nothing from anything else (CL-4)', () => {
    expect(shotNumber('SH005')).toBe('5');
    expect(shotNumber('S03_SH020')).toBe('20');
    expect(shotNumber('S01_SHOT3')).toBe('3');
    expect(shotNumber('S01_02')).toBe('2');
    expect(shotNumber('SH0')).toBe('0');
    expect(shotNumber('S02')).toBeNull();
    expect(shotNumber('front_door')).toBeNull();
    expect(shotNumber('')).toBeNull();
    expect(shotNumber(null)).toBeNull();
  });
});
