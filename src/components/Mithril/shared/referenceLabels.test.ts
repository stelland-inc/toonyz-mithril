import { describe, it, expect } from 'vitest';
import { referenceLabel, labelReferenceUrls } from './referenceLabels';

describe('referenceLabel', () => {
  it('names characters and items from their tokens', () => {
    expect(referenceLabel('c1', 'C_설용호_ADULT_BEFORE_REGRESSION')).toBe('Character: 설용호');
    expect(referenceLabel('i1', 'I_진홍빛_바위_심장')).toBe('Item: 진홍빛 바위 심장');
    expect(referenceLabel('c2', '한세훈')).toBe('Character: 한세훈');
  });
});

describe('labelReferenceUrls', () => {
  it('labels each url in order, falling back for unknown images', () => {
    const labels = labelReferenceUrls(
      ['https://x/a.png', 'https://x/bg.png', 'https://x/other.png'],
      {
        assets: [{ id: 'c1', name: 'C_설용호_PRESENT', imageUrl: 'https://x/a.png' }],
        backgrounds: [{ name: 'Temple', angles: [{ imageRef: 'https://x/bg.png' }] }],
      },
    );
    expect(labels).toEqual(['Character: 설용호', 'Background: Temple', 'Previous frame or character reference of the same story']);
  });
});
