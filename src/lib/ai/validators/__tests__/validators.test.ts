import { describe, it, expect } from 'vitest';
import { validateStoryboardOutput } from '../storyboard';
import { validateStorySplitterOutput } from '../storySplitter';
import { validateImageOutput } from '../image';
import { validateConvertChunkOutput, validateAnalyzeGlossaryOutput } from '../idConverter';
import { AIOutputError } from '@/lib/ai/errors';

// ---------------------------------------------------------------------------
// validateStoryboardOutput
// ---------------------------------------------------------------------------

describe('validateStoryboardOutput', () => {
  it('passes for a valid storyboard with one scene and one clip', () => {
    const valid = {
      scenes: [
        {
          sceneTitle: 'Opening Scene',
          clips: [
            {
              story: 'The hero walks into the room.',
              imagePrompt: 'A hero in a dimly lit room.',
              imagePromptA: 'Variant A prompt.',
              imagePromptB: 'Variant B prompt.',
              imagePromptC: 'Variant C prompt.',
              imagePromptD: 'Variant D prompt.',
              dialogue: '',
              dialogueEn: '',
              narration: '',
              narrationEn: '',
              sfx: '',
              sfxEn: '',
              bgm: '',
              bgmEn: '',
              length: '4',
              accumulatedTime: '4',
              backgroundPrompt: 'Dimly lit room interior.',
              backgroundId: '',
              backgroundIdA: '',
              backgroundIdB: '',
              backgroundIdC: '',
              backgroundIdD: '',
              characterInfo: '',
            },
          ],
        },
      ],
    };
    expect(() => validateStoryboardOutput(valid)).not.toThrow();
  });

  it('throws AIOutputError for wrong shape (not an object)', () => {
    expect(() => validateStoryboardOutput(null)).toThrow(AIOutputError);
    expect(() => validateStoryboardOutput('string')).toThrow(AIOutputError);
    expect(() => validateStoryboardOutput(42)).toThrow(AIOutputError);
  });

  it('throws AIOutputError for missing scenes field', () => {
    expect(() => validateStoryboardOutput({ voicePrompts: [] })).toThrow(AIOutputError);
  });

  it('throws AIOutputError for empty scenes array', () => {
    expect(() => validateStoryboardOutput({ scenes: [] })).toThrow(AIOutputError);
  });

  it('throws AIOutputError when a clip is missing imagePrompt', () => {
    const bad = {
      scenes: [
        {
          sceneTitle: 'Scene 1',
          clips: [
            {
              story: 'Hero walks.',
              // imagePrompt missing
            },
          ],
        },
      ],
    };
    expect(() => validateStoryboardOutput(bad)).toThrow(AIOutputError);
  });

  it('throws AIOutputError when clips array is empty', () => {
    const bad = {
      scenes: [
        {
          sceneTitle: 'Scene 1',
          clips: [],
        },
      ],
    };
    expect(() => validateStoryboardOutput(bad)).toThrow(AIOutputError);
  });

  it('sets the correct stage in the thrown error', () => {
    try {
      validateStoryboardOutput({ scenes: [] });
    } catch (e) {
      expect(e).toBeInstanceOf(AIOutputError);
      expect((e as AIOutputError).stage).toBe('storyboard');
    }
  });

  it('does not include rawOutput-like data in error.message', () => {
    try {
      validateStoryboardOutput({ scenes: [] });
    } catch (e) {
      expect(e).toBeInstanceOf(AIOutputError);
      // message is [stage] reason, not the raw output dump
      expect((e as AIOutputError).message).toMatch(/^\[storyboard\]/);
    }
  });
});

// ---------------------------------------------------------------------------
// validateStorySplitterOutput
// ---------------------------------------------------------------------------

describe('validateStorySplitterOutput', () => {
  it('passes for a valid output with one part and no cliffhangers', () => {
    const valid = {
      cliffhangerSentences: [],
      partAnalysis: [
        { cliffhangers: [] },
      ],
    };
    expect(() => validateStorySplitterOutput(valid)).not.toThrow();
  });

  it('passes for a valid output with cliffhanger entries', () => {
    const valid = {
      cliffhangerSentences: ['He opened the door.'],
      partAnalysis: [
        { cliffhangers: [{ sentence: 'He opened the door.', reason: 'Tension.' }] },
        { cliffhangers: [] },
      ],
    };
    expect(() => validateStorySplitterOutput(valid)).not.toThrow();
  });

  it('throws AIOutputError for null input', () => {
    expect(() => validateStorySplitterOutput(null)).toThrow(AIOutputError);
  });

  it('throws AIOutputError for missing partAnalysis field', () => {
    expect(() => validateStorySplitterOutput({})).toThrow(AIOutputError);
  });

  it('throws AIOutputError for empty partAnalysis array', () => {
    expect(() => validateStorySplitterOutput({ cliffhangerSentences: [], partAnalysis: [] })).toThrow(AIOutputError);
  });

  it('throws AIOutputError when a cliffhanger is missing sentence', () => {
    const bad = {
      cliffhangerSentences: [],
      partAnalysis: [{ cliffhangers: [{ reason: 'Tension.' }] }],
    };
    expect(() => validateStorySplitterOutput(bad)).toThrow(AIOutputError);
  });

  it('throws AIOutputError when a cliffhanger has empty sentence', () => {
    const bad = {
      cliffhangerSentences: [],
      partAnalysis: [{ cliffhangers: [{ sentence: '', reason: 'Tension.' }] }],
    };
    expect(() => validateStorySplitterOutput(bad)).toThrow(AIOutputError);
  });

  it('sets the correct stage in the thrown error', () => {
    try {
      validateStorySplitterOutput({ cliffhangerSentences: [], partAnalysis: [] });
    } catch (e) {
      expect(e).toBeInstanceOf(AIOutputError);
      expect((e as AIOutputError).stage).toBe('storySplitter');
    }
  });
});

