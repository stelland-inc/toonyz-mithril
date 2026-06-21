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
import { POST } from '@/app/api/image/remix/route'

const GEMINI_SUCCESS_RESPONSE = {
  candidates: [{
    content: {
      parts: [{
        inlineData: {
          data: 'remixedabc',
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

describe('POST /api/image/remix', () => {
  it('returns 200 + { imageBase64 } on success', async () => {
    vi.mocked(callGeminiImage).mockResolvedValue(GEMINI_SUCCESS_RESPONSE as never)

    const result = await invokeRoute(POST, 'POST', {
      referenceImageBase64: 'base64referencedata',
      prompt: 'Change the background to a forest',
      aspectRatio: '16:9',
    })
    expect(result.status).toBe(200)
    const body = await result.json() as { imageBase64: string }
    expect(body.imageBase64).toBe('remixedabc')
  })

  it('returns 400 when referenceImageBase64 is missing', async () => {
    const result = await invokeRoute(POST, 'POST', {
      prompt: 'Change the background to a forest',
    })
    expect(result.status).toBe(400)
    const body = await result.json() as { error: string }
    expect(body.error).toBeTruthy()
  })

  it('returns 400 when prompt is missing', async () => {
    const result = await invokeRoute(POST, 'POST', {
      referenceImageBase64: 'base64referencedata',
    })
    expect(result.status).toBe(400)
    const body = await result.json() as { error: string }
    expect(body.error).toBeTruthy()
  })
})
