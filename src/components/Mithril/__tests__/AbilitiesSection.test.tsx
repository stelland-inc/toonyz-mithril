// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3AbilityProfile } from '@/lib/rc3/rc3World';

const callRc3World = vi.fn();

vi.mock('@/lib/rc3/rc3World', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/rc3/rc3World')>()),
  callRc3World: (...args: unknown[]) => callRc3World(...args),
}));

import AbilitiesSection from '../AbilitiesSection';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

// Romanized owner names here; the real profiles carry the glossary's Korean names.
const FIRE: Rc3AbilityProfile = {
  abilityId: 'abl_fire', ownerName: 'Narin', ownerKey: 'Narin', name: 'fire manipulation', look: 'orange-white flame',
  description: '', limits: 'not in rain', powerLevel: 2, initiallyAvailable: true, sourceRefs: ['P0012'],
  status: 'draft', evidenceStatus: 'source', effectImageRef: 'https://cdn/fire.png', effectLook: 'old flame',
};

function show() {
  return render(
    <LanguageProvider>
      <AbilitiesSection projectId="p1" />
    </LanguageProvider>
  );
}

beforeEach(() => {
  callRc3World.mockReset();
  callRc3World.mockImplementation(async (_action: string, body: { decision?: string }) => {
    if (body.decision === 'list') return { profiles: [FIRE], costUsd: 0.039 };
    if (body.decision === 'candidates') {
      return { candidates: [{ ownerName: 'Narin', name: 'spirit contract', description: 'bound to a fire spirit', evidenceStatus: 'source', quote: null }] };
    }
    return {};
  });
});
afterEach(cleanup);

describe('AbilitiesSection (W7)', () => {
  it('lists each ability with its look, status and a stale effect', async () => {
    show();
    const row = await screen.findByTestId('ability-abl_fire');
    expect(row.textContent).toContain('Narin: fire manipulation');
    expect(row.textContent).toContain('orange-white flame');
    expect(row.textContent).toContain(t('abilities_status_draft'));
    expect(row.textContent).toContain(t('abilities_effect_stale'));
    expect(screen.getByTestId('ability-draw-abl_fire').textContent).toBe(interpolate(t('abilities_draw'), { cost: '0.04' }));
  });

  it('saves a new ability with its sources, and approves and draws through the backend', async () => {
    show();
    await screen.findByTestId('ability-abl_fire');
    fireEvent.change(screen.getByTestId('ability-owner'), { target: { value: 'Eunho' } });
    fireEvent.change(screen.getByTestId('ability-name'), { target: { value: 'flight' } });
    fireEvent.change(screen.getByTestId('ability-look'), { target: { value: 'white wings of light' } });
    fireEvent.change(screen.getByTestId('ability-sources'), { target: { value: 'P0040, P0041' } });
    fireEvent.click(screen.getByTestId('ability-save'));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenCalledWith('abilities', {
        projectId: 'p1', decision: 'save', abilityId: undefined,
        profile: { ownerName: 'Eunho', name: 'flight', look: 'white wings of light', description: '', limits: '', powerLevel: null,
          initiallyAvailable: true, sourceRefs: ['P0040', 'P0041'] },
      })
    );
    fireEvent.click(screen.getByTestId('ability-approve-abl_fire'));
    await waitFor(() => expect(callRc3World).toHaveBeenCalledWith('abilities', { projectId: 'p1', decision: 'approve', abilityId: 'abl_fire' }));
    fireEvent.click(screen.getByTestId('ability-draw-abl_fire'));
    await waitFor(() => expect(callRc3World).toHaveBeenCalledWith('abilities', { projectId: 'p1', decision: 'draw_effect', abilityId: 'abl_fire' }));
  });

  it('edits an existing ability and pre-fills one from a suggestion', async () => {
    show();
    fireEvent.click(await screen.findByTestId('ability-edit-abl_fire'));
    expect((screen.getByTestId('ability-limits') as HTMLInputElement).value).toBe('not in rain');
    expect((screen.getByTestId('ability-sources') as HTMLInputElement).value).toBe('P0012');
    fireEvent.click(screen.getByTestId('ability-save'));
    await waitFor(() => expect(callRc3World.mock.calls.some(([, body]) => body.decision === 'save' && body.abilityId === 'abl_fire')).toBe(true));
    fireEvent.click(screen.getByTestId('ability-suggest'));
    fireEvent.click(await screen.findByTestId('ability-use-candidate-0'));
    expect((screen.getByTestId('ability-name') as HTMLInputElement).value).toBe('spirit contract');
    expect((screen.getByTestId('ability-description') as HTMLInputElement).value).toBe('bound to a fire spirit');
  });

  it('says when a draw fails', async () => {
    show();
    await screen.findByTestId('ability-abl_fire');
    callRc3World.mockRejectedValueOnce(new Error('quota'));
    fireEvent.click(screen.getByTestId('ability-draw-abl_fire'));
    expect((await screen.findByTestId('abilities-error')).textContent).toBe(t('abilities_draw_failed'));
  });
});