// ---------------------------------------------------------------------------
// validateImageOutput
// ---------------------------------------------------------------------------

describe('validateImageOutput', () => {
  it('passes for a valid base64 image string', () => {
    const valid = { imageBase64: 'abc123' };
    expect(() => validateImageOutput(valid)).not.toThrow();
  });

  it('passes for a URL string', () => {
    const valid = { imageBase64: 'https://cdn.example.com/image.png' };
    expect(() => validateImageOutput(valid)).not.toThrow();
  });

  it('passes for a data: URI string', () => {
    const valid = { imageBase64: 'data:image/png;base64,iVBORw0KGgo=' };
    expect(() => validateImageOutput(valid)).not.toThrow();
  });

  it('throws AIOutputError for null input', () => {
    expect(() => validateImageOutput(null)).toThrow(AIOutputError);
  });

  it('throws AIOutputError for missing imageBase64', () => {
    expect(() => validateImageOutput({})).toThrow(AIOutputError);
  });

  it('throws AIOutputError for empty imageBase64', () => {
    expect(() => validateImageOutput({ imageBase64: '' })).toThrow(AIOutputError);
  });

  it('sets the correct stage in the thrown error', () => {
    try {
      validateImageOutput({});
    } catch (e) {
      expect(e).toBeInstanceOf(AIOutputError);
      expect((e as AIOutputError).stage).toBe('image');
    }
  });
});

// ---------------------------------------------------------------------------
// validateConvertChunkOutput
// ---------------------------------------------------------------------------

describe('validateConvertChunkOutput', () => {
  it('passes for valid chunk', () => {
    expect(() => validateConvertChunkOutput({ translatedText: 'hello' })).not.toThrow();
  });

  it('throws for empty string', () => {
    expect(() => validateConvertChunkOutput({ translatedText: '' })).toThrow(AIOutputError);
  });

  it('throws for missing field', () => {
    expect(() => validateConvertChunkOutput({})).toThrow(AIOutputError);
  });

  it('throws for null input', () => {
    expect(() => validateConvertChunkOutput(null)).toThrow(AIOutputError);
  });

  it('sets the correct stage in the thrown error', () => {
    try {
      validateConvertChunkOutput({});
    } catch (e) {
      expect(e).toBeInstanceOf(AIOutputError);
      expect((e as AIOutputError).stage).toBe('idConverter.convertChunk');
    }
  });
});

// ---------------------------------------------------------------------------
// validateAnalyzeGlossaryOutput
// ---------------------------------------------------------------------------

describe('validateAnalyzeGlossaryOutput', () => {
  it('passes for empty entities array', () => {
    expect(() => validateAnalyzeGlossaryOutput({ entities: [] })).not.toThrow();
  });

  it('passes for valid entity with variants', () => {
    const valid = {
      entities: [
        {
          name: 'Hero',
          type: 'CHARACTER',
          role: 'main',
          variants: [{ id: 'v1', description: 'Young hero', tags: [] }],
        },
      ],
    };
    expect(() => validateAnalyzeGlossaryOutput(valid)).not.toThrow();
  });

  it('throws for entity missing variants', () => {
    expect(() =>
      validateAnalyzeGlossaryOutput({
        entities: [{ name: 'Hero', type: 'CHARACTER', role: 'main', variants: [] }],
      })
    ).toThrow(AIOutputError);
  });

  it('throws for null input', () => {
    expect(() => validateAnalyzeGlossaryOutput(null)).toThrow(AIOutputError);
  });

  it('throws for missing entities field', () => {
    expect(() => validateAnalyzeGlossaryOutput({})).toThrow(AIOutputError);
  });

  it('sets the correct stage in the thrown error', () => {
    try {
      validateAnalyzeGlossaryOutput({ entities: [{ name: 'Hero', type: 'CHARACTER', role: 'main', variants: [] }] });
    } catch (e) {
      expect(e).toBeInstanceOf(AIOutputError);
      expect((e as AIOutputError).stage).toBe('idConverter.analyzeGlossary');
    }
  });
});

describe('validateAnalyzeGlossaryOutput gender fields (#968)', () => {
  const entity = (variant: Record<string, unknown>) => ({
    entities: [
      {
        name: '엘리사',
        type: 'CHARACTER',
        role: 'main',
        variants: [{ id: 'C_ELISA_PRESENT', description: '20세', ...variant }],
      },
    ],
  });

  it('accepts an old variant with no gender fields', () => {
    expect(() => validateAnalyzeGlossaryOutput(entity({}))).not.toThrow();
  });

  it('accepts gender and a verbatim quote', () => {
    expect(() =>
      validateAnalyzeGlossaryOutput(entity({ gender: 'female', genderEvidence: '그녀는' })),
    ).not.toThrow();
  });

  it('accepts unknown with an empty quote', () => {
    expect(() =>
      validateAnalyzeGlossaryOutput(entity({ gender: 'unknown', genderEvidence: '' })),
    ).not.toThrow();
  });

  it('rejects a gender outside the enum', () => {
    expect(() => validateAnalyzeGlossaryOutput(entity({ gender: 'other' }))).toThrow(AIOutputError);
  });
});
