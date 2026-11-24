import { describe, expect, it } from 'vitest';

import { canSpeak, entityLabels, spellId, storyLabels } from './entityLabels';

describe('entityLabels (audit P2.2, UX-13)', () => {
  it('keeps a child and an adult apart when they share a name', () => {
    const labels = entityLabels(
      [
        { entity_id: 'C_NARIN_CHILD', display_name: 'Narin' },
        { entity_id: 'C_NARIN_PRESENT', display_name: 'Narin' },
        { entity_id: 'C_EUNHO', display_name: 'Eunho' },
      ],
      (token) => ({ CHILD: 'as a child', PRESENT: 'now' })[token] ?? token
    );
    expect(labels).toEqual({ C_NARIN_CHILD: 'Narin (as a child)', C_NARIN_PRESENT: 'Narin (now)', C_EUNHO: 'Eunho' });
  });

  it('never shows a raw id', () => {
    expect(entityLabels([{ entity_id: 'C_BAEK_EUNHO_CHILD' }])).toEqual({ C_BAEK_EUNHO_CHILD: 'Baek Eunho Child' });
    expect(spellId('L_NARIN_STUDIO_APARTMENT')).toBe('Narin Studio Apartment');
  });

  it('only characters speak', () => {
    expect(['C_NARIN', 'P1', 'I_NARIN_PHONE', 'L_HOME'].filter(canSpeak)).toEqual(['C_NARIN', 'P1']);
  });
});

describe('storyLabels (S3-007 R-M1, R-M3)', () => {
  it('labels the story\'s entities and its places by their own names', () => {
    const labels = storyLabels({
      entities: [
        { entity_id: 'C_MINA_CHILD', display_name: 'Mina' },
        { entity_id: 'C_MINA_PRESENT', display_name: 'Mina' },
        { entity_id: 'I_ORB' },
      ],
      locations: [{ location_id: 'L_CAFE', display_name: 'Corner cafe' }, { location_id: 'L_HALL' }, { display_name: 'no id' }],
    });
    expect(labels).toEqual({
      C_MINA_CHILD: 'Mina (child)',
      C_MINA_PRESENT: 'Mina (present)',
      I_ORB: 'Orb',
      L_CAFE: 'Corner cafe',
      L_HALL: 'Hall',
    });
  });

  it('passes the PD\'s variant words to the entities, never to the places', () => {
    const variant = (token: string) => `v:${token}`;
    const labels = storyLabels(
      {
        entities: [{ entity_id: 'C_MINA_CHILD', display_name: 'Mina' }, { entity_id: 'C_MINA_PRESENT', display_name: 'Mina' }],
        locations: [{ location_id: 'L_A_CHILD', display_name: 'Room' }, { location_id: 'L_B_CHILD', display_name: 'Room' }],
      },
      variant
    );
    expect(labels.C_MINA_CHILD).toBe('Mina (v:CHILD)');
    expect(labels.L_A_CHILD).toBe('Room (child)');
  });

  it('is empty for a run without a story pack', () => {
    expect(storyLabels(null)).toEqual({});
    expect(storyLabels({})).toEqual({});
  });
});
