// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { RC3_NARRATOR_VOICE, RC3_VOICES, rc3CharacterVoices } from '@/lib/rc3/voices';
import { Rc3VoicePicker } from './Rc3VoicePicker';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

class FakeAudio {
  static instances: FakeAudio[] = [];
  listeners: Record<string, (() => void)[]> = {};
  paused = false;
  constructor(public src: string) {
    FakeAudio.instances.push(this);
  }
  addEventListener(name: string, fn: () => void) {
    (this.listeners[name] ??= []).push(fn);
  }
  play() {
    return Promise.resolve();
  }
  pause() {
    this.paused = true;
  }
  fail() {
    this.listeners.error?.forEach((fn) => fn());
  }
}

const female = rc3CharacterVoices('female')[0];
const male = rc3CharacterVoices('male')[0];
const NONE = { total: 0, lipsync: 0, mux: 0 };

function renderPicker(over: Partial<React.ComponentProps<typeof Rc3VoicePicker>> = {}) {
  const onPick = vi.fn().mockResolvedValue(undefined);
  render(
    <LanguageProvider>
      <Rc3VoicePicker
        variantId="C_A"
        current={{ voiceId: female.id, picked: false }}
        impactOf={() => NONE}
        onPick={onPick}
        {...over}
      />
    </LanguageProvider>
  );
  return { onPick };
}

beforeEach(() => {
  FakeAudio.instances = [];
  vi.stubGlobal('Audio', FakeAudio);
  vi.stubEnv('NEXT_PUBLIC_VIDEOS_CLOUDFRONT', 'cdn.example');
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe('Rc3VoicePicker', () => {
  it('shows the automatic voice as Auto and a pick as Picked', () => {
    renderPicker();
    expect(screen.getByTestId('voice-badge-C_A').textContent).toBe(t('charsheet_voice_auto_badge'));
    expect(screen.getByTestId('voice-name-C_A').textContent).toContain(female.name);
    cleanup();
    renderPicker({ current: { voiceId: male.id, picked: true } });
    expect(screen.getByTestId('voice-badge-C_A').textContent).toBe(t('rc3_voice_picked_badge'));
  });

  it('lists the twelve character voices by age group and never the narrator', () => {
    renderPicker();
    fireEvent.click(screen.getByTestId('voice-toggle-C_A'));
    const options = screen.getAllByTestId(/^voice-option-/);
    expect(options).toHaveLength(12);
    expect(screen.queryByTestId(`voice-option-${RC3_NARRATOR_VOICE.id}`)).toBeNull();
    for (const key of ['rc3_voice_group_young', 'rc3_voice_group_middle', 'rc3_voice_group_older'] as const) {
      expect(screen.getByText(t(key))).toBeTruthy();
    }
    expect(RC3_VOICES.filter((v) => !v.narrator)).toHaveLength(12);
  });

  it('picking a voice with no clips saves at once, without a confirm', async () => {
    const { onPick } = renderPicker();
    fireEvent.click(screen.getByTestId('voice-toggle-C_A'));
    fireEvent.click(screen.getByTestId(`voice-option-${male.id}`));
    await waitFor(() => expect(onPick).toHaveBeenCalledWith(male.id));
    expect(screen.queryByTestId('voice-confirm-C_A')).toBeNull();
  });

  it('with clips affected, states the counts and saves only on confirm', async () => {
    const impact = { total: 3, lipsync: 1, mux: 2 };
    const impactOf = vi.fn().mockReturnValue(impact);
    const { onPick } = renderPicker({ impactOf });
    fireEvent.click(screen.getByTestId('voice-toggle-C_A'));
    fireEvent.click(screen.getByTestId(`voice-option-${male.id}`));

    expect(impactOf).toHaveBeenCalledWith(male.id);
    expect(onPick).not.toHaveBeenCalled();
    expect(screen.getByTestId('voice-confirm-C_A').textContent).toContain(
      interpolate(t('rc3_voice_confirm'), { count: 3, mux: 2, lipsync: 1 })
    );

    fireEvent.click(screen.getByTestId('voice-confirm-save-C_A'));
    await waitFor(() => expect(onPick).toHaveBeenCalledWith(male.id));
  });

  it('cancelling the confirm saves nothing', () => {
    const { onPick } = renderPicker({ impactOf: () => ({ total: 1, lipsync: 0, mux: 1 }) });
    fireEvent.click(screen.getByTestId('voice-toggle-C_A'));
    fireEvent.click(screen.getByTestId(`voice-option-${male.id}`));
    fireEvent.click(screen.getByTestId('voice-confirm-cancel-C_A'));
    expect(onPick).not.toHaveBeenCalled();
    expect(screen.queryByTestId('voice-confirm-C_A')).toBeNull();
  });

  it('offers a reset to automatic only after a pick, and saves null', async () => {
    renderPicker();
    fireEvent.click(screen.getByTestId('voice-toggle-C_A'));
    expect(screen.queryByTestId('voice-reset-C_A')).toBeNull();
    cleanup();

    const { onPick } = renderPicker({ current: { voiceId: male.id, picked: true } });
    fireEvent.click(screen.getByTestId('voice-toggle-C_A'));
    fireEvent.click(screen.getByTestId('voice-reset-C_A'));
    await waitFor(() => expect(onPick).toHaveBeenCalledWith(null));
  });

  it('plays our stored sample, makes no network call, and falls back to ElevenLabs preview', async () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal('fetch', fetchSpy);
    renderPicker();
    fireEvent.click(screen.getByTestId('voice-toggle-C_A'));

    const withPreview = rc3CharacterVoices().find((v) => v.previewUrl)!;
    await act(async () => {
      fireEvent.click(screen.getByTestId(`voice-play-${withPreview.id}`));
    });
    expect(FakeAudio.instances.map((a) => a.src)).toEqual([
      `https://cdn.example/rc3/voice-samples/${withPreview.id}.mp3`,
    ]);

    await act(async () => FakeAudio.instances[0].fail());
    expect(FakeAudio.instances.map((a) => a.src)).toEqual([
      `https://cdn.example/rc3/voice-samples/${withPreview.id}.mp3`,
      withPreview.previewUrl,
    ]);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('says so when neither the sample nor a preview can play', async () => {
    renderPicker();
    fireEvent.click(screen.getByTestId('voice-toggle-C_A'));
    const noPreview = rc3CharacterVoices().find((v) => !v.previewUrl)!;
    await act(async () => {
      fireEvent.click(screen.getByTestId(`voice-play-${noPreview.id}`));
    });
    await act(async () => FakeAudio.instances[0].fail());
    expect(screen.getByTestId('voice-play-error-C_A').textContent).toBe(t('rc3_voice_sample_failed'));
  });
});
