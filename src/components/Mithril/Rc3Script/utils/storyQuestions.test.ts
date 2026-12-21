import { describe, expect, it } from 'vitest';
import { DEFAULT_BRIEF_FORM, readSavedBrief, savedBriefDiffers, savedBriefOf, buildBrief, type Rc3BriefForm } from './brief';
import type { DurationAdviceView } from './durationAdvice';
import { innerVoice, sourceParagraphs, speechSeconds, spokenLines, tellsStory, thoughtLines } from './storySource';
import { answerQuestion, openQuestions } from './storyQuestions';

const THOUGHTS = [
  '“Are you coming?” she asked.',
  '‘He has no idea what he is asking of me.’',
  'She put the cup down.',
  '‘If I say yes now, there is no way back.’',
  '‘So this is how it ends, over cold coffee.’',
].join('\n');
const KOREAN = ['“같이 갈래?”', '‘이 사람은 정말 아무것도 모르는구나.‘', '문이 닫혔다.', '’설마 오늘도 늦는 건 아니겠지?’', '‘에라, 모르겠다. 그냥 가자!'].join('\n');
const TALK = Array.from({ length: 20 }, () => '“one two three four five six seven eight nine ten eleven twelve thirteen”').join('\n');

const form = (extra: Partial<Rc3BriefForm> = {}): Rc3BriefForm => ({ ...DEFAULT_BRIEF_FORM, ...extra });
const ask = (text: string, extra: Partial<Rc3BriefForm> = {}, advice: DurationAdviceView | null = null, narrationAvailable = true) =>
  openQuestions({ text, form: form(extra), narrationAvailable, advice });
const advice = (targetSec: number, recommendedSec: number | null): DurationAdviceView => ({
  targetSec,
  advice: recommendedSec === null ? null : { suggestedLowSec: recommendedSec - 6, suggestedHighSec: recommendedSec + 6, recommendedSec, targetSec, needSec: recommendedSec, reasons: [], basis: 'estimate', confidence: 'medium' },
  show: recommendedSec !== null,
  decision: null,
});

describe('reading the story', () => {
  it('numbers paragraphs as the backend does', () => {
    expect(sourceParagraphs('A\r\n\n  B  \nC').map((p) => [p.id, p.text])).toEqual([['P0001', 'A'], ['P0002', 'B'], ['P0003', 'C']]);
    expect(sourceParagraphs('A\nB\n\nC', 'blank').map((p) => p.text)).toEqual(['A\nB', 'C']);
  });
  it('tells a title, a divider and a "to be continued" from the story', () => {
    expect(['Chapter 1', '1. The door', '*', '(to be continued)', '(계속)'].some(tellsStory)).toBe(false);
    expect(['She left.', '“Wait!”', '그가 웃었다...'].every(tellsStory)).toBe(true);
  });
  it('reads speech whichever mark closes it, and no thought as speech', () => {
    expect(spokenLines('“Hello there“ she said. "And you?"')).toEqual(['Hello there', 'And you?']);
    expect(spokenLines('‘Not said aloud.’ “!!!”')).toEqual([]);
  });
  it('finds lines of thought, with mismatched marks, and not a quoted word', () => {
    expect(thoughtLines(KOREAN)).toHaveLength(3);
    expect(thoughtLines('“Hi.”\n‘자각몽’이라고 부른다.')).toEqual([]);
  });
  it('a story whose speech is in single marks has no thoughts', () => {
    expect(innerVoice("'Are you coming?'\n'Not today, I am afraid.'\n'Then tomorrow it is.'").told).toBe(false);
  });
  it('hears a story told as "I", in both languages, and not one with "I" only in its speech', () => {
    expect(innerVoice('I ran to the gate. It was shut. My hands shook. '.repeat(5)).told).toBe(true);
    expect(innerVoice('나는 문을 열었다. 아무도 없었다. 내가 늦은 것이다. '.repeat(5)).told).toBe(true);
    expect(innerVoice('He ran. “I am late, I know,” he said. '.repeat(20)).told).toBe(false);
    expect(innerVoice('그는 달렸다. “내가 늦었어.” 하늘이 맑았다. '.repeat(20)).told).toBe(false);
  });
  it('counts the time the spoken lines take', () => {
    expect(speechSeconds('“가나다라마바사아자차카”')).toBe(2); // 11 syllables at 5.5 a second, and a breath
    expect(speechSeconds('Nobody speaks here.')).toBe(0);
    const word = 'one two three four five six seven eight nine ten eleven twelve thirteen';
    expect(speechSeconds(`“${word}\n${word}\n${word}“\nHe left.`)).toBe(15); // one speech over three lines
    expect(speechSeconds(`“${word}\n\nHe left.\n“${word}”`)).toBe(5); // a forgotten mark takes nothing else with it
  });
});

