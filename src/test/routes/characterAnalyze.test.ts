import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { invokeRoute } from '../route-helpers'

// #968 child 7 (stage 3 "Character Design"). The gate-OFF prompt snapshot was captured from
// the route BEFORE characterAnalyzeV2 existed; it pins today's request byte for byte.

const mockGenerateContent = vi.fn()

vi.mock('@google/genai', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@google/genai')>()
  function GoogleGenAI(_opts: unknown) {
    return { models: { generateContent: mockGenerateContent } }
  }
  return { ...actual, GoogleGenAI }
})

import { POST } from '@/app/api/generate_character_sheet/analyze/route'

const TEXT = '수아는 창가에 앉았다. 그녀는 웃었다. 윤재가 말했다. 그는 담배를 꺼냈다.'

function call(): { contents: string; config: { responseSchema: unknown } } {
  expect(mockGenerateContent).toHaveBeenCalledTimes(1)
  return mockGenerateContent.mock.calls[0][0]
}

beforeEach(() => {
  vi.stubEnv('GEMINI_API_KEY', 'test-gemini-key')
  mockGenerateContent.mockResolvedValue({ text: JSON.stringify({ characters: [] }), usageMetadata: {} })
})

afterEach(() => {
  vi.unstubAllEnvs()
  vi.clearAllMocks()
})

describe('POST /api/generate_character_sheet/analyze, gate OFF', () => {
  it('prompt is unchanged', async () => {
    vi.stubEnv('NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS', '')
    const res = await invokeRoute(POST, 'POST', { text: TEXT })
    expect(res.status).toBe(200)
    await expect(call().contents).toMatchFileSnapshot('./__snapshots__/characterAnalyze/gate-off.txt')
  })

  it('response keeps its shape and V1 provenance', async () => {
    const res = await invokeRoute(POST, 'POST', { text: TEXT })
    const json = (await res.json()) as { characters: unknown[]; promptProvenance: { promptStamp: string } }
    expect(json.characters).toEqual([])
    expect(json.promptProvenance.promptStamp).toBe('character-analyze-v1@1.0.0')
  })
})
