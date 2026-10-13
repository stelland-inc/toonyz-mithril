import { readFileSync } from 'fs';
import path from 'path';
import { describe, expect, it } from 'vitest';
import type { ScenePurpose } from '../types';

type DeprecatedPurpose = 'reveal' | 'cliffhanger';

// Record keys are checked by tsc against the union: adding or dropping a ScenePurpose
// member without updating this map is a compile error.
const ACTIVE_PURPOSES: Record<Exclude<ScenePurpose, DeprecatedPurpose>, true> = {
  betrayal: true,
  danger: true,
  regression: true,
  confession: true,
  awakening: true,
  battle: true,
  romance_tension: true,
  grief: true,
  revenge: true,
  discovery: true,
  comedic_payoff: true,
  emotional_turn: true,
};

describe('ScenePurpose parity with scene_tags_v1.0.json', () => {
  it('matches the backend spec minus the deprecated pair', () => {
    const spec = JSON.parse(
      readFileSync(
        path.join(process.cwd(), 'mithril-backend/app/services/datasets/scene_tags_v1.0.json'),
        'utf-8',
      ),
    ) as { scene_purpose: { tag: string }[] };
    expect(Object.keys(ACTIVE_PURPOSES).sort()).toEqual(spec.scene_purpose.map((e) => e.tag).sort());
  });
});
