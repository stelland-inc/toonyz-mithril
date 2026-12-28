import { describe, it, expect } from 'vitest';
import { nextPageIndex } from '../pageNumbers';

const pages = (...numbers: Array<number | undefined>) => numbers.map((pageIndex) => ({ pageIndex }));

describe('nextPageIndex', () => {
  it('starts at 0', () => {
    expect(nextPageIndex([])).toBe(0);
  });

  it('never takes a number in use after a page in the middle was deleted', () => {
    expect(nextPageIndex(pages(0, 2))).toBe(3); // the page count, 2, is still taken
  });

  it('reads the highest number in any order, and skips pages without one', () => {
    expect(nextPageIndex(pages(4, undefined, 1))).toBe(5);
  });
});
