import { describe, expect, it } from 'vitest';
import { matchPaidRequest, PAID_ESTIMATE_USD, setPicturePrices } from './paidActions';

const post = (path: string, body: Record<string, unknown> = { projectId: 'p1' }) =>
  matchPaidRequest(`http://localhost${path}`, 'POST', JSON.stringify(body))?.kind ?? null;

describe('matchPaidRequest: every paid action the 7 steps can start waits for a yes', () => {
  it.each([
    ['Step 1 prepare the story', '/api/id-converter/orchestrator/submit', {}, 'story_prepare'],
    ['Step 1 split the story', '/api/story-splitter/orchestrator/submit', {}, 'story_split'],
    ['Step 2 write a script', '/api/rc3-script/orchestrator/submit', {}, 'script'],
    ['Step 2 meaning review', '/api/rc3-semantic-review/orchestrator/submit', {}, 'meaning_review'],
    ['Step 3 draw a character or prop sheet', '/api/prop-design/orchestrator/submit', {}, 'sheet_draw'],
    ['Step 3 draw sheets in a batch', '/api/prop-design/orchestrator/batch', {}, 'sheet_draw'],
    ['Step 3 draw a place sheet', '/api/bg/orchestrator/submit', {}, 'sheet_draw'],
    ['Step 3 draw a place picture', '/api/generate_bg_sheet/generate-image', {}, 'sheet_draw'],
    ['Step 3 draw state sheets', '/api/rc3-world/orchestrator', { action: 'stateSheets', decision: 'draw' }, 'image_draw'],
    ['Step 3 draw place views', '/api/rc3-world/orchestrator', { action: 'backgroundViews', decision: 'draw' }, 'image_draw'],
    ['Step 3 draw bible views', '/api/rc3-bible/views/draw', {}, 'image_draw'],
    ['Step 3 design a voice', '/api/rc3-voice-bible/orchestrator', { action: 'design' }, 'voice_design'],
    ['Step 3 voice sample', '/api/rc3-voice-bible/orchestrator', { action: 'reference' }, 'voice_sample'],
    ['Step 3 speak a line', '/api/audio/tts/synthesize', {}, 'voice_sample'],
    ['Step 3 face crops check', '/api/rc3-identity/crops', {}, 'picture_crop'],
    ['Step 3 read a place', '/api/rc3-places/read', {}, 'picture_check'],
    ['Step 4 make the direction', '/api/rc3-direction/orchestrator/submit', {}, 'direction'],
    ['Step 5 make the storyboard', '/api/rc3-storyboard/orchestrator/submit', {}, 'storyboard'],
    ['Step 5 draw frames', '/api/rc3-frame/orchestrator/submit', { shotIds: ['S01_SH01'] }, 'keyframes'],
    ['Step 5 start drawing', '/api/rc3-frame/orchestrator/start', {}, 'keyframes'],
    ['Step 6 plan the video', '/api/rc3-video-request/orchestrator/submit', { budgetUsd: 5 }, 'video_plan'],
    ['Step 6 make clips', '/api/rc3-clip/orchestrator/submit', { shotIds: ['S01_SH01'] }, 'clips'],
    ['Step 7 make a music track', '/api/rc3-music/orchestrator/submit', {}, 'music'],
    ['Step 7 export (may lay paid sound)', '/api/rc3-cut/orchestrator/submit', {}, 'final_export'],
    ['Abilities: draw an effect picture', '/api/rc3-world/orchestrator', { action: 'abilities', decision: 'draw_effect' }, 'image_draw'],
    ['Step 3: cut crops from a pinned picture', '/api/rc4-picture-pins/crops', { action: 'cut', force: true }, 'picture_crop'],
  ])('%s', (_label, path, body, kind) => {
    expect(post(path, body as Record<string, unknown>)).toBe(kind);
  });

  it.each([
    ['approving a script', '/api/rc3-approvals/script', {}],
    ['reading world sheets', '/api/rc3-world/orchestrator', { action: 'stateSheets', decision: 'skip' }],
    ['choosing a viewpoint (nothing is generated)', '/api/rc3-direction/orchestrator/viewpoint', {}],
    ['restoring an earlier frame', '/api/rc3-frame/orchestrator/restore', {}],
    ['continuing after review', '/api/rc3-review/orchestrator/continue', {}],
    ['stopping a frame job', '/api/rc3-frame/orchestrator/cancel', {}],
    ['accepting an export', '/api/rc3-cut/orchestrator/accept', {}],
    ['describing a background view', '/api/rc3-world/orchestrator', { action: 'backgroundViews', decision: 'describe' }],
    ['approving an ability', '/api/rc3-world/orchestrator', { action: 'abilities', decision: 'approve' }],
    ['deciding on cut crops', '/api/rc4-picture-pins/crops', { action: 'decide', decision: 'approved' }],
    ['sending the whole picture', '/api/rc4-picture-pins/crops', { action: 'whole' }],
  ])('stays free: %s', (_label, path, body) => {
    expect(post(path, body as Record<string, unknown>)).toBeNull();
  });

  it('counts every clip a Generate chain makes, and never says 1 for a chain', () => {
    expect(matchPaidRequest('/api/rc3-clip/orchestrator/submit', 'POST', JSON.stringify({ shotId: 'S1', chain: true, chainCount: 7 }))?.quantity).toBe(7);
    expect(matchPaidRequest('/api/rc3-clip/orchestrator/submit', 'POST', JSON.stringify({ shotId: 'S1', chain: true }))?.quantity ?? null).toBeNull();
    expect(matchPaidRequest('/api/rc3-clip/orchestrator/submit', 'POST', JSON.stringify({ shotId: 'S1', chain: false }))?.quantity).toBe(1);
    // What the page worked out from the server's rate: one figure, and the most when a line may need more tries.
    const priced = (extra: object) => matchPaidRequest('/api/rc3-clip/orchestrator/submit', 'POST', JSON.stringify({ shotId: 'S1', ...extra }));
    expect(priced({ estimateUsd: 0.5, estimateMaxUsd: 1.5 })).toMatchObject({ estimateUsd: 0.5, estimateMaxUsd: 1.5 });
    expect(priced({ estimateUsd: 0.5, estimateMaxUsd: 0.5 })).not.toHaveProperty('estimateMaxUsd');
    expect(priced({})?.estimateUsd).toBeNull();
    // Changing a plan's limit makes nothing, so it is not asked about.
    expect(matchPaidRequest('/api/rc3-video-request/orchestrator/budget', 'PUT', JSON.stringify({ budgetUsd: 20 }))).toBeNull();
  });

  it('prices a place drawn as a job like the sheet, and only for Step 3 (#1161)', () => {
    const place = matchPaidRequest('/api/bg/orchestrator/submit', 'POST', JSON.stringify({ projectId: 'p', bgId: 'L1', source: 'rc3' }));
    expect(place).toMatchObject({ kind: 'sheet_draw', estimateUsd: PAID_ESTIMATE_USD.sheet });
    expect(matchPaidRequest('/api/bg/orchestrator/submit', 'POST', JSON.stringify({ projectId: 'p', bgId: 'L1' }))?.estimateUsd).toBeNull();
  });

  it('prices pictures by the model the project draws with (#1200)', () => {
    const frames = () => matchPaidRequest('/api/rc3-frame/orchestrator/start', 'POST', JSON.stringify({ shotIds: ['a', 'b'] }));
    const sheet = () => matchPaidRequest('/api/prop-design/orchestrator/submit', 'POST', JSON.stringify({ propId: 'A', category: 'character' }));
    const config = { frameUsd: 0.07, imageModels: { default: 'seedream', seedream: true, frameUsd: { seedream: 0.07, seedream_5_5: 0.13, openai: 0.1, nano_banana: 0.17 } } };
    try {
      setPicturePrices(config, 'openai');
      expect(frames()?.estimateUsd).toBe(0.2);
      expect(sheet()).toMatchObject({ estimateUsd: 0.08, estimateMaxUsd: 0.16 });
      setPicturePrices(config, 'nano_banana');
      expect(sheet()).toMatchObject({ estimateUsd: 0.34, estimateMaxUsd: 0.4 });
      setPicturePrices(config, 'seedream_5_5');
      expect(frames()?.estimateUsd).toBe(0.26);
      expect(sheet()).toMatchObject({ estimateUsd: 0.1, estimateMaxUsd: 0.2 });
      // No choice saved: the server's own model. Seedream has one fixed price, so no "at most".
      setPicturePrices(config);
      expect(frames()?.estimateUsd).toBe(0.14);
      expect(sheet()?.estimateUsd).toBe(0.08);
      expect(sheet()).not.toHaveProperty('estimateMaxUsd');
      // The server cannot say, or another project type: the higher figures, whatever is saved.
      setPicturePrices(null, 'seedream');
      expect(frames()?.estimateUsd).toBe(0.34);
      expect(sheet()).toMatchObject({ estimateUsd: 0.16, estimateMaxUsd: 0.4 });
    } finally {
      setPicturePrices(null);
    }
  });

  it('gives each Step 3 sheet its own duplicate key', () => {
    const key = (path: string, body: Record<string, unknown>) => matchPaidRequest(path, 'POST', JSON.stringify(body))?.dedupeKey;
    const a = key('/api/prop-design/orchestrator/submit', { projectId: 'p', propId: 'A', prompt: 'x' });
    const b = key('/api/prop-design/orchestrator/submit', { projectId: 'p', propId: 'B', prompt: 'x' });
    expect(a).toBeTruthy();
    expect(a).not.toBe(b);
    expect(a).toBe(key('/api/prop-design/orchestrator/submit', { projectId: 'p', propId: 'A', prompt: 'other words' }));
    // #1161: a place drawn as a job is its own item too.
    expect(key('/api/bg/orchestrator/submit', { projectId: 'p', bgId: 'L1', source: 'rc3' })).not.toBe(
      key('/api/bg/orchestrator/submit', { projectId: 'p', bgId: 'L2', source: 'rc3' })
    );
    expect(key('/api/generate_bg_sheet/generate-image', { projectId: 'p', backgroundId: 'L1', prompt: 'x' })).not.toBe(
      key('/api/generate_bg_sheet/generate-image', { projectId: 'p', backgroundId: 'L2', prompt: 'x' })
    );
  });

  it('asks before an export unless the server said it is free', () => {
    const asked = (body: object) => matchPaidRequest('/api/rc3-cut/orchestrator/submit', 'POST', JSON.stringify(body));
    expect(asked({ free: true })).toBeNull();
    expect(asked({ free: false })).toMatchObject({ kind: 'final_export' });
    expect(asked({})).toMatchObject({ kind: 'final_export' });
  });

  it('never gates saving the Step 7 timeline (nothing is made)', () => {
    expect(matchPaidRequest('/api/rc3-cut/orchestrator/timeline', 'PUT', JSON.stringify({ timelineEdit: {} }))).toBeNull();
    expect(post('/api/rc3-cut/orchestrator/timeline', {})).toBeNull();
  });

  it('never gates a read', () => {
    expect(matchPaidRequest('/api/rc3-script/orchestrator/submit', 'GET', undefined)).toBeNull();
  });

  it('counts frames and prices them; carries the video budget as the cap', () => {
    const frames = matchPaidRequest('/api/rc3-frame/orchestrator/submit', 'POST', JSON.stringify({ shotIds: ['a', 'b', 'c'] }));
    expect(frames).toMatchObject({ quantity: 3, estimateUsd: 0.51 });
    const plan = matchPaidRequest('/api/rc3-video-request/orchestrator/submit', 'POST', JSON.stringify({ budgetUsd: 4 }));
    expect(plan?.capUsd).toBe(4);
  });

  it('asks before a finished film is shown to the first viewer', () => {
    expect(matchPaidRequest('/api/rc3-cut/orchestrator/first-viewer', 'POST', JSON.stringify({ jobId: 'c1', durationSec: 94 }))).toMatchObject({
      kind: 'first_viewer',
      estimateUsd: 0.29,
    });
  });

  it('asks before working out the places and before drawing them, and never for a correction', () => {
    const asked = (path: string, body: unknown) => matchPaidRequest(path, 'POST', JSON.stringify(body));
    expect(asked('/api/rc3-place-plan', { projectId: 'p1' })).toMatchObject({ kind: 'place_plan', estimateUsd: 0.2, projectId: 'p1' });
    const drawn = (place: string) => asked('/api/rc3-place-plan/pictures', { projectId: 'p1', place, count: 4, estimateUsd: 0.28 });
    expect(drawn('L1')).toMatchObject({ kind: 'place_pictures', quantity: 4, estimateUsd: 0.28 });
    expect(drawn('L1')?.dedupeKey).not.toBe(drawn('L2')?.dedupeKey);
    expect(matchPaidRequest('/api/rc3-place-plan', 'PATCH', JSON.stringify({ projectId: 'p1' }))).toBeNull();
    expect(matchPaidRequest('/api/rc3-place-plan?projectId=p1', 'GET', undefined)).toBeNull();
  });
});
