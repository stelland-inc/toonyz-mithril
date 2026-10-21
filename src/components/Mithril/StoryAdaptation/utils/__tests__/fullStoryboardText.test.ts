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

describe('shot lines (#969)', () => {
  const sceneWith = (clip: Record<string, unknown>) =>
    [{ sceneTitle: 'S', narrativeBeat: 'b', charactersFeatured: [], clips: [{ charactersFeatured: [], colorPalette: [], ...clip }] }] as unknown as AdaptedScene[];
  const md = (s: AdaptedScene[], finalShots?: Record<string, { shot: string; camera?: string }>) =>
    buildFullStoryboardText(s, { format: 'md', labels, finalShots });

  it('never prints the Pass A placeholder pair', () => {
    const text = md(sceneWith({ clipUid: 'c1', shotType: 'medium', cameraMovement: 'static', transitionOut: 'cut' }));
    expect(text).not.toContain('**shot**');
    expect(text).not.toContain('**camera**');
    expect(text).not.toContain('medium');
    expect(text).not.toContain('static');
    expect(text).toContain('**transition**: cut');
  });

  it('keeps the declared shot of a split clip', () => {
    const text = md(sceneWith({ clipUid: 'c1', clipSplit: true, shotType: 'close_up', cameraMovement: 'static' }));
    expect(text).toContain('**shot**: close_up');
    expect(text).toContain('**camera**: static');
  });

  it('prints the final shot, looked up by clipUid', () => {
    const text = md(sceneWith({ clipUid: 'c1', shotType: 'medium', cameraMovement: 'static' }), {
      c1: { shot: 'Close-up, then wide', camera: 'Dolly' },
    });
    expect(text).toContain('**finalShot**: Close-up, then wide');
    expect(text).toContain('**camera**: Dolly');
    expect(text).not.toContain('medium');
  });

  it('prints no final shot for a clip with none, or without a clipUid', () => {
    const finalShots = { c1: { shot: 'Wide' } };
    expect(md(sceneWith({ clipUid: 'c2' }), finalShots)).not.toContain('finalShot');
    expect(md(sceneWith({}), finalShots)).not.toContain('finalShot');
  });
});

describe('buildStoryboardFileName', () => {
  it('sanitizes the project name', () => {
    expect(buildStoryboardFileName('My: Proj/1', 2, 'md')).toBe('My_Proj1_part2_storyboard_full.md');
    expect(buildStoryboardFileName(undefined, 1, 'txt')).toBe('storyboard_part1_storyboard_full.txt');
  });
});
