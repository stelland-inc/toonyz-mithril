import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  fromRc3ProjectType,
  getAvailableProjectTypes,
  getModeStages,
  getPipelineStages,
  isRc3ProjectType,
  isTrailerProjectType,
  toRc3ProjectType,
  getStageConfig,
  getStageIdByKey,
  PROJECT_TYPE_CONFIGS,
  type ProjectType,
} from './projectTypes';

const TYPES = Object.keys(PROJECT_TYPE_CONFIGS) as ProjectType[];

describe('rc3-script stage (#980)', () => {
  it('exists only on text-to-video and the two RC3 types', () => {
    const withStage = TYPES.filter((type) => getStageIdByKey(type, 'rc3-script') !== undefined);
    expect(withStage).toEqual([
      'text-to-video', 'text-to-video-rc3', 'webnovel-trailer-rc3', 'manga-to-video-rc3', 'webtoon-to-video-rc3',
    ]);
  });

  it('is stage 40, a tool stage mapped to the Rc3Script component', () => {
    expect(getStageIdByKey('text-to-video', 'rc3-script')).toBe(40);
    const stage = getStageConfig('text-to-video', 40);
    expect(stage?.component).toBe('Rc3Script');
    expect(stage?.visibility).toBe('tool');
  });

  it('never appears in the stepper in either mode', () => {
    for (const mode of ['simple', 'expert'] as const) {
      expect(getPipelineStages('text-to-video', mode).some((stage) => stage.key === 'rc3-script')).toBe(false);
    }
  });

  it('keeps stage ids unique within text-to-video', () => {
    const ids = PROJECT_TYPE_CONFIGS['text-to-video'].stages.map((stage) => stage.id);
    expect(new Set(ids).size).toBe(ids.length);
  });
});

const RC3_TYPES = ['text-to-video-rc3', 'webnovel-trailer-rc3'] as const;

describe('RC3 stepper types (#991)', () => {
  it.each(RC3_TYPES)('%s has the RC3 stage order, source tool stage included', (type) => {
    expect(PROJECT_TYPE_CONFIGS[type].stages.map((s) => [s.id, s.key])).toEqual([
      [1, 'id-converter'],
      [2, 'story-splitter'],
      [40, 'rc3-script'],
      [41, 'rc3-sheets'],
      [42, 'rc3-direction'],
      [43, 'rc3-storyboard'],
      [44, 'rc3-video'],
      [45, 'rc3-final-cut'],
    ]);
  });

  it.each(RC3_TYPES)('%s stepper hides the splitter, sheets before direction', (type) => {
    expect(getPipelineStages(type).map((s) => s.key)).toEqual([
      'id-converter', 'rc3-script', 'rc3-sheets', 'rc3-direction', 'rc3-storyboard', 'rc3-video', 'rc3-final-cut',
    ]);
    expect(getStageConfig(type, 2)?.visibility).toBe('tool');
  });

  it.each(RC3_TYPES)('%s resolves every key to a stage id and a step component', (type) => {
    for (const stage of PROJECT_TYPE_CONFIGS[type].stages) {
      expect(getStageIdByKey(type, stage.key)).toBe(stage.id);
    }
    expect(getStageConfig(type, 41)?.component).toBe('Rc3SheetsStep');
    expect(getStageConfig(type, 40)?.component).toBe('Rc3ScriptStep');
  });

  it.each(RC3_TYPES)('%s: simple uiMode leaves the RC3 stages alone', (type) => {
    expect(getModeStages(type, 'simple')).toEqual(getModeStages(type, 'expert'));
  });

  it('keeps both types out of the creation picker', () => {
    const available = getAvailableProjectTypes();
    for (const type of RC3_TYPES) expect(available).not.toContain(type);
  });

  it('maps only text-to-video and webnovel-trailer, and back', () => {
    expect(toRc3ProjectType('text-to-video')).toBe('text-to-video-rc3');
    expect(toRc3ProjectType('webnovel-trailer')).toBe('webnovel-trailer-rc3');
    expect(toRc3ProjectType('text-to-video-nsfw')).toBe('text-to-video-nsfw');
    expect(toRc3ProjectType('manga-to-video')).toBe('manga-to-video');
    expect(fromRc3ProjectType('text-to-video-rc3')).toBe('text-to-video');
    expect(fromRc3ProjectType('webnovel-trailer-rc3')).toBe('webnovel-trailer');
    expect(fromRc3ProjectType('text-to-video')).toBe('text-to-video');
  });

  it('isRc3ProjectType is true for the RC3 types only; trailer stays false', () => {
    expect(TYPES.filter((t) => isRc3ProjectType(t))).toEqual([...RC3_TYPES, 'manga-to-video-rc3', 'webtoon-to-video-rc3']);
    expect(isTrailerProjectType('webnovel-trailer-rc3')).toBe(false);
  });
});

describe('RC3 comic types (#1209)', () => {
  afterEach(() => vi.unstubAllEnvs());

  it.each([
    ['true', 'true', 'manga-to-video-rc3', 'webtoon-to-video-rc3'],
    ['true', '', 'manga-to-video', 'webtoon-to-video'],
    ['', 'true', 'manga-to-video', 'webtoon-to-video'],
    ['', '', 'manga-to-video', 'webtoon-to-video'],
  ])('with RC3=%s and comics=%s maps to %s and %s', (rc3, comic, manga, webtoon) => {
    vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', rc3);
    vi.stubEnv('NEXT_PUBLIC_RC3_COMIC_ENABLED', comic);
    expect(toRc3ProjectType('manga-to-video')).toBe(manga);
    expect(toRc3ProjectType('webtoon-to-video')).toBe(webtoon);
    for (const type of ['manga-to-video-nsfw', 'webtoon-to-video-nsfw', 'manga-to-webtoon'] as const) {
      expect(toRc3ProjectType(type)).toBe(type);
    }
  });

  it.each(['manga-to-video-rc3', 'webtoon-to-video-rc3'] as const)('%s opens on Comic, then the novel steps', (type) => {
    expect(getPipelineStages(type).map((s) => s.id)).toEqual([46, 1, 40, 41, 42, 43, 44, 45]);
    expect(getAvailableProjectTypes()).not.toContain(type);
    expect(fromRc3ProjectType(type)).toBe(type.replace('-rc3', ''));
  });
});
