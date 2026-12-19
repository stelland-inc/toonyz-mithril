import { describe, expect, it } from 'vitest';
import type { Rc3Run } from '../../services/firestore/types';
import { leavesOut, leftOut, unsettledIssues } from './leftOut';

const TEXT = [
  'Chapter 1', // 1
  'Long ago the four houses made a vow.', // 2
  '“Will you really come back for me?”', // 3
  'He nodded and walked to the gate.', // 4
  '‘He never keeps his word, not once in ten years.’', // 5
  'The gate closed behind him.', // 6
  'That was the last winter of the war.', // 7
  '(to be continued)', // 8
].join('\n');
const beat = (text: string, ...refs: number[]) => ({ beat_id: 'b', text, source_refs: refs.map((n) => `P000${n}`) });
const run = (beats: unknown[], extra: Record<string, unknown> = {}, changes: unknown[] = []): Rc3Run =>
  ({
    script: { scenes: [{ beats }], adaptation_changes: changes },
    source: { paragraphSplit: 'line', paragraphCount: 8 },
    scriptIssues: [],
    views: { scriptDigest: 'd1' },
    ...extra,
  }) as unknown as Rc3Run;
const ALL = [beat('four houses made a vow long ago', 2), beat('Will you really come back for me?', 3), beat('He nods and goes to the gate.', 4),
  beat('He never keeps his word, not once in ten years.', 5), beat('The gate closes.', 6), beat('The last winter of the war.', 7)];

describe('what a script leaves out', () => {
  it('nothing when every part is told; titles and dividers are no part', () => {
    const found = leftOut(run(ALL), TEXT);
    expect(found).toEqual({ parts: [], lines: [], thoughts: [], unsettled: [], important: false });
    expect(leavesOut(found)).toBe(false);
  });
  it('the opening and the ending, with no note from the writer, in the story order', () => {
    const found = leftOut(run(ALL.slice(1, 5)), TEXT);
    expect(found.parts).toEqual([
      { where: 'opening', quote: 'Long ago the four houses made a vow.', reason: '' },
      { where: 'ending', quote: 'That was the last winter of the war.', reason: '' },
    ]);
    expect(found.important).toBe(true);
  });
  it('a part in the middle is shown and needs no yes', () => {
    const found = leftOut(run(ALL.filter((_, i) => i !== 2), {}, [{ operation: 'omit', source_refs: ['P0004'], reason: 'Short of time.' }]), TEXT);
    expect(found.parts).toEqual([{ where: 'middle', quote: 'He nodded and walked to the gate.', reason: 'Short of time.' }]);
    expect(found.important).toBe(false);
  });
  it('a change that names an event means that event’s paragraphs; a shortened part is not a dropped one', () => {
    const extra = { storyPack: { events: [{ event_id: 'E1', source_refs: ['P0002'] }] } };
    const found = leftOut(run(ALL.slice(1), extra, [{ operation: 'omit', source_refs: ['E1'], reason: 'r' }, { operation: 'compress', source_refs: ['P0006'], reason: 'r' }]), TEXT);
    expect(found.parts).toEqual([{ where: 'opening', quote: 'Long ago the four houses made a vow.', reason: 'r' }]);
  });
  it('lines nobody says and thoughts nobody hears, though their paragraph is cited', () => {
    const found = leftOut(run([...ALL.slice(0, 1), beat('She looks up.', 3), ALL[2], beat('She frowns.', 5), ...ALL.slice(4)]), TEXT);
    expect(found.lines).toEqual(['Will you really come back for me?']);
    expect(found.thoughts).toEqual(['He never keeps his word, not once in ten years.']);
    expect(found.important).toBe(false);
  });
  it('never quotes another text than the one it was written from', () => {
    const found = leftOut(run(ALL.slice(1), {}, [{ operation: 'omit', source_refs: ['P0002'], reason: 'r' }]), `${TEXT}\nMore.`);
    expect(found.parts).toEqual([{ where: 'opening', quote: '', reason: 'r' }]);
    expect(leftOut(run(ALL.slice(1)), null).parts).toEqual([]);
  });
  it('the ending the story check missed counts, unless the check is of an older script', () => {
    const checks = (scriptDigest: string) => ({ sourceChecks: { scriptDigest, findings: [{ code: 'ENDING_LEFT_OUT' }] } });
    expect(leftOut(run(ALL, checks('d1')), TEXT).important).toBe(true);
    expect(leftOut(run(ALL, checks('d0')), TEXT).important).toBe(false);
  });
  it('keeps what the writer could not settle about the story, not its notes on pace', () => {
    const issue = (code: string, path: string, repair_owner = 'editorial') => ({ code, path, repair_owner, message: code });
    expect(
      unsettledIssues([issue('FACT_NOT_SHOWN', '$.payload.scenes[2].beats[28]'), issue('OPENING', '$.narrative_plan.on_screen[0]'),
        issue('PACING', ''), issue('TIMING_UNVERIFIED', '$.payload.scenes[0].beats[1]', 'timing')])
    ).toEqual(['FACT_NOT_SHOWN', 'OPENING']);
    expect(leftOut(run(ALL, { scriptIssues: [issue('X', 'beats[1]')] }), TEXT).important).toBe(true);
  });
  it('a script with no lines, or none that says where it comes from, says nothing', () => {
    expect(leavesOut(leftOut(run([]), TEXT))).toBe(false);
    expect(leavesOut(leftOut(run([{ text: 'a' }]), TEXT))).toBe(false);
  });
});
