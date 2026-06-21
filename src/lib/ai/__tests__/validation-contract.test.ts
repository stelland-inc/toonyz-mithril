/**
 * Contract test: direct routes return HTTP 422 with { error: 'validation_error' }
 * when the AI model returns a malformed response.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { invokeRoute } from '../../../test/route-helpers';

// ---------------------------------------------------------------------------
// Mock callGeminiText so the route never hits the real API
// ---------------------------------------------------------------------------
vi.mock('@/lib/ai/gemini', () => ({
  callGeminiText: vi.fn(),
  callGeminiImage: vi.fn(),
  isRetryableGeminiError: vi.fn().mockReturnValue(false),
  normalizeGeminiError: vi.fn((e: unknown) => String(e)),
}));

import { callGeminiText } from '@/lib/ai/gemini';

// Import the route handler AFTER mocks are registered
import { POST } from '@/app/api/id-converter/analyze-entity/route';

// ---------------------------------------------------------------------------
// Helper: build a fake Gemini text response
// ---------------------------------------------------------------------------
function fakeGeminiResponse(text: string) {
  return {
    text,
    candidates: [],
    usageMetadata: { promptTokenCount: 10, candidatesTokenCount: 5 },
  };
}

beforeEach(() => {
  vi.clearAllMocks();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe('analyze-entity — validation contract', () => {
  it('returns 422 validation_error when AI returns a malformed entity shape', async () => {
    // The model returns JSON that is missing the required `variants` field,
    // which should trip the validateAnalyzeEntityOutput validator.
    const malformedOutput = JSON.stringify({
      entity: {
        name: 'Hero',
        type: 'CHARACTER',
        role: 'main',
        // variants is missing — required field
      },
    });

    vi.mocked(callGeminiText).mockResolvedValue(fakeGeminiResponse(malformedOutput) as never);

    const result = await invokeRoute(POST, 'POST', {
      text: 'Once upon a time there was a hero.',
      entityName: 'Hero',
      apiKey: 'test-api-key',
    });

    expect(result.status).toBe(422);
    const body = await result.json() as Record<string, unknown>;
    expect(body.error).toBe('validation_error');
    expect(typeof body.stage).toBe('string');
    expect(typeof body.reason).toBe('string');
    // rawOutput must NOT appear in the HTTP response
    expect(body.rawOutput).toBeUndefined();
  });

  it('returns 422 validation_error when AI returns a completely wrong shape', async () => {
    // entity: null is actually valid (entity not found) — the validator accepts null.
    // Use an entity with an empty name instead, which fails min(1).
    const badOutput2 = JSON.stringify({
      entity: {
        name: '',        // empty name — fails min(1)
        type: 'CHARACTER',
        role: 'main',
        variants: [{ id: 'C_HERO', description: '주인공' }],
      },
    });

    vi.mocked(callGeminiText).mockResolvedValue(fakeGeminiResponse(badOutput2) as never);

    const result = await invokeRoute(POST, 'POST', {
      text: 'A story without a clear entity.',
      entityName: 'Hero',
      apiKey: 'test-api-key',
    });

    expect(result.status).toBe(422);
    const body = await result.json() as Record<string, unknown>;
    expect(body.error).toBe('validation_error');
    expect(body.rawOutput).toBeUndefined();
  });

  it('returns 200 when AI returns a well-formed entity', async () => {
    const validOutput = JSON.stringify({
      entity: {
        name: 'Hero',
        type: 'CHARACTER',
        role: 'main',
        variants: [
          { id: 'C_HERO_PRESENT', description: '현재의 주인공', tags: ['protagonist'] },
        ],
      },
    });

    vi.mocked(callGeminiText).mockResolvedValue(fakeGeminiResponse(validOutput) as never);

    const result = await invokeRoute(POST, 'POST', {
      text: 'A story about a hero named Hero who saves the day.',
      entityName: 'Hero',
      apiKey: 'test-api-key',
    });

    expect(result.status).toBe(200);
    const body = await result.json() as Record<string, unknown>;
    expect(body.entity).toBeDefined();
  });
});
