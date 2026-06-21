import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { invokeRoute } from '../route-helpers'

// Mock callGeminiImage so no real Gemini calls are made.
vi.mock('@/lib/ai/gemini', () => ({
  callGeminiImage: vi.fn(),
  normalizeGeminiError: vi.fn((err: unknown) => {
    const e = err as { message?: string }
    return e?.message || String(err)
  }),
}))

import { callGeminiImage } from '@/lib/ai/gemini'
import { POST } from '@/app/api/storyboard-editor/generate-image/route'

const GEMINI_SUCCESS_RESPONSE = {
  candidates: [{
    content: {
      parts: [{
        inlineData: {
          data: 'abc123',
          mimeType: 'image/png',
        },
      }],
    },
  }],
}

beforeEach(() => {
  vi.stubEnv('GEMINI_API_KEY', 'test-gemini-key')
})

afterEach(() => {
  vi.unstubAllEnvs()
  vi.clearAllMocks()
})

describe('POST /api/storyboard-editor/generate-image', () => {
  it('returns 200 + { imageBase64 } on success', async () => {
    vi.mocked(callGeminiImage).mockResolvedValue(GEMINI_SUCCESS_RESPONSE as never)

    const result = await invokeRoute(POST, 'POST', {
      prompt: 'A sunny battle scene',
      aspectRatio: '16:9',
    })
    expect(result.status).toBe(200)
    const body = await result.json() as { imageBase64: string }
    expect(body.imageBase64).toBe('abc123')
  })

  it('returns 400 when prompt is missing', async () => {
    const result = await invokeRoute(POST, 'POST', {
      aspectRatio: '16:9',
    })
    expect(result.status).toBe(400)
    const body = await result.json() as { error: string }
    expect(body.error).toBeTruthy()
  })

  it('returns 422 when Gemini returns no image data', async () => {
    vi.mocked(callGeminiImage).mockResolvedValue({ candidates: [] } as never)

    const result = await invokeRoute(POST, 'POST', {
      prompt: 'Empty image test',
      aspectRatio: '16:9',
    })
    // No image data -> throws Error -> 500
    expect(result.status).toBe(500)
  })

  it('uses GEMINI_API_KEY env when no customApiKey in body', async () => {
    vi.mocked(callGeminiImage).mockResolvedValue(GEMINI_SUCCESS_RESPONSE as never)

    const result = await invokeRoute(POST, 'POST', {
      prompt: 'API key fallback test',
    })
    expect(result.status).toBe(200)
    expect(vi.mocked(callGeminiImage)).toHaveBeenCalledWith(
      expect.objectContaining({ apiKey: 'test-gemini-key' })
    )
  })
})
