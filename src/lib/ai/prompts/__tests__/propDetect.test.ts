import { describe, it, expect } from 'vitest';
import { propDetectCharactersV1, propDetectCharactersV2 } from '../prop-detect';

const allClips = [{ clipId: '1-1', story: 'C_ELISA_PRESENT walks in.', imagePrompt: 'p' }];
const base = { allClips, targetIds: ['C_ELISA_PRESENT', 'C_KYLE_PRESENT'], genre: 'Fantasy' };
const descs = { C_ELISA_PRESENT: 'Protagonist, a noble lady', C_KYLE_PRESENT: "Protagonist's son" };

describe('propDetectCharactersV2 (#968)', () => {
  it('is a new id at 1.1.0 and leaves V1 alone', () => {
    expect(propDetectCharactersV2.id).toBe('prop-detect-characters-v2');
    expect(propDetectCharactersV2.version).toBe('1.1.0');
    expect(propDetectCharactersV1.version).toBe('1.0.0');
  });

  it('has no protagonist-opposite gender rule anywhere', () => {
    const out = propDetectCharactersV2.render({ ...base, characterDescriptions: descs });
    expect(out).not.toContain('반대 성별');
    expect(out).not.toContain('Female이라면 Male');
    expect(out).not.toMatch(/성별, 스타일/);
    // the other opposite defaults stay
    expect(out).toContain('미정의 시 주인공과 반대 색계열');
    expect(out).toContain('미정의 시 주인공과 반대 성격');
    // V1 still has it
    expect(propDetectCharactersV1.render({ ...base, characterDescriptions: descs })).toContain('반대 성별');
  });

  it('lists known facts with their quote and skips unknown ones', () => {
    const out = propDetectCharactersV2.render({
      ...base,
      characterSourceFacts: {
        C_ELISA_PRESENT: { gender: 'female', evidence: '그녀는' },
        C_KYLE_PRESENT: { gender: 'unknown' },
      },
    });
    expect(out).toContain('[원문 확정 사실 - 반드시 준수]');
    expect(out).toContain('- **C_ELISA_PRESENT**: Female (원문: "그녀는")');
    expect(out).not.toContain('- **C_KYLE_PRESENT**: ');
  });

  it('omits the facts block when there is no known fact', () => {
    const out = propDetectCharactersV2.render({ ...base, characterSourceFacts: { C_KYLE_PRESENT: { gender: 'unknown' } } });
    expect(out).not.toContain('[원문 확정 사실 - 반드시 준수]');
  });

  it('tells the model to leave gender empty without a fact, and keeps to the lasting look', () => {
    const out = propDetectCharactersV2.render(base);
    expect(out).toContain('없으면 빈 문자열("")로 두고 추측하지 마십시오');
    expect(out).toContain('외형 묘사 규칙 (영구적인 외형만)');
    expect(out).toContain('흉터, 의수, 실명');
  });
});
