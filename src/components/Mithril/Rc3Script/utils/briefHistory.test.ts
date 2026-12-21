import { describe, expect, it } from 'vitest';
import { BRIEF_LOG_MAX, addNotes, briefVersions, nextBriefLog, readBriefLog } from './briefHistory';

const brief = (over = {}) => ({ targetDurationSec: 60, style: 'webtoon', productionConditions: '', allowVoiceover: false, ...over });
const at = (minute: number) => new Date(Date.UTC(2026, 11, 18, 10, minute)).toISOString();

describe('nextBriefLog', () => {
  it('keeps what the page had before the first change', () => {
    const log = nextBriefLog([], brief({ targetDurationSec: 90 }), { at: at(0), by: 'PD', previous: brief() });
    expect(log.map((e) => [e.brief.targetDurationSec, e.by])).toEqual([[60, ''], [90, 'PD']]);
  });

  it('typing is one version; a later change is another', () => {
    let log = nextBriefLog([], brief({ productionConditions: 'A' }), { at: at(0), by: 'PD', previous: brief() });
    log = nextBriefLog(log, brief({ productionConditions: 'A dog' }), { at: at(1), by: 'PD' });
    expect(log.map((e) => e.brief.productionConditions)).toEqual(['', 'A dog']);
    log = nextBriefLog(log, brief({ productionConditions: 'A cat' }), { at: at(20), by: 'PD' });
    expect(log.map((e) => e.brief.productionConditions)).toEqual(['', 'A dog', 'A cat']);
  });

  it('never folds away a version a script was written with, nor repeats the same one', () => {
    const first = nextBriefLog([], brief({ productionConditions: 'A' }), { at: at(0), by: 'PD' });
    const next = nextBriefLog(first, brief({ productionConditions: 'B' }), { at: at(1), by: 'PD', used: (b) => b.productionConditions === 'A' });
    expect(next).toHaveLength(2);
    expect(nextBriefLog(next, brief({ productionConditions: 'B ' }), { at: at(30), by: 'PD' })).toBe(next);
  });

  it('is bounded', () => {
    let log = nextBriefLog([], brief(), { at: at(0), by: 'PD' });
    for (let i = 1; i < 50; i++) log = nextBriefLog(log, brief({ targetDurationSec: 60 + i }), { at: at(i * 10), by: 'PD' });
    expect(log).toHaveLength(BRIEF_LOG_MAX);
    expect(log[log.length - 1].brief.targetDurationSec).toBe(109);
  });
});

describe('briefVersions', () => {
  it('names the runs of a version and adds the ones the log does not know', () => {
    const runBrief = (sec: number) => ({ target_duration_sec: sec, style: 'webtoon', production_conditions: '', allow_voiceover: false });
    const versions = briefVersions([{ brief: brief({ targetDurationSec: 90 }), at: at(10), by: 'PD' }], [
      { id: 'r2', brief: runBrief(90), createdAt: at(11) },
      { id: 'r1', brief: runBrief(60), createdAt: at(1) },
      { id: 'r0', brief: null },
    ]);
    expect(versions.map((v) => [v.brief.targetDurationSec, v.runIds])).toEqual([[90, ['r2']], [60, ['r1']]]);
  });
});

it('reads only well-formed entries', () => {
  expect(readBriefLog([{ brief: brief(), at: at(0), by: 'PD' }, { brief: {}, at: at(1) }, null, 'x'])).toHaveLength(1);
  expect(readBriefLog(undefined)).toEqual([]);
});

it('adds back only the missing note lines', () => {
  expect(addNotes('Keep the dog', 'Keep the dog\nHide the name')).toBe('Keep the dog\nHide the name');
  expect(addNotes('', 'Hide the name')).toBe('Hide the name');
  expect(addNotes('A', 'A')).toBe('A');
});
