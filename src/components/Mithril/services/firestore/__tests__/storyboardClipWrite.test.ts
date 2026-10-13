import { describe, expect, it, vi, beforeEach } from 'vitest';

const mockSetDoc = vi.fn();

vi.mock('firebase/firestore', () => ({
  doc: vi.fn((...path: unknown[]) => ({ path: path.slice(1).join('/') })),
  getDoc: vi.fn(),
  setDoc: (...args: unknown[]) => mockSetDoc(...args),
  deleteDoc: vi.fn(),
  deleteField: vi.fn(),
  collection: vi.fn((...path: unknown[]) => ({ path: path.slice(1).join('/') })),
  getDocs: vi.fn(),
  updateDoc: vi.fn(),
  writeBatch: vi.fn(),
  Timestamp: { now: () => ({ seconds: 1, nanoseconds: 0 }) },
  query: vi.fn(),
  orderBy: vi.fn(),
}));

vi.mock('@/lib/firestore', () => ({ db: {} }));

import { saveClip, savePartClip, savePartMeta, saveScene, savePartScene } from '../storyboard';
import type { SaveClipInput, SaveSceneInput } from '../types';

/** Only the fields `SaveClipInput` marks required. Everything else is optional, which is
 *  exactly why the old hand-listed whitelist dropped fields silently. */
function input(overrides: Partial<SaveClipInput> = {}): SaveClipInput {
  return {
    story: 'story',
    imagePrompt: 'ip',
    videoPrompt: 'vp',
    soraVideoPrompt: 'sora',
    veoVideoPrompt: 'veo',
    backgroundPrompt: 'bg',
    backgroundId: 'BG_01',
    dialogue: 'd',
    dialogueEn: 'de',
    sfx: 's',
    sfxEn: 'se',
    bgm: 'b',
    bgmEn: 'be',
    length: '8초',
    accumulatedTime: '00:08',
    ...overrides,
  };
}

