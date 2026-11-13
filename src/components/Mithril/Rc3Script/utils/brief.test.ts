import { describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import path from 'node:path';

import { buildBrief, DEFAULT_BRIEF_FORM, rc3CallUrl } from './brief';

const example = JSON.parse(
  readFileSync(
    path.join(process.cwd(), 'mithril-backend/app/prompts/rc3/data/brief.example.json'),
    'utf-8'
  )
);

describe('buildBrief', () => {
  it('has every field of the package example, plus production_conditions', () => {
    const brief = buildBrief(DEFAULT_BRIEF_FORM);
    expect(Object.keys(brief).sort()).toEqual([...Object.keys(example), 'production_conditions'].sort());
  });

  it('sends the example values for everything the page does not edit', () => {
    const brief = buildBrief(DEFAULT_BRIEF_FORM);
    for (const key of Object.keys(example)) {
      expect(brief[key]).toEqual(example[key]);
    }
    expect(brief.production_conditions).toBe('');
  });

  it('carries the edited fields', () => {
    const brief = buildBrief({
      purpose: 'trailer',
      targetDurationSec: 45,
      style: 'noir',
      productionConditions: '  keep E1  ',
    });
    expect(brief).toMatchObject({
      purpose: 'trailer',
      target_duration_sec: 45,
      style: 'noir',
      production_conditions: 'keep E1',
    });
  });

  it('falls back to the defaults for blank purpose and style', () => {
    const brief = buildBrief({ ...DEFAULT_BRIEF_FORM, purpose: ' ', style: '' });
    expect(brief.purpose).toBe('series_regular');
    expect(brief.style).toBe(example.style);
  });
});

describe('rc3CallUrl', () => {
  it('builds a proxy url from the CDN host', () => {
    expect(rc3CallUrl('rc3/p/r/01.json', 'https://cdn.example.com/')).toBe(
      `/api/mithril/s3/proxy?url=${encodeURIComponent('https://cdn.example.com/rc3/p/r/01.json')}`
    );
  });

  it('is null without a host or key', () => {
    expect(rc3CallUrl('rc3/p/r/01.json', '')).toBeNull();
    expect(rc3CallUrl('', 'cdn.example.com')).toBeNull();
  });
});

describe('buildBrief voice-over (audio V6)', () => {
  it('allows voice-over only with its flag and when the run asks for it', () => {
    const asked = { ...DEFAULT_BRIEF_FORM, allowVoiceover: true };
    expect(buildBrief(asked).allow_voiceover).toBe(false);
    vi.stubEnv('NEXT_PUBLIC_RC3_VOICEOVER_ENABLED', 'true');
    try {
      expect(buildBrief(asked).allow_voiceover).toBe(true);
      expect(buildBrief(DEFAULT_BRIEF_FORM).allow_voiceover).toBe(false); // optional per run
    } finally {
      vi.unstubAllEnvs();
    }
  });
});
