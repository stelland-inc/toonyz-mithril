import { describe, expect, it } from 'vitest';

import { canSpeak, entityLabels, spellId } from './entityLabels';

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
