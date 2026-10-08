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
