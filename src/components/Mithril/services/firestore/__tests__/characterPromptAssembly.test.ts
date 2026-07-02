import { describe, expect, it } from 'vitest';
import {
  appendCharacterPromptContext,
  assembleCharacterPrompt,
  assembleReferencedCharacterPrompts,
} from '../characterPromptAssembly';
import type { EpisodeOverrideDocument, MasterCharacterDocument } from '../types';

const master: MasterCharacterDocument = {
  id: 'KIM_SORA',
  name: 'Kim Sora',
  aliases: ['Sora'],
  role: 'protagonist',
  firstAppearance: 'Episode 1',
  summary: 'A determined student.',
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
    expect(finalPrompt).toContain('Character continuity');
    expect(finalPrompt).toContain('library cardigan');
    expect(finalPrompt).toContain('action: reaching');
  });
});
