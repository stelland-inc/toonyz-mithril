import { describe, it, expect } from 'vitest';
import { parseVideoPrompt, composeVideoPrompt } from './videoPromptFields';

describe('parseVideoPrompt', () => {
  it('splits the DirectionAnalysis format into fields', () => {
    const p = parseVideoPrompt(
      'Action: He strikes the crimson heart. Camera: Slow push in. Setting: A ruined temple. Style & Mood: Dark, tense. Audio: Seol: I told you no.',
    );
    expect(p.labelled).toBe(true);
    expect(p.fields.action).toBe('He strikes the crimson heart.');
    expect(p.fields.camera).toBe('Slow push in.');
    expect(p.fields.direction).toBe('A ruined temple.');
    expect(p.fields.style).toBe('Dark, tense.');
    expect(p.fields.dialogue).toBe('Seol: I told you no.');
  });

  it('keeps an unlabelled prompt as one action field', () => {
    const p = parseVideoPrompt('A woman walks down a quiet alley at dusk.');
    expect(p.labelled).toBe(false);
    expect(p.fields.action).toBe('A woman walks down a quiet alley at dusk.');
  });

  it('reads legacy Dynamic / Static descriptions as camera and direction', () => {
    const p = parseVideoPrompt('Style & Mood: Calm. Dynamic Description: Handheld. Static Description: A kitchen.');
    expect(p.fields.camera).toBe('Handheld.');
    expect(p.fields.direction).toBe('A kitchen.');
    expect(p.fields.style).toBe('Calm.');
  });

  it('reads Korean labels', () => {
    const p = parseVideoPrompt('액션: 과격하게 친다. 카메라 무빙: 천천히 다가감. 대사: 내가 아니랬잖아');
    expect(p.lang).toBe('ko');
    expect(p.fields.action).toBe('과격하게 친다.');
    expect(p.fields.camera).toBe('천천히 다가감.');
    expect(p.fields.dialogue).toBe('내가 아니랬잖아');
  });

  it('keeps text before the first label', () => {
    const p = parseVideoPrompt('Cinematic 2D. Action: He runs.');
    expect(p.lead).toBe('Cinematic 2D.');
    expect(p.fields.action).toBe('He runs.');
  });
});

describe('composeVideoPrompt', () => {
  it('rebuilds a prompt from fields, skipping empty ones', () => {
    const text = composeVideoPrompt({ action: 'He runs.', camera: 'Tracking shot.', angle: '30 degrees low', characters: '', dialogue: '', style: 'Tense', direction: '' });
    expect(text).toBe('Action: He runs. Camera: Tracking shot. Camera Angle: 30 degrees low Style & Mood: Tense');
  });

  it('round-trips a labelled prompt', () => {
    const original = 'Action: He strikes it. Camera: Push in. Setting: A temple. Style & Mood: Dark.';
    const p = parseVideoPrompt(original);
    expect(composeVideoPrompt(p.fields, { lead: p.lead, lang: p.lang })).toBe(original);
  });

  it('writes Korean labels when editing Korean text', () => {
    expect(composeVideoPrompt({ action: '친다', camera: '', angle: '', characters: '', dialogue: '', style: '', direction: '' }, { lang: 'ko' })).toBe('액션: 친다');
  });
});

describe('beat-format prompts (#923)', () => {
  const beatPrompt = [
    'Moonlit castle courtyard, one continuous shot.',
    '[0s] The swordsman raises the blade.',
    '[2s] He lunges and the blade strikes the guard.',
    'Camera: fixed low angle, 35mm',
    'Light: Warm lantern key from frame-left.',
    'Style: hard teal light',
    'Avoid: cuts, camera shake, flickering light',
  ].join('\n');

  it('splits setting, beats, camera, light, style and avoid into their own fields', () => {
    const p = parseVideoPrompt(beatPrompt);
    expect(p.format).toBe('beats');
    expect(p.fields.direction).toBe('Moonlit castle courtyard');
    expect(p.fields.action).toBe('[0s] The swordsman raises the blade.\n[2s] He lunges and the blade strikes the guard.');
    expect(p.fields.camera).toBe('fixed low angle, 35mm');
    expect(p.fields.light).toBe('Warm lantern key from frame-left.');
    expect(p.fields.style).toBe('hard teal light');
    expect(p.fields.avoid).toBe('cuts, camera shake, flickering light');
  });

  it('round-trips unchanged', () => {
    const p = parseVideoPrompt(beatPrompt);
    expect(composeVideoPrompt(p.fields, { lead: p.lead, lang: p.lang, format: p.format })).toBe(beatPrompt);
  });

  it('keeps the line structure when a character is added from the tag row', () => {
    const p = parseVideoPrompt(beatPrompt);
    const next = composeVideoPrompt({ ...p.fields, characters: 'C_SEOL' }, { lead: p.lead, lang: p.lang, format: p.format });
    const lines = next.split('\n');
    expect(lines[0]).toBe('Moonlit castle courtyard, one continuous shot.');
    expect(lines).toContain('Characters: C_SEOL');
    expect(lines[lines.length - 1]).toBe('Avoid: cuts, camera shake, flickering light');
  });

  it('reads plain ordered beats and a header-only setting', () => {
    const p = parseVideoPrompt('One continuous shot.\nShe looks up.\nShe smiles.\nAvoid: cuts');
    expect(p.format).toBe('beats');
    expect(p.fields.direction).toBe('');
    expect(p.fields.action).toBe('She looks up.\nShe smiles.');
    expect(composeVideoPrompt(p.fields, { lead: p.lead, lang: p.lang, format: p.format })).toBe('One continuous shot.\nShe looks up.\nShe smiles.\nAvoid: cuts');
  });

  it('reads a Korean reading of a beat prompt', () => {
    const p = parseVideoPrompt('달빛 비치는 성 안뜰, 하나의 연속 샷.\n검사가 칼을 든다.\n조명: 따뜻한 등불\n피할 것: 컷 전환');
    expect(p.format).toBe('beats');
    expect(p.lang).toBe('ko');
    expect(p.fields.direction).toBe('달빛 비치는 성 안뜰');
    expect(p.fields.light).toBe('따뜻한 등불');
    expect(p.fields.avoid).toBe('컷 전환');
  });

  it('leaves single-line labelled prompts on the legacy format', () => {
    expect(parseVideoPrompt('Action: He runs. Camera: Push in. Avoid: blur').format).toBe('labelled');
  });
});