describe('what is asked before a script', () => {
  it('narration, when the story is told in thoughts and narration is off but can be had', () => {
    expect(ask(THOUGHTS)).toEqual([{ kind: 'narration', count: 3, example: 'He has no idea what he is asking of me.' }]);
    expect(ask(THOUGHTS, { allowVoiceover: true })).toEqual([]);
    expect(ask(THOUGHTS, {}, null, false)).toEqual([]);
    expect(ask('“Hi.”\nShe left.')).toEqual([]);
    expect(ask('')).toEqual([]);
  });
  it('a length clearly shorter than the lines alone take', () => {
    const [q] = ask(TALK);
    expect(q).toMatchObject({ kind: 'length', targetSec: 60, advisedSec: 110, basis: { from: 'speech', sec: 108 } });
    expect(ask(TALK, { targetDurationSec: 100 })).toEqual([]); // within the tolerance
    expect(ask(TALK, { purpose: 'trailer' })).toEqual([]);
  });
  it('never advises more than the longest video', () => {
    expect(ask(Array(5).fill(TALK).join('\n'))[0]).toMatchObject({ advisedSec: 180 });
    expect(ask(Array(5).fill(TALK).join('\n'), { targetDurationSec: 180 })).toEqual([]);
  });
  it('a script already written from this story knows better than its raw lines', () => {
    expect(ask(TALK, {}, advice(60, 92))[0]).toMatchObject({ advisedSec: 92, basis: { from: 'script', lowSec: 86, highSec: 98 } });
    expect(ask(TALK, {}, advice(60, null))).toEqual([]);
    expect(ask(TALK, { targetDurationSec: 30 }, advice(60, null))).toHaveLength(1);
  });
});

describe('answers', () => {
  it('yes changes the setting, no keeps it, and neither is asked again', () => {
    const [q] = ask(THOUGHTS);
    const yes = answerQuestion(form(), THOUGHTS, q, true);
    const no = answerQuestion(form(), THOUGHTS, q, false);
    expect([yes.allowVoiceover, no.allowVoiceover]).toEqual([true, undefined]);
    expect(openQuestions({ text: THOUGHTS, form: no, narrationAvailable: true })).toEqual([]);
    expect(openQuestions({ text: `${THOUGHTS}\nAnother day.`, form: no, narrationAvailable: true })).toHaveLength(1); // another story
  });
  it('a kept length holds for longer ones, and a shorter one is asked again', () => {
    const [q] = ask(TALK);
    expect(answerQuestion(form(), TALK, q, true).targetDurationSec).toBe(110);
    const kept = answerQuestion(form(), TALK, q, false);
    const open = (sec: number) => openQuestions({ text: TALK, form: { ...kept, targetDurationSec: sec }, narrationAvailable: true });
    expect([open(60).length, open(75).length, open(30).length]).toEqual([0, 0, 1]);
  });
  it('are saved with the settings, read back, and never sent to the writer', () => {
    const answered = answerQuestion(form(), THOUGHTS, ask(THOUGHTS)[0], false);
    expect(readSavedBrief(savedBriefOf(answered))?.storyAnswers).toEqual(answered.storyAnswers);
    expect('storyAnswers' in savedBriefOf(form())).toBe(false);
    expect(savedBriefDiffers(savedBriefOf(form()), savedBriefOf(answered))).toBe(false);
    expect(JSON.stringify(buildBrief(answered))).toBe(JSON.stringify(buildBrief(form())));
  });
});
