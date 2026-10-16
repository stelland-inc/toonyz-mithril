import { describe, expect, it } from 'vitest';
import { deriveIdConversionStatus } from '../idConversionStatus';

const entity = (type: 'CHARACTER' | 'ITEM' | 'LOCATION') => ({ name: type, type, variants: [] });
const chunk = (status: 'pending' | 'completed') => ({ originalIndex: 0, originalText: '', translatedText: '', status });

describe('deriveIdConversionStatus', () => {
  it('is "none" without a document', () => {
    expect(deriveIdConversionStatus(null)).toEqual({ state: 'none', percent: null, characters: 0, locations: 0, items: 0 });
    expect(deriveIdConversionStatus(undefined).state).toBe('none');
  });

  it('is "none" when the document is only uploaded', () => {
    expect(deriveIdConversionStatus({ currentStep: 'upload', glossary: [], chunks: [] }).state).toBe('none');
  });

  it('is "running" with a percent from completed chunks', () => {
    const s = deriveIdConversionStatus({
      currentStep: 'processing',
      glossary: [entity('CHARACTER')],
      chunks: [chunk('completed'), chunk('pending'), chunk('pending'), chunk('completed')],
    });
    expect(s).toMatchObject({ state: 'running', percent: 50, characters: 1 });
  });

  it('is "running" with no percent while the glossary is being analysed', () => {
    expect(deriveIdConversionStatus({ currentStep: 'analysis', glossary: [], chunks: [] })).toMatchObject({ state: 'running', percent: null });
  });

  it('is "done" with entity counts by kind', () => {
    const s = deriveIdConversionStatus({
      currentStep: 'completed',
      glossary: [entity('CHARACTER'), entity('CHARACTER'), entity('LOCATION'), entity('ITEM')],
      chunks: [],
    });
    expect(s).toEqual({ state: 'done', percent: null, characters: 2, locations: 1, items: 1 });
  });
});
