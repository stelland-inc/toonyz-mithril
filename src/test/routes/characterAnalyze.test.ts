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

describe('POST /api/generate_character_sheet/analyze, gate ON (#968)', () => {
  const modelCharacters = [
    { name: '수아', gender: 'female', genderEvidence: '그녀는 웃었다', appearance: 'a' },
    { name: '윤재', gender: 'male', genderEvidence: '그는 담배를', appearance: 'a' },
    { name: '김원', gender: 'male', genderEvidence: '김 검사님', appearance: 'a' }, // not a cue
    { name: '한여름', gender: 'female', genderEvidence: '나는', appearance: 'a' }, // not a cue
    { name: '민희', gender: 'female', genderEvidence: '그녀는 문을 열었다', appearance: 'a' }, // not in source
    { name: '무명', gender: 'unknown', genderEvidence: '', appearance: 'a' },
  ]

  beforeEach(() => {
    vi.stubEnv('NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS', 'true')
    mockGenerateContent.mockResolvedValue({ text: JSON.stringify({ characters: modelCharacters }), usageMetadata: {} })
  })

  it('uses the V2 prompt, schema and provenance', async () => {
    const res = await invokeRoute(POST, 'POST', { text: TEXT })
    const sent = call()
    expect(sent.contents).toContain('그녀 outranks 그')
    expect(sent.contents).toContain('traits, appearance and clothing describe how the character ALWAYS looks')
    const schema = JSON.stringify(sent.config.responseSchema)
    expect(schema).toContain('genderEvidence')
    expect(schema).toContain('"unknown"')
    const json = (await res.json()) as { promptProvenance: { promptStamp: string } }
    expect(json.promptProvenance.promptStamp).toBe('character-analyze-v2@1.1.0')
  })

  it('keeps a gender only when its quote is in the source and holds a cue', async () => {
    const res = await invokeRoute(POST, 'POST', { text: `${TEXT} 김 검사님이 왔다.` })
    const json = (await res.json()) as { characters: Array<{ name: string; gender: string; genderEvidence?: string }> }
    const gender = Object.fromEntries(json.characters.map((c) => [c.name, c.gender]))
    expect(gender).toEqual({ 수아: 'female', 윤재: 'male', 김원: '', 한여름: '', 민희: '', 무명: '' })
    expect(json.characters.every((c) => !('genderEvidence' in c))).toBe(true)
  })

  it('ignores a quote that sits past the 30000 characters the model was shown', async () => {
    const long = `${'가'.repeat(30000)} 그녀는 웃었다`
    const res = await invokeRoute(POST, 'POST', { text: long })
    const json = (await res.json()) as { characters: Array<{ name: string; gender: string }> }
    expect(json.characters.find((c) => c.name === '수아')?.gender).toBe('')
  })

  it('gate OFF with the same model output changes nothing', async () => {
    vi.stubEnv('NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS', '')
    const res = await invokeRoute(POST, 'POST', { text: TEXT })
    const json = (await res.json()) as { characters: Array<{ name: string; gender: string; genderEvidence?: string }> }
    expect(json.characters.find((c) => c.name === '한여름')).toMatchObject({ gender: 'female', genderEvidence: '나는' })
  })
})
