import { describe, expect, it } from 'vitest';
import { translate } from '@/lib/i18n';
import type { Rc3VoiceProfile } from '@/components/Mithril/services/firestore/rc3VoiceBible';
import { AGE_ORDER, groupVoiceProfiles, mayNotFitAge, stageKey } from './voiceStages';

const p = (over: Partial<Rc3VoiceProfile>): Rc3VoiceProfile => ({
  docId: over.characterKey ?? 'd',
  characterKey: 'name:Hana',
  displayName: 'Hana',
  status: 'draft',
  version: 1,
  ...over,
});

describe('voice stages (VS)', () => {
  it('groups a character’s ages into one card, youngest first, with the unknown-age profile last', () => {
    const groups = groupVoiceProfiles([
      p({ characterKey: 'name:Hana', variantIds: ['C_HANA_CHILD', 'C_HANA_PRESENT', 'C_HANA_CHILD_DREAM'] }),
      p({ characterKey: 'name:Hana#age:young_adult', stage: 'young_adult', baseKey: 'name:Hana', variantIds: ['C_HANA_PRESENT'] }),
      p({ characterKey: 'name:Hana#age:pre_teen', stage: 'pre_teen', baseKey: 'name:Hana', variantIds: ['C_HANA_CHILD_DREAM'] }),
      p({ characterKey: 'name:Min', displayName: 'Min', variantIds: ['C_MIN'] }),
    ]);
    expect(groups.map((g) => g.base)).toEqual(['name:Hana', 'name:Min']);
    const [hana, min] = groups;
    expect(hana.stages.map((s) => s.stage)).toEqual(['pre_teen', 'young_adult']);
    expect(hana.unstaged?.characterKey).toBe('name:Hana');
    // Only the ids no age speaks for stay on the unknown-age row.
    expect(hana.unknownIds).toEqual(['C_HANA_CHILD']);
    expect(min.stages).toEqual([]);
    expect(min.unstaged?.characterKey).toBe('name:Min');
    expect(min.unknownIds).toEqual([]);
  });

  it('reads the base key from the stage key when baseKey is missing', () => {
    const [g] = groupVoiceProfiles([p({ characterKey: 'master:M1#age:elderly', stage: 'elderly' })]);
    expect(g.base).toBe('master:M1');
  });

  it('names every age in plain words, Korean and English, and an unknown one as unknown', () => {
    for (const stage of AGE_ORDER) {
      for (const lang of ['ko', 'en'] as const) {
        const word = translate(stageKey(stage), lang);
        expect(word).toBeTruthy();
        expect(word).not.toMatch(/_/);
      }
    }
    expect(stageKey('toddler')).toBe('rc3_voice_stage_unknown');
    expect(stageKey(null)).toBe('rc3_voice_stage_unknown');
  });

  it('marks only a young age still on its seeded pool voice (VS-9)', () => {
    const seeded = { history: [{ version: 1, voiceId: 'v1' }], voice: { providerVoiceId: 'v1' }, source: 'pool' };
    expect(mayNotFitAge(p({ ...seeded, stage: 'pre_teen' }))).toBe(true);
    expect(mayNotFitAge(p({ ...seeded, stage: 'young_adult' }))).toBe(false);
    expect(mayNotFitAge(p({ ...seeded, stage: 'pre_teen', source: 'rc3VoiceCast' }))).toBe(false);
    expect(mayNotFitAge(p({ ...seeded, stage: 'pre_teen', voice: { providerVoiceId: 'v2' } }))).toBe(false);
    expect(mayNotFitAge(p({ ...seeded }))).toBe(false);
  });
});
