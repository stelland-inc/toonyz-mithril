import { describe, expect, it } from 'vitest';
import { projectOutputLanguage, readsAsEnglish, readsAsKorean } from './outputLanguage';

describe('projectOutputLanguage', () => {
  it.each([
    [undefined, 'ko'],
    [null, 'ko'],
    [{}, 'ko'],
    [{ outputLanguage: 'ko' }, 'ko'],
    [{ outputLanguage: 'fr' }, 'ko'],
    [{ outputLanguage: 'en' }, 'en'],
  ])('%j -> %s', (project, expected) => {
    expect(projectOutputLanguage(project)).toBe(expected);
  });
});

describe('readsAsEnglish', () => {
  it.each([
    ['She opened the door. "Who is there?"', true],
    ['그녀는 문을 열었다. "누구세요?"', false],
    ['', false],
    ['1234 ... !?', false],
    [`${'a'.repeat(90)}${'가'.repeat(10)}`, true],
    [`${'a'.repeat(89)}${'가'.repeat(11)}`, false],
    [`${'a'.repeat(20_000)}${'가'.repeat(20_000)}`, true],
  ])('%s -> %s', (text, expected) => {
    expect(readsAsEnglish(text)).toBe(expected);
  });
});

describe('readsAsKorean (#1148 D3)', () => {
  it.each([
    ['그녀는 문을 열었다. "누구세요?"', true],
    ['엘리사는 Magic Tower의 문을 조용히 열고 안으로 들어갔다.', true],
    ['She opened the door. "누구세요?"', false],
    ['', false],
    ['1234 ... !?', false],
    [`${'가'.repeat(51)}${'a'.repeat(49)}`, true],
    [`${'가'.repeat(50)}${'a'.repeat(50)}`, false],
  ])('%s -> %s', (text, expected) => {
    expect(readsAsKorean(text)).toBe(expected);
  });
});
