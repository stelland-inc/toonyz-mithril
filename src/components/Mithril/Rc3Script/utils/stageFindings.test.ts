import { describe, expect, it } from 'vitest';
import { translate, type TranslationKey } from '@/lib/i18n';
import type { Rc3BlockingFinding } from '@/lib/rc3/rc3Blocking';
import { FINDING_KEYS, findingText } from './stageFindings';
import { ROOMS } from './stageFixture';

const en = (key: TranslationKey) => translate(key, 'en');
const ko = (key: TranslationKey) => translate(key, 'ko');
const name = (id: string | null | undefined) => (id === 'C_ARIN' ? 'Arin' : id === 'C_BORA' ? 'Bora' : id === 'o_gate' ? 'the gate' : 'somewhere');
const say = (finding: Partial<Rc3BlockingFinding>, t = en) => findingText(t, { code: 'X', group: 'position', sceneId: 'S', shotId: null, entity: null, ...finding } as Rc3BlockingFinding, name, () => 'Scene 1 · Shot 2');

describe('stageFindings', () => {
  it('has a sentence for every code the server can send, in both languages', () => {
    expect(Object.keys(FINDING_KEYS).sort()).toEqual([...ROOMS().codes].sort());
    for (const code of Object.keys(FINDING_KEYS))
      for (const t of [en, ko]) {
        const text = say({ code, entity: 'C_ARIN', detail: { other: 'C_BORA', opening: 'o_gate', zone: 'z_x', facing: 'C_BORA', since: 'S01_SH02', attribute: 'zone' } }, t);
        expect(text).not.toBe('');
        expect(text).not.toMatch(/\{|\}|undefined|_|[A-Z]{2,}_[A-Z]/);
      }
  });

  it('names who it is about and what with', () => {
    const { plan } = ROOMS();
    expect(plan.findings.map((f) => findingText(en, f, name, (id) => id))).toEqual([
      'Bora: moves while sitting or lying. They need to get up first.',
      'Bora: in the picture, but behind a closed door (the gate).',
    ]);
  });

  it('never shows a code it does not know, or an id where a name is missing', () => {
    expect(say({ code: 'SOMETHING_NEW', entity: 'C_ARIN' })).toBe('Arin: something in the staging needs a look.');
    expect(say({ code: 'constructor', entity: 'C_ARIN' })).toBe('Arin: something in the staging needs a look.');
    expect(say({ code: 'SCENE_START_CHANGED', entity: 'C_ARIN', detail: { attribute: 'something_else' } })).toContain(en('rc3_stage_unknown'));
  });
});
