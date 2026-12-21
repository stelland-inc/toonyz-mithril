import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  RC3_NARRATOR_VOICE_ID,
  RC3_VOICES,
  rc3AutomaticVoice,
  rc3CharacterVoices,
  rc3ClipSpeakers,
  rc3ClipVoicesCurrent,
  rc3GlossaryGenders,
  rc3DescriptionGender,
  rc3ResolveVoice,
} from './voices';

const BACKEND = join(process.cwd(), 'mithril-backend');
const json = JSON.parse(
  readFileSync(join(BACKEND, 'app', 'core', 'rc3_voices.json'), 'utf-8')
) as Array<Record<string, unknown>>;
const parity = JSON.parse(
  readFileSync(join(BACKEND, 'tests', 'fixtures', 'rc3_voice_parity.json'), 'utf-8')
) as {
  automatic: Array<{ id: string; gender: string | null; voiceId: string }>;
  descriptionGender: Array<{ text: string; gender: string | null }>;
};

describe('RC3 voice list', () => {
  it('equals rc3_voices.json (publicOwnerId is backend-only)', () => {
    const backend = json.map((v) => {
      const copy = { ...v };
      delete copy.publicOwnerId;
      return copy;
    });
    expect([...RC3_VOICES]).toEqual(backend);
  });

  it('has 6 female, 6 male and one narrator', () => {
    expect(rc3CharacterVoices('female')).toHaveLength(6);
    expect(rc3CharacterVoices('male')).toHaveLength(6);
    expect(RC3_VOICES.filter((v) => v.narrator).map((v) => v.id)).toEqual([RC3_NARRATOR_VOICE_ID]);
  });
});

describe('shared parity fixture', () => {
  it.each(parity.automatic.map((c) => [`${c.id}|${c.gender}`, c] as const))('%s', (_l, c) => {
    expect(rc3AutomaticVoice(c.id, c.gender)).toBe(c.voiceId);
  });

  it.each(parity.descriptionGender.map((c) => [c.text || '<empty>', c] as const))(
    'description %s',
    (_l, c) => {
      expect(rc3DescriptionGender(c.text)).toBe(c.gender);
    }
  );
});

// #1122 R9: the same table as mithril-backend/tests/test_rc3_voices.py.
const genderCases = JSON.parse(
  readFileSync(join(BACKEND, 'tests', 'fixtures', 'voice_gender_cases.json'), 'utf-8')
) as Array<{ text: string; gender: string | null }>;

describe('rc3DescriptionGender on English and Korean text', () => {
  it.each(genderCases)('$text -> $gender', (c) => {
    expect(rc3DescriptionGender(c.text)).toBe(c.gender);
  });
});

describe('rc3ResolveVoice', () => {
  const male = rc3CharacterVoices('male')[0].id;

  it('never gives a character the narrator and honors gender', () => {
    for (let i = 0; i < 300; i++) {
      for (const g of [null, 'female', 'male'] as const) {
        const v = RC3_VOICES.find((x) => x.id === rc3AutomaticVoice(`C_X${i}_PRESENT`, g))!;
        expect(v.narrator).toBe(false);
        if (g) expect(v.gender).toBe(g);
      }
    }
  });

  it('orders pick, glossary gender, description', () => {
    expect(rc3ResolveVoice('C_A_PRESENT', { C_A_PRESENT: male }, 'female')).toBe(male);
    expect(rc3ResolveVoice('C_A_PRESENT', null, 'male', '여성')).toBe(
      rc3AutomaticVoice('C_A_PRESENT', 'male')
    );
    expect(rc3ResolveVoice('C_A_PRESENT', null, null, '여성')).toBe(
      rc3AutomaticVoice('C_A_PRESENT', 'female')
    );
    expect(rc3ResolveVoice('C_A_PRESENT')).toBe(rc3AutomaticVoice('C_A_PRESENT'));
  });

  it('ignores stale and narrator picks', () => {
    const auto = rc3AutomaticVoice('C_A_PRESENT');
    expect(rc3ResolveVoice('C_A_PRESENT', { C_A_PRESENT: 'gone' })).toBe(auto);
    expect(rc3ResolveVoice('C_A_PRESENT', { C_A_PRESENT: RC3_NARRATOR_VOICE_ID })).toBe(auto);
  });
});

describe('rc3ClipVoicesCurrent', () => {
  const rec = [
    { speaker: 'C_A', voiceId: 'vA' },
    { speaker: 'C_B', voiceId: 'vB' },
  ];

  it('reads the speakers from an object, a list and ignores the narrator', () => {
    expect(rc3ClipSpeakers({ lipsyncVoice: rec[0] })).toEqual({ C_A: 'vA' });
    expect(rc3ClipSpeakers({ lipsyncVoice: [...rec, { speaker: null, voiceId: 'vN' }] })).toEqual({
      C_A: 'vA',
      C_B: 'vB',
    });
    expect(rc3ClipSpeakers({})).toEqual({});
  });

  it('a new clip compares every speaker; an old one only a picked speaker', () => {
    const changed = { C_A: 'vA2', C_B: 'vB' };
    expect(rc3ClipVoicesCurrent({ lipsyncVoice: rec, voiceList: 'rc3-v1' }, changed)).toBe(false);
    expect(rc3ClipVoicesCurrent({ lipsyncVoice: rec }, changed)).toBe(true);
    expect(rc3ClipVoicesCurrent({ lipsyncVoice: rec }, changed, { C_A: 'vA2' })).toBe(false);
    expect(rc3ClipVoicesCurrent({}, changed, { C_A: 'vA2' })).toBe(true);
  });
});

describe('rc3GlossaryGenders', () => {
  it('keeps female / male variants only', () => {
    expect(
      rc3GlossaryGenders([
        { variants: [{ id: 'C_A', gender: 'female' }, { id: 'C_B', gender: 'unknown' }, { id: 'C_C' }] },
        { variants: [{ id: 'C_D', gender: ' Male ' }] },
      ])
    ).toEqual({ C_A: 'female', C_D: 'male' });
    expect(rc3GlossaryGenders(null)).toEqual({});
  });
});
