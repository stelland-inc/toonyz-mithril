import { describe, expect, it } from 'vitest';
import {
  appendCharacterPromptContext,
  assembleCharacterPrompt,
  assembleReferencedCharacterPrompts,
  collectReferencedCharacterImageUrls,
  collectSuccessfulCharacterFrameRefs,
  resolveForModel,
} from '../characterPromptAssembly';
import type { EpisodeOverrideDocument, MasterCharacterDocument } from '../types';

const master: MasterCharacterDocument = {
  id: 'KIM_SORA',
  name: 'Kim Sora',
  aliases: ['Sora'],
  role: 'protagonist',
  firstAppearance: 'Episode 1',
  summary: 'A determined student.',
  referenceImagePath: 'https://cdn.example.com/master-sora.png',
  fixedAttributes: [
    {
      category: 'appearance',
      attributeName: 'hair',
      value: 'short black hair',
      evidenceStatus: 'confirmed',
    },
    {
      category: 'appearance',
      attributeName: 'eyes',
      value: 'gray eyes',
      evidenceStatus: 'confirmed',
    },
  ],
  items: [],
  relationships: [],
  promptAssemblies: [
    {
      episodeLabel: 'Episode 1',
      batch: 'batch-1',
      prompt: 'Sora in the library.',
      referenceImagePath: 'https://cdn.example.com/sora-library.png',
    },
  ],
};

function makeOverride(value: string): EpisodeOverrideDocument {
  return {
    id: 'project-1',
    projectId: 'project-1',
    characterId: 'KIM_SORA',
    characterName: 'Kim Sora',
    attributes: [
      {
        episodeLabel: 'Episode 1',
        batch: 'batch-1',
        category: 'episode_state',
        attributeName: 'outfit',
        value,
        evidenceStatus: 'confirmed',
      },
    ],
  };
}

describe('assembleCharacterPrompt', () => {
  it('keeps fixed master traits while differentiating episode overrides', () => {
    const schoolPrompt = assembleCharacterPrompt(master, makeOverride('school uniform'), ['anxious']);
    const rainPrompt = assembleCharacterPrompt(master, makeOverride('rain-soaked coat'), ['angry']);

    expect(schoolPrompt).toContain('short black hair');
    expect(schoolPrompt).toContain('gray eyes');
    expect(schoolPrompt).toContain('school uniform');
    expect(schoolPrompt).toContain('anxious');

    expect(rainPrompt).toContain('short black hair');
    expect(rainPrompt).toContain('gray eyes');
    expect(rainPrompt).toContain('rain-soaked coat');
    expect(rainPrompt).toContain('angry');
    expect(rainPrompt).not.toEqual(schoolPrompt);
  });

  it('finds referenced characters by id, name, or alias and appends context', () => {
    const assemblies = assembleReferencedCharacterPrompts({
      prompt: 'Close-up of SORA reaching for a book.',
      masters: [master],
      overrides: [makeOverride('library cardigan')],
      emotionLabels: { action: 'reaching', emotion: 'focused' },
    });

    const finalPrompt = appendCharacterPromptContext('Close-up of SORA.', assemblies);

    expect(assemblies).toHaveLength(1);
    expect(assemblies[0].referenceImageUrls).toEqual([
      'https://cdn.example.com/master-sora.png',
      'https://cdn.example.com/sora-library.png',
    ]);
    expect(finalPrompt).toContain('Character continuity');
    expect(finalPrompt).toContain('library cardigan');
    expect(finalPrompt).toContain('action: reaching');
  });

  it('collects concise top reference URLs for referenced master characters', () => {
    const refs = collectReferencedCharacterImageUrls({
      prompt: 'KIM_SORA turns toward the camera.',
      masters: [master],
    });

    expect(refs).toEqual([
      'https://cdn.example.com/master-sora.png',
      'https://cdn.example.com/sora-library.png',
    ]);
  });

  it('accumulates prior successful image refs by master character', () => {
    const refs = collectSuccessfulCharacterFrameRefs({
      prompt: 'SORA smiles in close-up.',
      masters: [master],
      frames: [
        { prompt: 'KIM_SORA enters the classroom.', imageUrl: 'https://cdn.example.com/frame-1.png' },
        { prompt: 'Background hallway.', imageUrl: 'https://cdn.example.com/frame-bg.png' },
        { prompt: 'Kim Sora reaches for a book.', imageUrl: 'https://cdn.example.com/frame-2.png' },
      ],
      getPrompt: (frame) => frame.prompt,
      getImageUrl: (frame) => frame.imageUrl,
    });

    expect(refs).toEqual([
      'https://cdn.example.com/frame-2.png',
      'https://cdn.example.com/frame-1.png',
    ]);
  });
});

describe('resolveForModel', () => {
  it('text target matches assembleCharacterPrompt verbatim', () => {
    const override = makeOverride('school uniform');
    const resolved = resolveForModel(master, override, ['anxious'], 'text');

    expect(resolved.prompt).toBe(assembleCharacterPrompt(master, override, ['anxious']));
    expect(resolved.referenceImageUrls).toEqual([]);
    expect(resolved.colorBible).toEqual([]);
  });

  it('image target reproduces the exact prompt+references assembleReferencedCharacterPrompts already produced', () => {
    const override = makeOverride('library cardigan');
    const resolved = resolveForModel(master, override, { action: 'reaching' }, 'image');
    const [assembly] = assembleReferencedCharacterPrompts({
      prompt: 'KIM_SORA reaches for a book.',
      masters: [master],
      overrides: [override],
      emotionLabels: { action: 'reaching' },
    });

    expect(resolved.prompt).toBe(assembly.prompt);
    expect(resolved.referenceImageUrls).toEqual(assembly.referenceImageUrls);
  });

  it('coloring target extracts only color-relevant attributes, with episode overrides winning', () => {
    const override: EpisodeOverrideDocument = {
      id: 'project-1',
      projectId: 'project-1',
      characterId: 'KIM_SORA',
      characterName: 'Kim Sora',
      attributes: [
        {
          episodeLabel: 'Episode 5',
          batch: 'batch-5',
          category: 'appearance',
          attributeName: 'hair',
          value: 'dyed red hair',
          evidenceStatus: 'confirmed',
        },
        {
          episodeLabel: 'Episode 5',
          batch: 'batch-5',
          category: 'episode_state',
          attributeName: 'outfit',
          value: 'rain-soaked coat',
          evidenceStatus: 'confirmed',
        },
      ],
    };

    const resolved = resolveForModel(master, override, [], 'coloring');

    expect(resolved.colorBible).toContainEqual({ category: 'appearance', attributeName: 'hair', value: 'dyed red hair' });
    expect(resolved.colorBible).toContainEqual({ category: 'appearance', attributeName: 'eyes', value: 'gray eyes' });
    expect(resolved.colorBible.some((entry) => entry.attributeName === 'outfit')).toBe(true);
    expect(resolved.colorBible).not.toContainEqual(
      expect.objectContaining({ attributeName: 'hair', value: 'short black hair' })
    );
  });

  it('video target keeps the base prompt and appends a motion-safety guard', () => {
    const override = makeOverride('school uniform');
    const resolved = resolveForModel(master, override, [], 'video');

    expect(resolved.prompt).toContain(assembleCharacterPrompt(master, override, []));
    expect(resolved.prompt.toLowerCase()).toContain('motion guard');
    expect(resolved.referenceImageUrls).toEqual([
      'https://cdn.example.com/master-sora.png',
      'https://cdn.example.com/sora-library.png',
    ]);
  });
});
