import { describe, it, expect, vi, afterEach } from 'vitest';
import { buildCharacterSourceFacts } from './characterSourceFacts';
import type { IdConverterEntity } from '../services/firestore/types';

const glossary = [
  {
    name: 'A', type: 'CHARACTER', role: 'main',
    variants: [
      { id: 'C_A_PRESENT', description: 'd', tags: [], gender: 'female', genderEvidence: 'Q' },
      { id: 'C_A_CHILD', description: 'd', tags: [], gender: 'unknown', genderEvidence: '' },
      { id: 'C_A_OLD', description: 'd', tags: [] }, // pre-#968 variant: no gender
    ],
  },
  { name: 'I', type: 'ITEM', role: 'extra', variants: [{ id: 'I_X', description: 'd', tags: [], gender: 'male' }] },
] as unknown as IdConverterEntity[];

afterEach(() => vi.unstubAllEnvs());

describe('buildCharacterSourceFacts (#968)', () => {
  it('is empty with the gate OFF', () => {
    vi.stubEnv('NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS', '');
    expect(buildCharacterSourceFacts(glossary)).toEqual({});
  });

  it('maps characters with a gender, keeps unknown, skips old variants and non-characters', () => {
    vi.stubEnv('NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS', 'true');
    expect(buildCharacterSourceFacts(glossary)).toEqual({
      C_A_PRESENT: { gender: 'female', evidence: 'Q' },
      C_A_CHILD: { gender: 'unknown' },
    });
  });

  it('tolerates a missing glossary', () => {
    vi.stubEnv('NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS', 'true');
    expect(buildCharacterSourceFacts(undefined)).toEqual({});
    expect(buildCharacterSourceFacts(null)).toEqual({});
  });
});
