import { describe, expect, it } from 'vitest';
import {
  getModeStages,
  getPipelineStages,
  getStageConfig,
  getTotalStages,
  PROJECT_TYPE_CONFIGS,
  type ProjectType,
} from './projectTypes';

const ids = (type: ProjectType, mode: 'simple' | 'expert') => getPipelineStages(type, mode).map((s) => s.id);

// Types whose stage list contains story-adaptation (35).
const ADAPTATION_TYPES: ProjectType[] = ['text-to-video', 'text-to-video-nsfw', 'webnovel-trailer', 'webnovel-trailer-nsfw'];

describe('simple-mode stage overlay', () => {
  it.each(ADAPTATION_TYPES)('%s: numbered steps are 35 -> 3 -> 7 -> 8', (type) => {
    expect(ids(type, 'simple')).toEqual([35, 3, 7, 8]);
    expect(getTotalStages(type, 'simple')).toBe(4);
  });

  it.each(ADAPTATION_TYPES)('%s: id-converter is a tool in simple mode, a step in expert', (type) => {
    expect(getStageConfig(type, 1, 'simple')?.visibility).toBe('tool');
    expect(getStageConfig(type, 1, 'expert')?.visibility).toBeUndefined();
    expect(ids(type, 'expert')[0]).toBe(1);
  });

  it.each(ADAPTATION_TYPES)('%s: expert pipeline is unchanged (1, 35, 5, 6, 7, 8)', (type) => {
    expect(ids(type, 'expert')).toEqual([1, 35, 5, 6, 7, 8]);
  });

  it.each(ADAPTATION_TYPES)('%s: expert mode order/objects are the raw config', (type) => {
    expect(getModeStages(type, 'expert')).toEqual(PROJECT_TYPE_CONFIGS[type].stages);
    expect(getModeStages(type, 'expert').map((s) => s.id)).toEqual(PROJECT_TYPE_CONFIGS[type].stages.map((s) => s.id));
  });

  it('simple mode keeps every stage reachable (same id set, only order differs)', () => {
    for (const type of ADAPTATION_TYPES) {
      const simple = getModeStages(type, 'simple').map((s) => s.id).sort((a, b) => a - b);
      const raw = PROJECT_TYPE_CONFIGS[type].stages.map((s) => s.id).sort((a, b) => a - b);
      expect(simple).toEqual(raw);
    }
  });

  it('simple mode places character-sheet directly after story-adaptation', () => {
    const order = getModeStages('text-to-video', 'simple').map((s) => s.id);
    expect(order.indexOf(3)).toBe(order.indexOf(35) + 1);
  });

  it('types without story-adaptation keep the id-converter as the first simple step', () => {
    for (const type of ['text-to-video-anime-bg', 'text-to-video-3d-bg'] as ProjectType[]) {
      if (!PROJECT_TYPE_CONFIGS[type]) continue;
      expect(getStageConfig(type, 35)).toBeUndefined();
      expect(ids(type, 'simple')[0]).toBe(1);
    }
  });

  it('non-text-to-video pipelines are unaffected by the overlay', () => {
    for (const type of ['image-to-video', 'ip-to-video', 'video-to-video'] as ProjectType[]) {
      if (!PROJECT_TYPE_CONFIGS[type]) continue;
      expect(ids(type, 'simple')).toEqual(ids(type, 'expert'));
    }
  });
});
