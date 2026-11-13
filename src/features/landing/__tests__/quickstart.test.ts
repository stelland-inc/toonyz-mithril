import { describe, expect, it } from 'vitest';
import {
  QUICKSTART_FILE_ACCEPT,
  buildQuickstartPipelineSettings,
  buildQuickstartProjectInput,
  isDocxFile,
  parseEpisodeCount,
  quickstartProjectName,
  quickstartRoute,
  quickstartStagingKey,
  quickstartStagingValue,
  toSupportedAspectRatio,
} from '../quickstart';

// Expected values are the ones the previous homepage (toonyz-mithril
// src/app/page.tsx, createQuickstartProject) produced for the same inputs.

describe('quickstart project input', () => {
  it('names the project after the first 40 trimmed characters', () => {
    expect(quickstartProjectName('   Once upon a time in a kingdom far, far away there lived  ')).toBe(
      'Once upon a time in a kingdom far, far a',
    );
    expect(quickstartProjectName('   ')).toBe('New project');
  });

  it('always creates a webnovel-trailer project for the owner', () => {
    expect(buildQuickstartProjectInput({ storyText: 'Story', ownerId: 'u1' })).toEqual({
      name: 'Story',
      projectType: 'webnovel-trailer',
      ownerId: 'u1',
    });
  });

  it('prefers the directing style over the visual style pack', () => {
    expect(buildQuickstartProjectInput({ storyText: 's', ownerId: 'u', selectedStyleId: 'dir', visualStyleId: 'pack' }).styleId).toBe('dir');
    expect(buildQuickstartProjectInput({ storyText: 's', ownerId: 'u', visualStyleId: 'pack' }).styleId).toBe('pack');
    expect('styleId' in buildQuickstartProjectInput({ storyText: 's', ownerId: 'u' })).toBe(false);
  });
});

describe('quickstart pipeline settings', () => {
  const base = {
    targetDuration: '60s' as const,
    model: 'veo3' as const,
    aspectRatio: '9:16' as const,
    genre: 'thriller' as const,
    uploadType: 'novel' as const,
    episodeCount: 12,
    customInstruction: '',
  };

  it('saves duration, provider, ratio, genre (#920) and episode count for a novel', () => {
    expect(buildQuickstartPipelineSettings(base)).toEqual({
      targetDuration: '60s',
      videoProvider: 'veo3',
      aspectRatio: '9:16',
      genreHint: 'thriller',
      episodeCount: 12,
    });
  });

  it('omits episode count for a single chapter and never writes undefined', () => {
    const settings = buildQuickstartPipelineSettings({ ...base, uploadType: 'chapter' });
    expect(settings).toEqual({ targetDuration: '60s', videoProvider: 'veo3', aspectRatio: '9:16', genreHint: 'thriller' });
    expect(Object.values(settings)).not.toContain(undefined);
  });

  it('trims the custom instruction and drops it when blank', () => {
    expect(buildQuickstartPipelineSettings({ ...base, customInstruction: '  dark tone  ' }).customInstruction).toBe('dark tone');
    expect('customInstruction' in buildQuickstartPipelineSettings({ ...base, customInstruction: '   ' })).toBe(false);
  });

  it('clamps display-only ratios to 16:9', () => {
    expect(toSupportedAspectRatio('4:3')).toBe('16:9');
    expect(toSupportedAspectRatio('3:4')).toBe('16:9');
    expect(toSupportedAspectRatio('9:16')).toBe('9:16');
    expect(buildQuickstartPipelineSettings({ ...base, aspectRatio: '3:4' }).aspectRatio).toBe('16:9');
  });
});

describe('story file types', () => {
  it('reads .docx by extension or MIME type and accepts it in the picker', () => {
    expect(isDocxFile({ name: 'Story.DOCX', type: '' })).toBe(true);
    expect(isDocxFile({ name: 'story', type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' })).toBe(true);
    expect(isDocxFile({ name: 'story.txt', type: 'text/plain' })).toBe(false);
    expect(QUICKSTART_FILE_ACCEPT).toContain('.docx');
    expect(QUICKSTART_FILE_ACCEPT).toContain('.txt');
  });
});

describe('episode count field', () => {
  it('clamps to 2–50 and ignores non-numbers', () => {
    expect(parseEpisodeCount('1')).toBe(2);
    expect(parseEpisodeCount('51')).toBe(50);
    expect(parseEpisodeCount('12')).toBe(12);
    expect(parseEpisodeCount('7abc')).toBe(7);
    expect(parseEpisodeCount('')).toBeNull();
    expect(parseEpisodeCount('abc')).toBeNull();
  });
});

describe('hand-off to /mithril/quickstart', () => {
  it('uses the sessionStorage key and payload QuickstartIngest reads', () => {
    expect(quickstartStagingKey('p1')).toBe('mithril_quickstart_text_p1');
    expect(JSON.parse(quickstartStagingValue('Hello', 'novel.txt'))).toEqual({ text: 'Hello', fileName: 'novel.txt' });
    expect(JSON.parse(quickstartStagingValue('Hello'))).toEqual({ text: 'Hello', fileName: 'Story text' });
    expect(quickstartRoute('p1')).toBe('/mithril/quickstart?project=p1');
  });
});
