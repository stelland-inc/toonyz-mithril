import { readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  rc3SceneTextCurrent,
  rc3SceneTextsByShot,
  rc3SceneTextsForRun,
  rc3ShotTexts,
  type Rc3SceneTextEntry,
} from './sceneText';

const LINE_A = '오늘 밤 열두 시, 정원에서 기다릴게';
const LINE_B = '더는 늦지 마';

const script = {
  scenes: [
    {
      scene_id: 'S02',
      beats: [
        { beat_id: 'S02_B01', actor_refs: ['C_A'], text: "'안 갈 거야'라고 그녀가 말했다." },
        { beat_id: 'S02_B03', actor_refs: ['C_A'], source_refs: ['P1'], text: `쪽지에는 '${LINE_A}'라고 적혀 있다.` },
      ],
    },
    {
      scene_id: 'S05',
      beats: [{ beat_id: 'S05_B02', actor_refs: ['C_A', 'I_PAPER_NOTE'], text: `종이에 "${LINE_B}"라고 적혀 있다.` }],
    },
  ],
};

const direction = {
  shots: [
    { shot_id: 'S02_SH01', primary_beat_ids: ['S02_B01'], asset_ids: ['CHAR:C_A'] },
    { shot_id: 'S02_SH03', primary_beat_ids: ['S02_B03'], asset_ids: ['CHAR:C_A', 'ITEM:I_PAPER_NOTE'] },
    { shot_id: 'S05_SH01', primary_beat_ids: ['S05_B02'], asset_ids: ['ITEM:I_PAPER_NOTE'] },
  ],
};

const entry = (over: Partial<Rc3SceneTextEntry>): Rc3SceneTextEntry => ({
  id: 'ST1',
  beatId: 'S02_B03',
  itemId: 'I_PAPER_NOTE',
  text: LINE_A,
  source: 'auto',
  ...over,
});

describe('rc3ShotTexts (mirror of shot_texts)', () => {
  const entries = [entry({}), entry({ id: 'ST2', beatId: 'S05_B02', text: LINE_B })];

  it('gives each text shot its line and no other shot anything', () => {
    expect(rc3SceneTextsByShot(direction, entries, script)).toEqual({
      S02_SH01: {},
      S02_SH03: { I_PAPER_NOTE: LINE_A },
      S05_SH01: { I_PAPER_NOTE: LINE_B },
    });
  });

  it('skips empty text', () => {
    expect(rc3ShotTexts(direction.shots[2], [entry({ beatId: 'S05_B02', text: '  ' })])).toEqual({});
  });

  it('an entry with no item takes the beat actor ref, then the beat single item, then the shot single ITEM asset', () => {
    const noItem = entry({ itemId: '' });
    expect(rc3ShotTexts(direction.shots[1], [noItem], script, { P1: ['I_NOTE'] })).toEqual({ I_NOTE: LINE_A });
    expect(rc3ShotTexts(direction.shots[1], [noItem], script)).toEqual({ I_PAPER_NOTE: LINE_A });
    expect(rc3ShotTexts(direction.shots[2], [entry({ itemId: '', beatId: 'S05_B02', text: LINE_B })], script)).toEqual({
      I_PAPER_NOTE: LINE_B,
    });
  });

  it('an entry that cannot find an item is skipped', () => {
    const shot = { shot_id: 'X', primary_beat_ids: ['S02_B03'], asset_ids: ['ITEM:I_A', 'ITEM:I_B'] };
    expect(rc3ShotTexts(shot, [entry({ itemId: '' })], script)).toEqual({});
  });

  it('two entries on one item in one shot join with a newline, in entry order', () => {
    const shot = { shot_id: 'X', primary_beat_ids: ['S02_B03', 'S05_B02'], asset_ids: [] };
    const both = [entry({}), entry({ id: 'ST2', beatId: 'S05_B02', text: LINE_B })];
    expect(rc3ShotTexts(shot, both, script)).toEqual({ I_PAPER_NOTE: `${LINE_A}\n${LINE_B}` });
  });
});

describe('rc3SceneTextsForRun', () => {
  it('is undefined (no comparison) for a run that never had the feature on', () => {
    expect(rc3SceneTextsForRun({ script }, direction)).toBeUndefined();
    expect(rc3SceneTextsForRun(null, direction)).toBeUndefined();
  });

  it('is a per-shot map once the run has a list, even an empty one', () => {
    expect(rc3SceneTextsForRun({ script, sceneText: [] }, direction)).toEqual({
      S02_SH01: {},
      S02_SH03: {},
      S05_SH01: {},
    });
    expect(rc3SceneTextsForRun({ script, sceneText: [entry({})] }, direction)?.S02_SH03).toEqual({
      I_PAPER_NOTE: LINE_A,
    });
  });
});

const fixturePath = path.join(process.cwd(), 'mithril-backend/tests/fixtures/rc3_scene_text_currency.json');

describe('currency rule, shared fixture (#1037 D9)', () => {
  const fixture = JSON.parse(readFileSync(fixturePath, 'utf-8')) as {
    rule: { name: string; recorded: Record<string, string> | null; now: Record<string, string> | null; current: boolean }[];
  };

  it('loads the cases', () => {
    expect(fixture.rule.length).toBeGreaterThanOrEqual(8);
  });

  it.each(fixture.rule.map((c) => [c.name, c] as const))('%s', (_name, c) => {
    expect(rc3SceneTextCurrent(c.recorded, c.now)).toBe(c.current);
  });
});
