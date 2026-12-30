import { describe, expect, it } from 'vitest';

import { isHeadingLine } from '../../IdConverter/storyText';
import { hasGenderCue } from '@/lib/ai/sourceGender';

import { DEFAULT_BRIEF_FORM, DEFAULT_STYLE_EN, briefStyle, buildBrief } from './brief';
import { withoutIds } from './directionReading';
import { hiddenFaces } from './hiddenFace';

/** The page's readers give an English script the answer they give the Korean one. */
describe('a hidden face', () => {
  const NAMES: Record<string, string> = { A: '백은호', B: '나린', C: 'Arthur Pendragon', D: 'Mira', E: 'Old Man Cole' };
  const who = (text: string, actors: string[]) => [
    ...hiddenFaces(
      [{ scene_id: 'S', location_ref: '', time_context: '', purpose: '', beats: [{ beat_id: 'B', kind: 'action', delivery: 'visual', text, actor_refs: actors, source_refs: [] }] }],
      (id) => NAMES[id]
    ).keys(),
  ];
  it.each([
    ['Young 나린 and young 백은호, whose face is hidden by the backlight, smile at each other.', ['A', 'B'], ['A']],
    ['Young 백은호, his face lost in shadow, looks at 나린.', ['A', 'B'], ['A']],
    ["은호's face cannot be seen against the light.", ['A', 'B'], ['A']],
    ['Mr. Cole turns, but we never see his face.', ['E'], ['E']],
    ["Arthur's face stays in shadow while Mira speaks.", ['C', 'D'], ['C']],
    ["Mira watches. Arthur's face isn't visible.", ['C', 'D'], ['C']],
    ["The man's face is never shown.", ['C'], ['C']],
  ])('%s', (text, actors, expected) => expect(who(text, actors)).toEqual(expected));

  it.each([
    ['Mira hides her face in her hands.', ['D']],
    ['Mira covers her face and cries.', ['D']],
    ['Her face falls.', ['D']],
    ['They stand face to face in shadow.', ['C', 'D']],
    ['The clock face is hidden behind the curtain.', ['D', 'C']],
    ['His face is in full light.', ['C']],
    ['A miracle: the face is hidden.', ['C', 'D']],
  ])('nobody: %s', (text, actors) => expect(who(text, actors)).toEqual([]));
});

describe('a heading of the story', () => {
  it.each(['Part One', 'Chapter Twelve: The Girl Who Dreamed of the Four Gods', 'Act III', 'Interlude', 'Guardian of the Four Gods, Episode 12', "The King's Road Chapter 3", 'Chapter 2', '1화'])('%s', (line) =>
    expect(isHeadingLine(line)).toBe(true)
  );
  it.each(['Part one of me wanted to stay', 'Book it', 'see chapter 3', 'Act now', 'Scene by scene she remembered', "Don't go", 'I'])('not: %s', (line) =>
    expect(isHeadingLine(line)).toBe(false)
  );
});

describe('a gender the text states', () => {
  it.each([
    ['She lifted her head', 'female', true],
    ['Mr. Cole sat down', 'male', true],
    ['he looked at her', 'male', false],
    ['I miss you', 'female', false],
    ['Detective Cole sat down', 'male', false],
    ['그녀는 고개를 들었다', 'female', true],
  ])('%s as %s', (quote, gender, kept) => expect(hasGenderCue(quote, gender)).toBe(kept));
});

describe('the brief', () => {
  const anime = 'Soft painted anime';
  it('asks for the language the story is spoken in', () => {
    expect(buildBrief(DEFAULT_BRIEF_FORM, { story: 'Mira opened the door. "Who is it?"', language: 'en' })).toMatchObject({ dialogue_language: 'en', style: DEFAULT_STYLE_EN });
    expect(buildBrief(DEFAULT_BRIEF_FORM, { story: '나린이 문을 열었다. "누구세요?"', language: 'en' })).toMatchObject({ dialogue_language: 'ko', style: DEFAULT_STYLE_EN });
    expect(buildBrief(DEFAULT_BRIEF_FORM, { story: '나린이 문을 열었다. "누구세요?"' })).toEqual(buildBrief(DEFAULT_BRIEF_FORM));
  });
  it("keeps the app's own style below the project's, in both languages", () => {
    expect(briefStyle({ ...DEFAULT_BRIEF_FORM, style: DEFAULT_STYLE_EN }, anime, 'en')).toBe(anime);
    expect(briefStyle({ ...DEFAULT_BRIEF_FORM, style: 'Ink wash' }, anime, 'en')).toBe('Ink wash');
    expect(briefStyle(DEFAULT_BRIEF_FORM, '')).toBe(DEFAULT_BRIEF_FORM.style);
  });
});

it("drops the ids an English sentence joins with 'and'", () => {
  expect(withoutIds('The look is missed (S02_B04 and S02_B05).')).toBe('The look is missed.');
  expect(withoutIds('The look is missed (S02_B04, S02_B05, and S02_B06).')).toBe('The look is missed.');
  expect(withoutIds('시선이 빠졌다 (S02_B04와 S02_B05).')).toBe('시선이 빠졌다.');
});
