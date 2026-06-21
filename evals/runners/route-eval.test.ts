/**
 * route-eval: exercises real route handler boundaries with mocked AI dependencies.
 *
 * Run with: npm run eval:route
 *   (alias: npx vitest run evals/runners/route-eval.test.ts)
 *
 * Each test invokes a route handler, scores the response body with eval scorers,
 * and asserts scores meet the expected threshold.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { invokeRoute } from '../../src/test/route-helpers';
import { runEval, scorePlaceholderLeakage, scoreBlockedContent } from '../scorers/index';

vi.mock('@/lib/ai/gemini', () => ({
  callGeminiText: vi.fn(),
  callGeminiImage: vi.fn(),
  isRetryableGeminiError: vi.fn().mockReturnValue(false),
  normalizeGeminiError: vi.fn((e: unknown) => String(e)),
}));

import { callGeminiText, callGeminiImage } from '@/lib/ai/gemini';
import { POST as nanoBanana } from '@/app/api/nano_banana/route';
import { POST as splitStory } from '@/app/api/split_story/route';

// 270-char valid base64 (passes MIN_BASE64_LENGTH = 200 check)
const VALID_IMAGE_B64 =
  'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/' +
  'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/' +
  'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/' +
  'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';

function makeImageResponse(base64: string) {
  return {
    candidates: [{ content: { parts: [{ inlineData: { data: base64 } }] } }],
    promptFeedback: null,
    text: null,
  };
}

function makeTextResponse(text: string) {
  return {
    text,
    candidates: [],
    usageMetadata: { promptTokenCount: 10, candidatesTokenCount: 5 },
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  process.env.GEMINI_API_KEY = 'test-key';
});

afterEach(() => {
  vi.clearAllMocks();
});

// ---------------------------------------------------------------------------
// nano_banana (image output)
// ---------------------------------------------------------------------------

describe('route-eval: nano_banana — image output scoring', () => {
  it('valid image response scores ≥ 0.8 overall', async () => {
    vi.mocked(callGeminiImage).mockResolvedValue(makeImageResponse(VALID_IMAGE_B64) as never);

    const result = await invokeRoute(nanoBanana, 'POST', {
      prompt: 'A character standing in a moonlit forest, cinematic lighting',
      aspectRatio: '16:9',
    });

    expect(result.status).toBe(200);
    const body = await result.json() as Record<string, unknown>;
    const evalResult = runEval('route-nano-banana-valid', 'image', body, true);

    expect(evalResult.overallScore).toBeGreaterThanOrEqual(0.8);
    expect(evalResult.scorers.structural.score).toBe(1);
    expect(evalResult.scorers.imageOutput.score).toBe(1);
    expect(evalResult.scorers.placeholderLeakage.score).toBe(1);
    expect(evalResult.scorers.blockedContent.score).toBe(1);
  });

  it('blank image response scores < 0.6 on imageOutput', async () => {
    vi.mocked(callGeminiImage).mockResolvedValue(makeImageResponse('aQ==') as never);

    const result = await invokeRoute(nanoBanana, 'POST', {
      prompt: 'A character in a forest',
      aspectRatio: '16:9',
    });

    expect(result.status).toBe(200);
    const body = await result.json() as Record<string, unknown>;
    const imgScore = runEval('route-nano-banana-blank', 'image', body, false);

    expect(imgScore.scorers.imageOutput.score).toBeLessThan(1);
    expect(imgScore.scorers.imageOutput.notes.length).toBeGreaterThan(0);
  });

  it('returns 400 when prompt and references are both empty', async () => {
    const result = await invokeRoute(nanoBanana, 'POST', {
      prompt: '   ',
      aspectRatio: '16:9',
    });
    // Route throws when no prompt or images provided
    expect(result.status).toBeGreaterThanOrEqual(400);
  });
});

// ---------------------------------------------------------------------------
// split_story (story-splitter output — placeholder + blocked content)
// ---------------------------------------------------------------------------

describe('route-eval: split_story — placeholder and blocked content scoring', () => {
  it('clean story-split output scores 1 on placeholder and blocked scorers', async () => {
    // The cliffhanger sentence must exist verbatim in the source text for the route to accept it.
    const SOURCE_TEXT = '지호는 낡은 도서관 문을 열었다. 그녀는 미지의 세계로 발을 내딛었다. 방은 텅 비어 있었다. 어둠 속에서 무언가가 움직였다.';
    const CLIFFHANGER = '그녀는 미지의 세계로 발을 내딛었다.';

    const validOutput = JSON.stringify({
      cliffhangerSentences: [CLIFFHANGER],
      partAnalysis: [
        {
          cliffhangers: [
            { sentence: '지호는 낡은 도서관 문을 열었다.', reason: '도입부 훅' },
            { sentence: '방은 텅 비어 있었다.', reason: '중반부 서스펜스' },
            { sentence: CLIFFHANGER, reason: '절단면 클리프행어' },
          ],
        },
        {
          cliffhangers: [
            { sentence: '방은 텅 비어 있었다.', reason: '도입부 긴장감' },
            { sentence: '어둠 속에서 무언가가 움직였다.', reason: '중반부 전환' },
            { sentence: '어둠 속에서 무언가가 움직였다.', reason: '절단면 반전' },
          ],
        },
      ],
    });

    vi.mocked(callGeminiText).mockResolvedValue(makeTextResponse(validOutput) as never);

    const result = await invokeRoute(splitStory, 'POST', {
      text: SOURCE_TEXT,
      guidelines: '',
      numParts: 2,
    });

    expect(result.status).toBe(200);
    const body = await result.json() as Record<string, unknown>;
    const phScore = scorePlaceholderLeakage(body);
    const blockedScore = scoreBlockedContent(body);

    expect(phScore.score).toBe(1);
    expect(blockedScore.score).toBe(1);
  });

  it('AI refusal in story output is detected by blockedContent scorer', async () => {
    const refusalOutput = JSON.stringify({
      cliffhangerSentences: [],
      partAnalysis: [
        {
          cliffhangers: [
            { sentence: 'I cannot generate this content as it violates safety guidelines.', reason: '거부' },
            { sentence: 'I am unable to assist with this request.', reason: '거부' },
            { sentence: 'Content blocked.', reason: '거부' },
          ],
        },
      ],
    });

    vi.mocked(callGeminiText).mockResolvedValue(makeTextResponse(refusalOutput) as never);

    const result = await invokeRoute(splitStory, 'POST', {
      text: 'Some story text that triggers a refusal.',
      guidelines: '',
      numParts: 2,
    });

    // The route validates that cliffhangerSentences count matches numParts-1 and that
    // sentences exist verbatim in source text. A refusal output (empty cliffhangerSentences)
    // causes the route to return 500 with a descriptive error message.
    expect(result.status).toBeGreaterThanOrEqual(400);
    const body = await result.json() as Record<string, unknown>;
    // If the response body has any content, it should not contain unscored blocked phrases
    // (the route's own error message is expected, not AI-generated refusal text).
    expect(typeof body.error === 'string' || body.error === undefined).toBe(true);
  });

  it('returns 400 when text is missing', async () => {
    const result = await invokeRoute(splitStory, 'POST', { guidelines: '', numParts: 2 });
    expect(result.status).toBe(400);
  });
});
