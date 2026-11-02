import { describe, expect, it } from 'vitest';
import {
  getPipelineStages,
  getStageConfig,
  getStageIdByKey,
  PROJECT_TYPE_CONFIGS,
  type ProjectType,
} from './projectTypes';

const TYPES = Object.keys(PROJECT_TYPE_CONFIGS) as ProjectType[];

describe('rc3-script stage (#980)', () => {
  it('exists only on text-to-video', () => {
    const withStage = TYPES.filter((type) => getStageIdByKey(type, 'rc3-script') !== undefined);
    expect(withStage).toEqual(['text-to-video']);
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
