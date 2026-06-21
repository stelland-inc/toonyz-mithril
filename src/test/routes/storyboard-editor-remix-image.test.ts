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
import { POST } from '@/app/api/storyboard-editor/remix-image/route'

const GEMINI_SUCCESS_RESPONSE = {
  candidates: [{
    content: {
      parts: [{
        inlineData: {
          data: 'remixed123',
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

describe('POST /api/storyboard-editor/remix-image', () => {
  it('returns 200 + { imageBase64 } on success', async () => {
    vi.mocked(callGeminiImage).mockResolvedValue(GEMINI_SUCCESS_RESPONSE as never)

    const result = await invokeRoute(POST, 'POST', {
      originalImage: 'base64originalimage',
      remixPrompt: 'Make the sky orange',
      originalContext: 'A battle scene at sunset',
    })
    expect(result.status).toBe(200)
    const body = await result.json() as { imageBase64: string }
    expect(body.imageBase64).toBe('remixed123')
  })

  it('returns 400 when originalImage is missing', async () => {
    const result = await invokeRoute(POST, 'POST', {
      remixPrompt: 'Make the sky orange',
      originalContext: 'A battle scene',
    })
    expect(result.status).toBe(400)
    const body = await result.json() as { error: string }
    expect(body.error).toBeTruthy()
  })

  it('returns 400 when remixPrompt is missing', async () => {
    const result = await invokeRoute(POST, 'POST', {
      originalImage: 'base64originalimage',
      originalContext: 'A battle scene',
    })
    expect(result.status).toBe(400)
    const body = await result.json() as { error: string }
    expect(body.error).toBeTruthy()
  })
})
