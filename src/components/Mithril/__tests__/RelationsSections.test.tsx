// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';

const callRc3World = vi.fn();

vi.mock('@/lib/rc3/rc3World', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/rc3/rc3World')>()),
  callRc3World: (...args: unknown[]) => callRc3World(...args),
}));

import { IdentityStatesSection, RelationshipsSection } from '../RelationsSections';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

// Romanized names here; the real profiles carry the glossary's Korean names.
const MOTHER = {
  relationshipId: 'rel_1', fromName: 'Sujin', toName: 'Narin', fromKey: 'Sujin', toKey: 'Narin', type: 'parent',
  inverse: 'child', label: 'mom', dynamics: 'protective', sourceRefs: [], status: 'draft', evidenceStatus: 'pd',
};
const FOX = {
  stateId: 'ids_1', ownerName: 'Narin', ownerKey: 'Narin', kind: 'possession', label: 'possessed by the fox spirit',
  look: 'eyes amber', voiceId: 'v-fox', sourceRefs: [], status: 'draft', evidenceStatus: 'pd',
};

function show(node: React.ReactNode) {
  return render(<LanguageProvider>{node}</LanguageProvider>);
}

beforeEach(() => {
  callRc3World.mockReset();
  callRc3World.mockImplementation(async (action: string, body: { decision?: string }) => {
    if (body.decision === 'list') return action === 'relationships' ? { relationships: [MOTHER] } : { identityStates: [FOX] };
    if (body.decision === 'candidates') {
      return { candidates: [{ fromName: 'Sujin', toName: 'Narin', type: 'parent', label: 'mother', dynamics: 'warm', evidenceStatus: '', quote: null }] };
    }
    return {};
  });
});
afterEach(cleanup);

describe('RelationshipsSection (W8)', () => {
  it('lists, saves, approves and suggests relationships through the backend', async () => {
    show(<RelationshipsSection projectId="p1" />);
    const row = await screen.findByTestId('relationship-rel_1');
    expect(row.textContent).toContain('Sujin → Narin');
    expect(row.textContent).toContain('parent (mom)');
    fireEvent.click(screen.getByTestId('relationship-approve-rel_1'));
    await waitFor(() => expect(callRc3World).toHaveBeenCalledWith('relationships', { projectId: 'p1', decision: 'approve', relationshipId: 'rel_1' }));
    fireEvent.change(screen.getByTestId('relationship-from'), { target: { value: 'Yura' } });
    fireEvent.change(screen.getByTestId('relationship-to'), { target: { value: 'Narin' } });
    fireEvent.change(screen.getByTestId('relationship-type'), { target: { value: 'sibling' } });
    fireEvent.change(screen.getByTestId('relationship-sources'), { target: { value: 'P0003' } });
    fireEvent.click(screen.getByTestId('relationship-save'));
    await waitFor(() =>
      expect(callRc3World).toHaveBeenCalledWith('relationships', {
        projectId: 'p1', decision: 'save',
        profile: { fromName: 'Yura', toName: 'Narin', type: 'sibling', label: '', dynamics: '', sourceRefs: ['P0003'] },
      })
    );
    fireEvent.click(screen.getByTestId('relationship-suggest'));
    fireEvent.click(await screen.findByTestId('relationship-use-candidate-0'));
    expect((screen.getByTestId('relationship-label') as HTMLInputElement).value).toBe('mother');
    expect((screen.getByTestId('relationship-dynamics') as HTMLInputElement).value).toBe('warm');
  });
});

describe('IdentityStatesSection (W8)', () => {
  it('lists, saves and approves identity states, and says when saving fails', async () => {
    show(<IdentityStatesSection projectId="p1" />);
    const row = await screen.findByTestId('identity-state-ids_1');
    expect(row.textContent).toContain('Narin: possessed by the fox spirit');
    expect(row.textContent).toContain('possession · eyes amber');
    expect(row.textContent).toContain('v-fox');
    fireEvent.click(screen.getByTestId('identity-state-approve-ids_1'));
    await waitFor(() => expect(callRc3World).toHaveBeenCalledWith('identityStates', { projectId: 'p1', decision: 'approve', stateId: 'ids_1' }));
    fireEvent.change(screen.getByTestId('identity-state-owner'), { target: { value: 'Eunho' } });
    fireEvent.change(screen.getByTestId('identity-state-kind'), { target: { value: 'disguise' } });
    fireEvent.change(screen.getByTestId('identity-state-label'), { target: { value: 'disguised as a guard' } });
    fireEvent.change(screen.getByTestId('identity-state-look'), { target: { value: 'guard uniform, cap low' } });
    callRc3World.mockRejectedValueOnce(new Error('denied'));
    fireEvent.click(screen.getByTestId('identity-state-save'));
    expect((await screen.findByTestId('identity-states-error')).textContent).toBe(t('relations_save_failed'));
    expect(callRc3World).toHaveBeenCalledWith('identityStates', {
      projectId: 'p1', decision: 'save',
      profile: { ownerName: 'Eunho', kind: 'disguise', label: 'disguised as a guard', look: 'guard uniform, cap low', voiceId: '', sourceRefs: [] },
    });
  });
});
