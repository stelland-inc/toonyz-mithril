import { describe, expect, it } from 'vitest';
import {
  buildCharacterIdentitySheetPrompt,
  getCharacterDesignSheetPrompt,
  getCharacterSheetFromRecordPrompt,
} from '../../PropDesigner/types';

// #1097 D9: the hidden-face layout of the character sheet. The other branch is held by step3Regression.
const base = { name: 'Mina', description: 'Short black hair, a grey coat.', genre: 'Fantasy' };

describe.each([
  ['default', {}],
  ['textFree', { textFree: true }],
  ['identityAnchor', { identityAnchor: true }],
  ['both', { identityAnchor: true, textFree: true }],
])('hidden-face sheet (%s)', (_name, flags) => {
  const hidden = buildCharacterIdentitySheetPrompt({ ...base, ...flags, faceHidden: true });
  const shown = buildCharacterIdentitySheetPrompt({ ...base, ...flags });

  it('false or absent is today\'s string', () => {
    expect(buildCharacterIdentitySheetPrompt({ ...base, ...flags, faceHidden: false })).toBe(shown);
  });

  it('asks for no face close-ups or mouth shapes', () => {
    expect(hidden).not.toContain('face close-ups');
    expect(hidden).not.toContain('mouth shapes');
    expect(hidden).not.toContain('Row four');
    expect(hidden).toContain('Row two, five head-and-shoulders views');
    expect(hidden).toContain('Row three, four full-body motion poses');
  });

  it('names no face features and drops the rim-light line', () => {
    expect(hidden).toContain('This character\'s face is NEVER shown');
    expect(hidden).not.toContain('No rim light.');
    expect(hidden).not.toContain('Face shape');
    expect(hidden).not.toMatch(/eye color/);
    expect(hidden).not.toContain('facial features, outfit');
    expect(hidden).toContain('Keep hair, outfit, and proportions identical across every panel.');
  });

  it('the face-never-shown line follows the lighting line', () => {
    expect(hidden).toContain('no visible walls. This character\'s face is NEVER shown');
  });

  it('asks the identity anchor for no facial features', () => {
    // The only "facial features" left is the face-never-shown line's own "no facial features".
    expect(hidden.split('facial features').length - 1).toBe(1);
    expect(hidden).toContain('no facial features in any panel');
    if ('identityAnchor' in flags) expect(hidden).toContain('PRIMARY reference for hair style, hair color, and build');
  });
});

