import { describe, expect, it } from 'vitest';
import { checkAgainstReading, episodeText, inStoryOrder, markChecked, matchPanels, mergeRoster, needsCheck, panelsOfRun, type ComicPanel, type RosterEntry } from '../comicText';

const roster: RosterEntry[] = [
  { id: 'C1', name: '민준', description: '', referencePageId: 'p', referenceBox: [0, 0, 1, 1] },
  { id: 'C2', name: '수아', description: '', referencePageId: 'p', referenceBox: [0, 0, 1, 1] },
];
const panel = (fields: Partial<ComicPanel>): ComicPanel => ({
  box: [0, 0, 100, 100], characterIds: [], action: '', lines: [], edited: false, leftOut: false, ...fields,
});

describe('episodeText (R11)', () => {
  const panels = [
    panel({ action: '민준이 문을 열고\n수아를 바라본다.', lines: [
      { kind: 'speech', speakerId: 'C1', text: '어디 "가"?', check: false },
      { kind: 'speech', speakerName: '행인', text: '잠깐\n바람 좀.', check: false },
      { kind: 'sfx', text: '쾅', check: false },
    ] }),
    panel({}),
    panel({ action: '광고', leftOut: true }),
    panel({ lines: [{ kind: 'thought', speakerId: 'C2', text: '들켰나.', check: false }, { kind: 'narration', text: '그날 밤.', check: false }] }),
  ];

  it('writes one paragraph per panel used, under both ways of cutting', () => {
    const { text, used } = episodeText(panels, roster, 'ko');
    expect(text).toBe(
      `민준이 문을 열고 수아를 바라본다. 민준: "어디 '가'?" 행인: "잠깐 바람 좀."\n\n수아(생각): "들켰나." 내레이션: "그날 밤."`,
    );
    expect(used).toEqual([panels[0], panels[3]]);
    expect(text.split(/\n\s*\n/)).toHaveLength(2);
    expect(text.split('\n').filter((line) => line.trim())).toHaveLength(2);
  });

  it('uses the English labels', () => {
    expect(episodeText([panels[3]], roster, 'en').text).toBe('수아 (thinking): "들켰나." Narration: "그날 밤."');
  });
});

describe('checkAgainstReading (D7)', () => {
  const reading = 'VISUAL: [MS] A man\nDIALOGUE: Man with scar: 어디\n가?\nNARRATION: 그날 밤.\nSFX: 쾅';

  it('passes lines that keep the words, ignoring spaces and line breaks', () => {
    const result = checkAgainstReading([{ kind: 'speech', speakerId: 'C1', text: '어디 가?' }, { kind: 'narration', text: '그날 밤.' }], reading);
    expect(result).toEqual({ lines: [expect.objectContaining({ check: false }), expect.objectContaining({ check: false })], missedWords: false });
  });

  it('marks changed words, a missing speaker, an unreadable line and words no line holds', () => {
    const result = checkAgainstReading(
      [{ kind: 'speech', speakerId: 'C1', text: '어디 갔어?' }, { kind: 'thought', text: '어디 가?' }, { kind: 'narration', text: '[UNREADABLE]' }],
      reading,
    );
    expect(result.lines.map((l) => l.check)).toEqual([true, true, true]);
    expect(result.missedWords).toBe(true);
  });
});

describe('checkAgainstReading: repeated and contained lines', () => {
  const missed = (texts: string[], reading: string) =>
    checkAgainstReading(texts.map((text) => ({ kind: 'speech', speakerId: 'C1', text })), reading).missedWords;

  it('finds a repeated line that came back once', () => {
    const reading = 'DIALOGUE: A: No\nDIALOGUE: B: No';
    expect(missed(['No'], reading)).toBe(true);
    expect(missed(['No', 'No'], reading)).toBe(false);
  });

  it('passes a short line that is also part of a longer one', () => {
    expect(missed(['No', 'No way'], 'DIALOGUE: A: No way\nDIALOGUE: B: No')).toBe(false);
  });
});

describe('matchPanels and mergeRoster', () => {
  const edited = panel({ box: [0, 0, 100, 100], edited: true, lines: [{ kind: 'narration', text: 'a', check: false }] });

  it('keeps a checked text on its box when a panel is added before it', () => {
    expect(matchPanels([edited], [[200, 0, 300, 100], [0, 0, 100, 100]])).toEqual([undefined, edited]);
  });

  it('moves an edited text to a changed box and marks it; an unedited one is read again', () => {
    const [moved] = matchPanels([edited], [[0, 0, 110, 100]]);
    expect(moved).toMatchObject({ box: [0, 0, 110, 100], lines: [{ text: 'a', check: true }] });
    expect(matchPanels([panel({})], [[0, 0, 110, 100]])).toEqual([undefined]);
    // A panel with only an action has no line to mark.
    const [silent] = matchPanels([panel({ edited: true, action: 'a' })], [[0, 0, 110, 100]]);
    expect(needsCheck(silent!)).toBe(true);
    expect(needsCheck(markChecked(silent!))).toBe(false);
  });

  it('adds only new people and never renames anyone', () => {
    const merged = mergeRoster(roster, [{ ...roster[0], name: 'Minjun' }, { ...roster[0], id: 'C3', name: '지호' }]);
    expect(merged.map((r) => r.name)).toEqual(['민준', '수아', '지호']);
  });
});

describe('checking (#1209 D7, D17)', () => {
  it('counts a used panel until a person has looked, but keeps a missing speaker', () => {
    const odd = panel({ missedWords: true, lines: [{ kind: 'speech', text: 'hi', check: true }] });
    expect(needsCheck(odd)).toBe(true);
    expect(needsCheck({ ...odd, leftOut: true })).toBe(false);
    expect(needsCheck(markChecked(odd))).toBe(true);
    expect(needsCheck(markChecked({ ...odd, lines: [{ kind: 'narration', text: 'hi', check: true }] }))).toBe(false);
  });

  it('shows a run its panels only when the counts agree and the page exists', () => {
    const source = { panels: [{ pageId: 'p', pageImageUrl: '', box: [], characterIds: [], sfx: [] }], roster: [], partDigests: ['d'] };
    expect(panelsOfRun([source], 'd', 1, new Set(['p']))).toEqual(source.panels);
    expect(panelsOfRun([source], 'd', 1, new Set())).toEqual([null]);
    expect(panelsOfRun([source], 'd', 2, new Set(['p']))).toBeNull();
  });
});

it("orders used episodes as Story setup's files, then the unused ones (D15)", () => {
  const episodes = [{ id: 'new' }, { id: '1', chapterId: 'a' }, { id: '2', chapterId: 'b' }];
  expect(inStoryOrder(episodes, ['b', 'a']).map((e) => e.id)).toEqual(['2', '1', 'new']);
});
