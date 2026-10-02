import { describe, expect, it } from 'vitest';
import { buildFullStoryboardText, buildStoryboardFileName, buildStoryboardSections } from '../fullStoryboardText';
import type { FullStoryboardLabels } from '../fullStoryboardText';
import type { AdaptedScene } from '../../../services/firestore/types';

const labels = new Proxy({}, { get: (_t, key) => String(key) }) as FullStoryboardLabels;

const longText = 'x'.repeat(5000);
const scenes = [
  {
    sceneTitle: 'Duel',
    narrativeBeat: longText,
    charactersFeatured: ['A', 'B'],
    sourceExcerpt: 'original passage',
    actionScript: ['beat one', 'beat two'],
    clips: [
      {
        action: 'A draws sword',
        dialogue: 'Stop!',
        focusCharacter: 'A',
        estimatedDurationSeconds: 4,
        characterEmotions: { A: 'angry' },
        charactersFeatured: ['A'],
        colorPalette: [],
      },
    ],
  },
  { sceneTitle: '', narrativeBeat: '', charactersFeatured: [], clips: [] },
] as unknown as AdaptedScene[];

describe('buildFullStoryboardText', () => {
  it('keeps long text untruncated and includes source excerpt and speaker', () => {
    const text = buildFullStoryboardText(scenes, { format: 'md', labels, title: 'T' });
    expect(text).toContain(longText);
    expect(text).toContain('**sourceExcerpt**: original passage');
    expect(text).toContain('**dialogue (A)**: Stop!');
    expect(text).toContain('beat one\n  beat two');
    expect(text).toContain('# T');
    expect(text).toContain('## scene 1. Duel');
    expect(text).toContain('noClips');
  });

  it('renders plain text without markdown markers', () => {
    const text = buildFullStoryboardText(scenes, { format: 'txt', labels, note: 'draft' });
    expect(text).toContain('[draft]');
    expect(text).toContain('action: A draws sword');
    expect(text).not.toContain('**');
    expect(text).not.toContain('## ');
  });

  it('omits empty fields', () => {
    const [s] = buildStoryboardSections([scenes[1]], labels);
    expect(s.fields).toEqual([]);
  });
});

describe('buildStoryboardFileName', () => {
  it('sanitizes the project name', () => {
    expect(buildStoryboardFileName('My: Proj/1', 2, 'md')).toBe('My_Proj1_part2_storyboard_full.md');
    expect(buildStoryboardFileName(undefined, 1, 'txt')).toBe('storyboard_part1_storyboard_full.txt');
  });
});