// #1097 D9: the whole hidden-face string, pinned per flag combination, so a wording change anywhere in it shows here.
describe('hidden-face sheet goldens', () => {
  it('default', () => {
    expect(buildCharacterIdentitySheetPrompt({ ...base, faceHidden: true })).toMatchInlineSnapshot(`"The first image is the page to draw on: one clean, unbroken neutral mid-grey page. Everything you draw sits directly on it, and it stays unbroken mid-grey behind every panel. 2d anime character reference panels for "Mina", drawn on one continuous unbroken mid-grey page. Every panel floats directly on that shared mid-grey page, separated from its neighbours by empty grey space alone. Light every panel with soft directional light, no hard shadows and no blown highlights. No studio, no equipment, no visible walls. This character's face is NEVER shown: draw no eyes, no nose, no mouth, no facial features in any panel. Hairstyle, hair color, and outfit come only from the character description below. Any other image is a generic pose and proportion guide — use it for posing and framing only, and do not copy its face, clothing, or colors. Style reference images inform art style only: line weight, coloring method, shading, and color palette. Never take the hairstyle, outfit, or body proportions of any character shown in them. Drawing the character from a style reference is a failure. Row one, a turnaround of the same character in one consistent outfit and proportions, each framed from the neck down with the head cropped out and both hands empty: front, left side, right side, back, and a solid black silhouette. The left-side view faces left and the right-side view faces right, facing opposite directions. Row two, five head-and-shoulders views from different angles (front, three-quarter left, three-quarter right, slightly from below, slightly from above); in every one the face is lost in bright white backlight glare, only the outline of the hair readable. Row three, four full-body motion poses with both hands empty — walking, running, sitting, jumping — followed by the same standing pose full body under three lighting conditions: daylight, backlit, night, identical pose, on the same mid-grey page as every other panel, with only the light on the character changing. Label every panel in English only. In the top-right corner, print the words DO NOT CHANGE followed by: hair color and core costume design (ornaments, patterns, signature colors). Keep hair, outfit, and proportions identical across every panel. Short black hair, a grey coat. Fantasy."`);
  });
  it('textFree', () => {
    expect(buildCharacterIdentitySheetPrompt({ ...base, textFree: true, faceHidden: true })).toMatchInlineSnapshot(`"The first image is the page to draw on: one clean, unbroken neutral mid-grey page. Everything you draw sits directly on it, and it stays unbroken mid-grey behind every panel. 2d anime character reference panels for "Mina", drawn on one continuous unbroken mid-grey page. Every panel floats directly on that shared mid-grey page, separated from its neighbours by empty grey space alone. Light every panel with soft directional light, no hard shadows and no blown highlights. No studio, no equipment, no visible walls. This character's face is NEVER shown: draw no eyes, no nose, no mouth, no facial features in any panel. Hairstyle, hair color, and outfit come only from the character description below. Any other image is a generic pose and proportion guide — use it for posing and framing only, and do not copy its face, clothing, or colors. Style reference images inform art style only: line weight, coloring method, shading, and color palette. Never take the hairstyle, outfit, or body proportions of any character shown in them. Drawing the character from a style reference is a failure. Row one, a turnaround of the same character in one consistent outfit and proportions, each framed from the neck down with the head cropped out and both hands empty: front, left side, right side, back, and a solid black silhouette. The left-side view faces left and the right-side view faces right, facing opposite directions. Row two, five head-and-shoulders views from different angles (front, three-quarter left, three-quarter right, slightly from below, slightly from above); in every one the face is lost in bright white backlight glare, only the outline of the hair readable. Row three, four full-body motion poses with both hands empty — walking, running, sitting, jumping — followed by the same standing pose full body under three lighting conditions: daylight, backlit, night, identical pose, on the same mid-grey page as every other panel, with only the light on the character changing. The page holds only the drawn panels. Keep hair, outfit, and proportions identical across every panel. Short black hair, a grey coat. Fantasy."`);
  });
  it('identityAnchor', () => {
    expect(buildCharacterIdentitySheetPrompt({ ...base, identityAnchor: true, faceHidden: true })).toMatchInlineSnapshot(`"The first image is the page to draw on: one clean, unbroken neutral mid-grey page. Everything you draw sits directly on it, and it stays unbroken mid-grey behind every panel. 2d anime character reference panels for "Mina", drawn on one continuous unbroken mid-grey page. Every panel floats directly on that shared mid-grey page, separated from its neighbours by empty grey space alone. Light every panel with soft directional light, no hard shadows and no blown highlights. No studio, no equipment, no visible walls. This character's face is NEVER shown: draw no eyes, no nose, no mouth, no facial features in any panel. Hairstyle, hair color, and outfit come only from the character description below. Any other image is a generic pose and proportion guide — use it for posing and framing only, and do not copy its face, clothing, or colors. Style reference images inform art style only: line weight, coloring method, shading, and color palette. Never take the hairstyle, outfit, or body proportions of any character shown in them. Drawing the character from a style reference is a failure. Use the supplied identity anchor image as the PRIMARY reference for hair style, hair color, and build — it is this character's canonical appearance. Take nothing of its face. The style-only rule still applies to every other image. Row one, a turnaround of the same character in one consistent outfit and proportions, each framed from the neck down with the head cropped out and both hands empty: front, left side, right side, back, and a solid black silhouette. The left-side view faces left and the right-side view faces right, facing opposite directions. Row two, five head-and-shoulders views from different angles (front, three-quarter left, three-quarter right, slightly from below, slightly from above); in every one the face is lost in bright white backlight glare, only the outline of the hair readable. Row three, four full-body motion poses with both hands empty — walking, running, sitting, jumping — followed by the same standing pose full body under three lighting conditions: daylight, backlit, night, identical pose, on the same mid-grey page as every other panel, with only the light on the character changing. Label every panel in English only. In the top-right corner, print the words DO NOT CHANGE followed by: hair color and core costume design (ornaments, patterns, signature colors). Keep hair, outfit, and proportions identical across every panel. Short black hair, a grey coat. Fantasy."`);
  });
  it('identityAnchor and textFree', () => {
    expect(
      buildCharacterIdentitySheetPrompt({ ...base, identityAnchor: true, textFree: true, faceHidden: true })
    ).toMatchInlineSnapshot(`"The first image is the page to draw on: one clean, unbroken neutral mid-grey page. Everything you draw sits directly on it, and it stays unbroken mid-grey behind every panel. 2d anime character reference panels for "Mina", drawn on one continuous unbroken mid-grey page. Every panel floats directly on that shared mid-grey page, separated from its neighbours by empty grey space alone. Light every panel with soft directional light, no hard shadows and no blown highlights. No studio, no equipment, no visible walls. This character's face is NEVER shown: draw no eyes, no nose, no mouth, no facial features in any panel. Hairstyle, hair color, and outfit come only from the character description below. Any other image is a generic pose and proportion guide — use it for posing and framing only, and do not copy its face, clothing, or colors. Style reference images inform art style only: line weight, coloring method, shading, and color palette. Never take the hairstyle, outfit, or body proportions of any character shown in them. Drawing the character from a style reference is a failure. Use the supplied identity anchor image as the PRIMARY reference for hair style, hair color, and build — it is this character's canonical appearance. Take nothing of its face. The style-only rule still applies to every other image. Row one, a turnaround of the same character in one consistent outfit and proportions, each framed from the neck down with the head cropped out and both hands empty: front, left side, right side, back, and a solid black silhouette. The left-side view faces left and the right-side view faces right, facing opposite directions. Row two, five head-and-shoulders views from different angles (front, three-quarter left, three-quarter right, slightly from below, slightly from above); in every one the face is lost in bright white backlight glare, only the outline of the hair readable. Row three, four full-body motion poses with both hands empty — walking, running, sitting, jumping — followed by the same standing pose full body under three lighting conditions: daylight, backlit, night, identical pose, on the same mid-grey page as every other panel, with only the light on the character changing. The page holds only the drawn panels. Keep hair, outfit, and proportions identical across every panel. Short black hair, a grey coat. Fantasy."`);
  });
});

describe('hidden-face wrappers', () => {
  it('pass faceHidden through and default to the same string without it', () => {
    const prop = { name: 'Mina', description: 'Short black hair' };
    expect(getCharacterDesignSheetPrompt(prop, 'Fantasy', 'anime', false, true, true)).toBe(
      buildCharacterIdentitySheetPrompt({
        name: 'Mina', description: 'Short black hair.', genre: 'Fantasy', identityAnchor: false, textFree: true, faceHidden: true,
      })
    );
    expect(getCharacterDesignSheetPrompt(prop, 'Fantasy', 'anime')).not.toContain('NEVER shown');
    expect(getCharacterSheetFromRecordPrompt('Mina', 'grey coat', 'Fantasy', false, true, true)).toContain('NEVER shown');
    expect(getCharacterSheetFromRecordPrompt('Mina', 'grey coat', 'Fantasy', false, true)).not.toContain('NEVER shown');
  });
});
