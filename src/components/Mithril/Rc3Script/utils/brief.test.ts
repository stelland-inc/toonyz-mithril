import { describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import path from 'node:path';

import {
  applySetupToForm,
  buildBrief,
  DEFAULT_BRIEF_FORM,
  defaultPurposeFor,
  formFromRunBrief,
  projectPurpose,
  RC3_PURPOSES,
  rc3CallUrl,
  runBriefPurpose,
  startingPurpose,
} from './brief';
import { getProjectStylePrompt, GUIDED_STYLES } from '../../Studio/styleConfig';

const example = JSON.parse(
  readFileSync(
    path.join(process.cwd(), 'mithril-backend/app/prompts/rc3/data/brief.example.json'),
    'utf-8'
  )
);

describe('the style chosen for the project (G7)', () => {
  const pack = getProjectStylePrompt({ styleId: Object.keys(GUIDED_STYLES)[1] });
  const styleOf = (style: string, projectStyle?: string) => buildBrief({ ...DEFAULT_BRIEF_FORM, style }, { projectStyle }).style;

  it('is the brief style while the producer typed none, and never over what they typed', () => {
    expect(pack).not.toBe('');
    expect(styleOf(DEFAULT_BRIEF_FORM.style, pack)).toBe(pack);
    expect(styleOf(' ', pack)).toBe(pack);
    expect(styleOf('charcoal sketch', pack)).toBe('charcoal sketch');
  });

  it('follows the project when an earlier run carried another of the app styles', () => {
    expect(styleOf(getProjectStylePrompt({ styleId: Object.keys(GUIDED_STYLES)[2] }), pack)).toBe(pack);
  });

  it('is as before for a project that chose none', () => {
    expect(styleOf(DEFAULT_BRIEF_FORM.style, '')).toBe(DEFAULT_BRIEF_FORM.style);
    expect(styleOf('charcoal sketch')).toBe('charcoal sketch');
  });
});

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

// Audit F6b (owner-approved Option A): the work's genre, as Story setup's canonical id.
describe('buildBrief genre', () => {
  it('adds the genre right after the style, leaving every other field as it was', () => {
    const without = buildBrief(DEFAULT_BRIEF_FORM);
    const withGenre = buildBrief(DEFAULT_BRIEF_FORM, { genre: 'romance_fantasy' });
    expect(withGenre.genre).toBe('romance_fantasy');
    const { genre: _genre, ...rest } = withGenre;
    void _genre;
    expect(rest).toEqual(without);
    const keys = Object.keys(withGenre);
    expect(keys[keys.indexOf('style') + 1]).toBe('genre');
  });

  it('leaves the genre out when there is none', () => {
    expect('genre' in buildBrief(DEFAULT_BRIEF_FORM)).toBe(false);
    expect('genre' in buildBrief(DEFAULT_BRIEF_FORM, { genre: null })).toBe(false);
    expect('genre' in buildBrief(DEFAULT_BRIEF_FORM, { genre: '' })).toBe(false);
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

describe('purpose (audit RC3-02)', () => {
  it('starts a trailer project as a trailer and every other project as a regular episode', () => {
    expect(defaultPurposeFor('webnovel-trailer-rc3')).toBe('trailer');
    expect(defaultPurposeFor('text-to-video-rc3')).toBe('series_regular');
    expect(defaultPurposeFor(undefined)).toBe('series_regular');
  });

  it('offers the three values the 02 prompt maps, the package example value among them', () => {
    expect([...RC3_PURPOSES]).toEqual(['series_regular', 'series_final', 'trailer']);
    expect(RC3_PURPOSES).toContain(example.purpose);
  });

  it('sends the chosen purpose, and a final episode stays supported', () => {
    expect(buildBrief({ ...DEFAULT_BRIEF_FORM, purpose: 'trailer' }).purpose).toBe('trailer');
    expect(buildBrief({ ...DEFAULT_BRIEF_FORM, purpose: 'series_final' }).purpose).toBe('series_final');
  });
});

describe("audit F7 / RC3-29: the brief follows Story setup and keeps the part's last run", () => {
  const NOT_EDITED = { length: false, conditions: false };

  it("follows a new Story setup length and requests until the producer edits them here", () => {
    const seeded = applySetupToForm(DEFAULT_BRIEF_FORM, { targetDuration: "60s", customInstruction: "A" }, NOT_EDITED);
    expect(seeded.targetDurationSec).toBe(60);
    expect(seeded.productionConditions).toBe("A");
    const next = applySetupToForm(seeded, { targetDuration: "30s", customInstruction: "B" }, NOT_EDITED);
    expect(next.targetDurationSec).toBe(30);
    expect(next.productionConditions).toBe("B");
    const typed = { ...seeded, targetDurationSec: 45, productionConditions: "mine" };
    const kept = applySetupToForm(typed, { targetDuration: "30s", customInstruction: "B" }, { length: true, conditions: true });
    expect(kept.targetDurationSec).toBe(45);
    expect(kept.productionConditions).toBe("mine");
  });

  it("leaves the length alone when Story setup has none or an unreadable one", () => {
    const form = { ...DEFAULT_BRIEF_FORM, targetDurationSec: 45 };
    expect(applySetupToForm(form, { targetDuration: "long" }, NOT_EDITED).targetDurationSec).toBe(45);
    expect(applySetupToForm(form, null, NOT_EDITED)).toEqual(form);
  });

  it("drops requests that came from Story setup once Story setup has none", () => {
    const form = { ...DEFAULT_BRIEF_FORM, productionConditions: "A" };
    expect(applySetupToForm(form, { customInstruction: "" }, NOT_EDITED).productionConditions).toBe("");
  });

  it("restores the style and narration choice of the part's last run, not its length or requests", () => {
    const run = { purpose: "trailer", style: "수채화풍", allow_voiceover: true, target_duration_sec: 45, production_conditions: "old" }; // eslint-disable-line mithril/no-raw-hangul -- test data
    // Audit N1: the purpose is decided by startingPurpose (the project comes first), never copied here.
    expect(formFromRunBrief(DEFAULT_BRIEF_FORM, run)).toEqual({ ...DEFAULT_BRIEF_FORM, style: "수채화풍", allowVoiceover: true }); // eslint-disable-line mithril/no-raw-hangul -- test data
  });

  it("ignores a missing run brief and values it does not know", () => {
    expect(formFromRunBrief(DEFAULT_BRIEF_FORM, null)).toEqual(DEFAULT_BRIEF_FORM);
    expect(formFromRunBrief(DEFAULT_BRIEF_FORM, { purpose: "unknown", style: 7, allow_voiceover: "yes" })).toEqual(DEFAULT_BRIEF_FORM);
  });
});

// Audit N1 (final audit, 21 Nov): runs made before the trailer fix all recorded `series_regular`, so a trailer project
// must not take its purpose from an earlier run.
describe("audit N1: the purpose the brief starts with", () => {
  it("a trailer project's type fixes the purpose; other project types leave it to the producer", () => {
    expect(projectPurpose("webnovel-trailer-rc3")).toBe("trailer");
    expect(projectPurpose("text-to-video-rc3")).toBeNull();
    expect(projectPurpose("text-to-video")).toBeNull();
    expect(projectPurpose(undefined)).toBeNull();
  });

  it("reads a run's purpose only when it is one the script step knows", () => {
    expect(runBriefPurpose({ purpose: "series_final" })).toBe("series_final");
    expect(runBriefPurpose({ purpose: "unknown" })).toBeNull();
    expect(runBriefPurpose({ style: "x" })).toBeNull();
    expect(runBriefPurpose(null)).toBeNull();
  });

  it.each([
    ["webnovel-trailer-rc3", null, "trailer"],
    ["webnovel-trailer-rc3", "series_regular", "trailer"], // the defect: an old run recorded "regular"
    ["webnovel-trailer-rc3", "series_final", "trailer"],
    ["webnovel-trailer-rc3", "trailer", "trailer"],
    ["text-to-video-rc3", null, "series_regular"],
    ["text-to-video-rc3", "series_regular", "series_regular"],
    ["text-to-video-rc3", "series_final", "series_final"],
    ["text-to-video-rc3", "trailer", "trailer"],
    [undefined, "series_final", "series_final"], // project type not loaded yet
    [undefined, null, "series_regular"],
  ] as const)("project %s, latest run %s: starts as %s", (projectType, lastRunPurpose, expected) => {
    expect(startingPurpose(projectType, lastRunPurpose)).toBe(expected);
  });

  it("never differs from the project default when there is no earlier run", () => {
    for (const type of ["webnovel-trailer-rc3", "text-to-video-rc3", undefined] as const) {
      expect(startingPurpose(type, null)).toBe(defaultPurposeFor(type));
    }
  });
});

// #1156: the drawing style set on the Sheets step is the brief's style.
describe('buildBrief art style', () => {
  it('takes the saved drawing style over the form style', () => {
    expect(buildBrief(DEFAULT_BRIEF_FORM, { artStyle: ' INK ' }).style).toBe('INK');
  });

  it.each([undefined, null, '', '   '])('keeps the form style when the drawing style is %j', (artStyle) => {
    expect(buildBrief({ ...DEFAULT_BRIEF_FORM, style: 'OLD' }, { artStyle }).style).toBe('OLD');
  });
});
