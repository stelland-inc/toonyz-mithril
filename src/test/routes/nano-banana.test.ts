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

// generateImages is a method on the GoogleGenAI instance used by the Imagen fallback.
// We define it outside the mock factory so tests can reconfigure it per-test.
const mockGenerateImages = vi.fn()

// Mock GoogleGenAI as a proper constructor function so `new GoogleGenAI(...)` works.
vi.mock('@google/genai', () => {
  function GoogleGenAI(_opts: unknown) {
    return {
      models: { generateImages: mockGenerateImages },
    }
  }
  return { GoogleGenAI }
})

import { callGeminiImage } from '@/lib/ai/gemini'
import { POST } from '@/app/api/nano_banana/route'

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

const IMAGEN_SUCCESS_RESPONSE = {
  generatedImages: [{
    image: { imageBytes: 'def456' },
  }],
}

beforeEach(() => {
  vi.stubEnv('GEMINI_API_KEY', 'test-gemini-key')
})

afterEach(() => {
  vi.unstubAllEnvs()
  vi.clearAllMocks()
})

describe('POST /api/nano_banana', () => {
  it('no auth required — succeeds without session', async () => {
    vi.mocked(callGeminiImage).mockResolvedValue(GEMINI_SUCCESS_RESPONSE as never)

    const result = await invokeRoute(POST, 'POST', {
      prompt: 'A sunny field',
      aspectRatio: '16:9',
    })
    expect(result.status).toBe(200)
    const body = await result.json() as { imageBase64: string }
    expect(body.imageBase64).toBe('abc123')
  })

  it('returns 400 when prompt is missing and no references', async () => {
    const result = await invokeRoute(POST, 'POST', { aspectRatio: '16:9' })
    expect(result.status).toBe(400)
    const body = await result.json() as { error: string }
    expect(body.error).toMatch(/prompt or reference images are required/i)
  })

  it('returns { imageBase64 } on success from Gemini mock', async () => {
    vi.mocked(callGeminiImage).mockResolvedValue(GEMINI_SUCCESS_RESPONSE as never)

    const result = await invokeRoute(POST, 'POST', {
      prompt: 'Dragon flying over mountains',
      aspectRatio: '16:9',
    })
    expect(result.status).toBe(200)
    const body = await result.json() as { imageBase64: string }
    expect(body.imageBase64).toBe('abc123')
  })

  it('falls back to Imagen when Gemini returns 403 and no references', async () => {
    const permissionError = new Error('403 PERMISSION_DENIED')
    vi.mocked(callGeminiImage).mockRejectedValue(permissionError)
    mockGenerateImages.mockResolvedValue(IMAGEN_SUCCESS_RESPONSE)

    const result = await invokeRoute(POST, 'POST', {
      prompt: 'A simple landscape',
      aspectRatio: '16:9',
    })
    expect(result.status).toBe(200)
    const body = await result.json() as { imageBase64: string }
    expect(body.imageBase64).toBe('def456')
  })

  it('returns error when Gemini returns 403 and references are present', async () => {
    const permissionError = new Error('403 PERMISSION_DENIED')
    vi.mocked(callGeminiImage).mockRejectedValue(permissionError)
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {})

    const result = await invokeRoute(POST, 'POST', {
      prompt: 'Character in a forest',
      aspectRatio: '16:9',
      references: {
        backgrounds: [],
        characters: [{ base64: 'aGVsbG8=', mimeType: 'image/png' }],
      },
    })
    expect(result.status).toBe(500)
    const body = await result.json() as { error: string }
    expect(body.error).toMatch(/access denied/i)
    consoleSpy.mockRestore()
  })

  it('handles response with no image parts gracefully', async () => {
    // callGeminiImage resolves but returns no image data
    vi.mocked(callGeminiImage).mockResolvedValue({ candidates: [] } as never)
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {})

    const result = await invokeRoute(POST, 'POST', {
      prompt: 'Empty response test',
      aspectRatio: '16:9',
    })
    expect(result.status).toBe(500)
    const body = await result.json() as { error: string }
    expect(typeof body.error).toBe('string')
    expect(body.error.length).toBeGreaterThan(0)
    consoleSpy.mockRestore()
  })
})
