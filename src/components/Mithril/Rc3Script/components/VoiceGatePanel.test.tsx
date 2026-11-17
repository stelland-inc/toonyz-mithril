// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3VideoPlan } from '../../services/firestore/types';
import { VoiceGatePanel } from './VoiceGatePanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(cleanup);

const draft = { speaker: 'P1', status: 'draft' as const, characterKey: 'name:narin', docId: 'd1', version: 3, voiceId: 'v1' };

function renderGate(gate: Rc3VideoPlan['voiceGate']) {
  return render(
    <LanguageProvider>
      <VoiceGatePanel projectId="p1" runId="run-1" gate={gate} />
    </LanguageProvider>
  );
}

describe('VoiceGatePanel (audit P1.6)', () => {
  it('lists the blocked speakers and acknowledges the drafts at their version', async () => {
    fetchMock.mockResolvedValueOnce({ ok: true, json: async () => ({ voiceAcknowledged: {} }) });
    renderGate({ speakers: ['P1'], blocked: [draft] });
    expect(screen.getByText(interpolate(t('rc3_voice_gate_draft'), { speaker: 'P1', version: 3 }))).toBeTruthy();
    fireEvent.click(screen.getByText(t('rc3_voice_gate_acknowledge')));
    await waitFor(() => expect(screen.getByText(t('rc3_voice_gate_acknowledged'))).toBeTruthy());
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-voice-bible/orchestrator');
    expect(JSON.parse(init.body)).toMatchObject({
      action: 'acknowledge',
      projectId: 'p1',
      runId: 'run-1',
      profiles: [{ docId: 'd1', version: 3 }],
    });
  });

  it('offers no acknowledgement while a speaker has no voice at all', () => {
    renderGate({
      speakers: ['P1', 'P2'],
      blocked: [draft, { ...draft, speaker: 'P2', status: 'missing', docId: null, version: null, voiceId: null }],
    });
    expect(screen.getByText(interpolate(t('rc3_voice_gate_missing'), { speaker: 'P2' }))).toBeTruthy();
    expect(screen.queryByText(t('rc3_voice_gate_acknowledge'))).toBeNull();
  });

  it('renders nothing when every voice is allowed', () => {
    renderGate({ speakers: ['P1'], blocked: [] });
    expect(screen.queryByTestId('voice-gate')).toBeNull();
  });
});
