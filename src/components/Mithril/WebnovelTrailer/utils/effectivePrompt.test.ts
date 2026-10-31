import { describe, it, expect } from 'vitest';
import type { DirectionAnalysis } from '../../services/firestore/types';
import type { WebnovelTrailerFrame } from '../types';
import { getEffectivePromptSource, getEffectivePromptValue } from './effectivePrompt';
import { applyMapping, autoDetectMapping, parseCSV } from './csvHelpers';

const da = (over: Partial<DirectionAnalysis> = {}): DirectionAnalysis => ({
  archetypeCategory: 'general',
  sceneArchetype: 'atmosphere',
  styleMood: 'moody',
  dynamicDescriptionA: 'walks A',
  dynamicDescriptionB: 'walks B',
  dynamicDescriptionC: 'walks C',
  dynamicDescriptionD: 'walks D',
  staticDescription: 'a rainy street',
  lightingNotes: '',
  negativeConstraints: '',
  ...over,
});

const frame = (over: Partial<WebnovelTrailerFrame> = {}) => ({ veoPrompt: 'veo text', ...over }) as WebnovelTrailerFrame;

describe('getEffectivePromptSource (#987)', () => {
  it('reads stored videoPrompts and reports version, job id and format', () => {
    const f = frame({
      directionAnalysis: da({
        videoPrompts: { format: 'beat', A: 'stored A', B: 'stored B', C: 'stored C', D: 'stored D' },
        videoPromptVersion: 'v7',
        jobId: 'job-1',
      }),
    });
    expect(getEffectivePromptSource(f, 'seedance', 'B')).toEqual({
      text: 'stored B',
      source: { kind: 'direction_analysis', format: 'beat', daPromptVersion: 'v7', daJobId: 'job-1' },
    });
  });

  it('passes a stored multi_shot doc through as sent text and format (#988)', () => {
    const f = frame({
      directionAnalysis: da({
        videoPrompts: { format: 'multi_shot', A: 'Shot 1: a', B: 'Shot 1: b', C: 'Shot 1: c', D: 'Shot 1: d' },
        videoPromptVersion: 'v7',
        jobId: 'job-2',
      }),
    });
    expect(getEffectivePromptSource(f, 'seedance', 'A')).toEqual({
      text: 'Shot 1: a',
      source: { kind: 'direction_analysis', format: 'multi_shot', daPromptVersion: 'v7', daJobId: 'job-2' },
    });
  });

  it('shows empty for a doc without videoPrompts, with no format or version', () => {
    const { text, source } = getEffectivePromptSource(frame({ directionAnalysis: da() }), 'seedance', 'A');
    expect(text).toBe('');
    expect(source).toEqual({ kind: 'direction_analysis', format: undefined, daPromptVersion: null, daJobId: null });
  });

  it('an override wins, with its recorded origin', () => {
    const f = frame({ videoPromptA: 'typed', videoPromptOriginA: 'manual', directionAnalysis: da() });
    expect(getEffectivePromptSource(f, 'seedance', 'A')).toEqual({
      text: 'typed',
      source: { kind: 'manual', translatedFromKo: false },
    });
  });

  it('an override with no origin is override_unknown', () => {
    const f = frame({ videoPromptC: 'old edit' });
    expect(getEffectivePromptSource(f, 'seedance', 'C').source.kind).toBe('override_unknown');
  });

  it('flags an edit committed in Korean', () => {
    const f = frame({ videoPromptA: 'typed', videoPromptOriginA: 'manual', promptSourceKo: { videoPromptA: 'ko text' } });
    expect(getEffectivePromptSource(f, 'seedance', 'A').source.translatedFromKo).toBe(true);
  });

  it('uses the provider field, then veoPrompt, when there is no analysis', () => {
    expect(getEffectivePromptSource(frame({ soraPrompt: 'sora text' }), 'sora', 'A')).toEqual({
      text: 'sora text',
      source: { kind: 'provider_field' },
    });
    expect(getEffectivePromptSource(frame(), 'sora', 'A')).toEqual({
      text: 'veo text',
      source: { kind: 'storyboard_fallback' },
    });
  });

  it('getEffectivePromptValue returns the same text', () => {
    const f = frame({ directionAnalysis: da({ videoPrompts: { format: 'legacy', A: 'x', B: 'y', C: 'z', D: 'w' } }) });
    expect(getEffectivePromptValue(f, 'seedance', 'D')).toBe('w');
  });
});

describe('CSV import origin (#987)', () => {
  it('marks imported variant prompts as csv', () => {
    const rows = parseCSV('Frame,Video Prompt A,Video Prompt B\n1-1,hello A,\n');
    const mapping = autoDetectMapping(rows[0]);
    const [first] = applyMapping(rows[0], rows.slice(1), mapping);
    expect(first.videoPromptA).toBe('hello A');
    expect(first.videoPromptOriginA).toBe('csv');
    expect(first.videoPromptOriginB).toBeUndefined();
  });
});