function written() {
  return mockSetDoc.mock.calls[0][1] as Record<string, unknown>;
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe.each([
  ['saveClip', (i: SaveClipInput) => saveClip('p1', 0, 2, i)],
  ['savePartClip', (i: SaveClipInput) => savePartClip('p1', 1, 0, 2, i)],
])('%s', (name, save) => {
  it('writes clipIndex from the argument, not the input', async () => {
    await save(input());
    expect(written().clipIndex).toBe(2);
  });

  it('carries speaker and glossaryIdLeaks through, and omits them when absent (#938)', async () => {
    await save(input({ speaker: 'C_SUWAN_PRESENT', glossaryIdLeaks: { narration: ['L_HOSPITAL'] } }));
    expect(written().speaker).toBe('C_SUWAN_PRESENT');
    expect(written().glossaryIdLeaks).toEqual({ narration: ['L_HOSPITAL'] });

    mockSetDoc.mockClear();
    await save(input({ speaker: undefined, glossaryIdLeaks: undefined }));
    expect('speaker' in written()).toBe(false);
    expect('glossaryIdLeaks' in written()).toBe(false);
  });

  it('carries the stage-05 uids through (#807)', async () => {
    await save(input({ clipUid: 'c-1', sceneUid: 's-1' }));

    expect(written().clipUid).toBe('c-1');
    expect(written().sceneUid).toBe('s-1');
  });

  it('carries the generation provenance through (#809)', async () => {
    await save(
      input({
        provider: 'gemini',
        providerModelVersion: 'gemini-2.5-pro',
        generationParams: { mode: 'single', promptVersion: 'v7' },
      })
    );

    expect(written().provider).toBe('gemini');
    expect(written().providerModelVersion).toBe('gemini-2.5-pro');
    expect(written().generationParams).toEqual({ mode: 'single', promptVersion: 'v7' });
  });

  /** The defect the whitelist collapse fixes: `pixAiPrompt` is on `SaveClipInput` and was
   *  passed by the subscription, but `savePartClip` never listed it. */
  it('reaches Firestore with a field the old whitelist omitted', async () => {
    await save(input({ pixAiPrompt: 'pix', characterInfo: 'AREL=son' }));

    expect(written().pixAiPrompt).toBe('pix');
    expect(written().characterInfo).toBe('AREL=son');
  });

  it('omits absent optionals rather than writing undefined', async () => {
    await save(input());
    const doc = written();

    expect('clipUid' in doc).toBe(false);
    expect('attentionDevice' in doc).toBe(false);
    expect(Object.values(doc).every((v) => v !== undefined)).toBe(true);
  });

  it('defaults imageRef and selectedBgId', async () => {
    await save(input());

    expect(written().imageRef).toBe('');
    expect(written().selectedBgId).toBeNull();
  });

  it('keeps a supplied imageRef and selectedBgId', async () => {
    await save(input({ imageRef: 's3://x', selectedBgId: 'BG_02' }));

    expect(written().imageRef).toBe('s3://x');
    expect(written().selectedBgId).toBe('BG_02');
  });
});

describe('savePartClip', () => {
  it('stamps partIndex from the argument, overriding the input', async () => {
    await savePartClip('p1', 3, 0, 0, input({ partIndex: 99 }));
    expect(written().partIndex).toBe(3);
  });

  it('writes under the part path', async () => {
    await savePartClip('p1', 3, 4, 5, input());
    expect((mockSetDoc.mock.calls[0][0] as { path: string }).path).toContain('part_3');
  });
});

describe.each([
  ['saveScene', (i: SaveSceneInput) => saveScene('p1', 2, i)],
  ['savePartScene', (i: SaveSceneInput) => savePartScene('p1', 1, 2, i)],
])('%s', (name, save) => {
  it('carries the stage-05 sceneUid through (#807)', async () => {
    await save({ sceneTitle: 'S', sceneUid: 's-1' });
    expect(written().sceneUid).toBe('s-1');
  });

  /** Both writers are `setDoc` without merge, so a caller that omits the uid clears it.
   *  The field is only absent from the payload when the caller had nothing to write. */
  it('omits sceneUid when the caller has none', async () => {
    await save({ sceneTitle: 'S' });
    expect('sceneUid' in written()).toBe(false);
  });

  it('keeps sceneUid alongside a styleId change', async () => {
    await save({ sceneTitle: 'S', styleId: 'wkw', sceneUid: 's-1' });

    expect(written().styleId).toBe('wkw');
    expect(written().sceneUid).toBe('s-1');
  });

  it('writes sceneIndex from the argument', async () => {
    await save({ sceneTitle: 'S' });
    expect(written().sceneIndex).toBe(2);
  });
});

describe('savePartScene', () => {
  it('stamps partIndex; saveScene does not invent one', async () => {
    await savePartScene('p1', 3, 0, { sceneTitle: 'S' });
    expect(written().partIndex).toBe(3);

    mockSetDoc.mockClear();
    await saveScene('p1', 0, { sceneTitle: 'S' });
    expect('partIndex' in written()).toBe(false);
  });
});

describe('saveClip', () => {
  it('does not invent a partIndex', async () => {
    await saveClip('p1', 0, 0, input());
    expect('partIndex' in written()).toBe(false);
  });

  it('keeps an explicitly supplied partIndex', async () => {
    await saveClip('p1', 0, 0, input({ partIndex: 2 }));
    expect(written().partIndex).toBe(2);
  });
});

describe('savePartMeta — LLM provenance (#865)', () => {
  /** The parent part doc is stubbed out first, the meta doc written second. */
  function writtenMeta() {
    return mockSetDoc.mock.calls[1][1] as Record<string, unknown>;
  }

  it('records the provider and model that produced the part', async () => {
    await savePartMeta('p1', 1, {
      partIndex: 1,
      llmProvider: 'openai',
      llmModel: 'gpt-5.6-terra',
    });

    expect(writtenMeta()).toMatchObject({
      llmProvider: 'openai',
      llmModel: 'gpt-5.6-terra',
    });
  });

  it('writes the stamp to the per-part doc, not the shared project-level one', async () => {
    await savePartMeta('p1', 2, { partIndex: 2, llmProvider: 'gemini' });

    // The project-level `storyboard/data` doc is merged into by every part's generation,
    // so a label written there describes only whichever part ran last. Generating part 1
    // on Gemini and part 2 on OpenAI has to leave two distinguishable stamps.
    expect(mockSetDoc.mock.calls[1][0].path).toContain('parts/part_2');
  });

  it('leaves the fields absent when the job reported no provenance', async () => {
    await savePartMeta('p1', 0, { partIndex: 0, genre: 'romance' });

    // Firestore rejects a literal `undefined`, and `savePartMeta` merges — an absent
    // provider must not erase a stamp an earlier write already put on the part.
    const meta = writtenMeta();
    expect('llmProvider' in meta).toBe(false);
    expect('llmModel' in meta).toBe(false);
  });
});
