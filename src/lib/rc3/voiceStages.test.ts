import { describe, expect, it } from 'vitest';
import { translate } from '@/lib/i18n';
import type { Rc3VoiceProfile } from '@/components/Mithril/services/firestore/rc3VoiceBible';
import { AGE_ORDER, groupVoiceProfiles, mayNotFitAge, profileForRow, sharedWith, stageKey } from './voiceStages';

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

  describe('the profile a character card shows (VC)', () => {
    const base = p({ characterKey: 'name:Hana', docId: 'base', variantIds: ['C_HANA_CHILD', 'C_HANA_PRESENT', 'C_HANA_CHILD_DREAM'] });
    const child = p({ characterKey: 'name:Hana#age:pre_teen', docId: 'child', stage: 'pre_teen', baseKey: 'name:Hana', variantIds: ['C_HANA_CHILD_DREAM'] });
    const adult = p({ characterKey: 'name:Hana#age:young_adult', docId: 'adult', stage: 'young_adult', baseKey: 'name:Hana', variantIds: ['C_HANA_PRESENT'] });
    const min = p({ characterKey: 'name:Min', docId: 'min', displayName: 'Min', names: ['Min'], variantIds: ['C_MIN'] });

    it('takes the age profile before the base one that saw the same id', () => {
      expect(profileForRow([base, child, adult], 'C_HANA_CHILD_DREAM', 'Hana')?.docId).toBe('child');
      expect(profileForRow([base, adult, child], 'C_HANA_PRESENT', 'Hana')?.docId).toBe('adult');
      expect(profileForRow([base, child, adult], 'C_HANA_CHILD', 'Hana')?.docId).toBe('base');
    });

    it('falls back to the name only for a character without ages, and never to an age profile', () => {
      expect(profileForRow([min], 'C_MIN_NEW', ' M in ')?.docId).toBe('min');
      // Hana has age profiles: an unseen variant is the backend's to place, not the base's.
      expect(profileForRow([base, child, adult], 'C_HANA_NEW', 'Hana')).toBeNull();
      expect(profileForRow([child], 'C_HANA_NEW', 'Hana')).toBeNull();
      expect(profileForRow([min], 'C_X', '')).toBeNull();
    });

    it('lists, for each shown profile, the cards that show it', () => {
      const rows = [
        { id: 'C_HANA_CHILD_DREAM', label: 'Hana' },
        { id: 'C_HANA_PRESENT', label: 'Hana' },
        { id: 'C_MIN', label: 'Min' },
        { id: 'C_NOBODY', label: 'Nobody' },
      ];
      expect(Object.fromEntries(sharedWith([base, min], rows))).toEqual({
        base: ['C_HANA_CHILD_DREAM', 'C_HANA_PRESENT'],
        min: ['C_MIN'],
      });
      expect(Object.fromEntries(sharedWith([base, child, adult, min], rows))).toEqual({
        child: ['C_HANA_CHILD_DREAM'],
        adult: ['C_HANA_PRESENT'],
        min: ['C_MIN'],
      });
    });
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
