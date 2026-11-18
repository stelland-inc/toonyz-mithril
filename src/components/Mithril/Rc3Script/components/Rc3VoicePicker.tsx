'use client';

import { Check, ChevronDown, Play } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';

import { Button } from '@/components/shadcnUI/Button';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import { rc3CharacterVoices, type Rc3Voice, type Rc3VoiceGroup } from '@/lib/rc3/voices';
import type { Rc3ResolvedVoice } from '../hooks/useRc3Voices';
import type { Rc3VoiceImpact } from '../utils/voiceImpact';

const GROUPS: Array<{
  group: Rc3VoiceGroup;
  labelKey: 'rc3_voice_group_young' | 'rc3_voice_group_middle' | 'rc3_voice_group_older';
}> = [
  { group: 'young', labelKey: 'rc3_voice_group_young' },
  { group: 'middle', labelKey: 'rc3_voice_group_middle' },
  { group: 'older', labelKey: 'rc3_voice_group_older' },
];

/**
 * Our own stored sample of a voice (`rc3_voice_samples.py`): a static file, so a play makes no
 * ElevenLabs call (#1033 R6). Empty without a CDN domain.
 */
export function rc3VoiceSampleUrl(voiceId: string): string {
  const cdn = process.env.NEXT_PUBLIC_VIDEOS_CLOUDFRONT;
  return cdn ? `https://${cdn}/rc3/voice-samples/${voiceId}.mp3` : '';
}

interface Props {
  /** The character's variant ID; used for test IDs. */
  variantId: string;
  /** The voice it speaks with now. */
  current: Rc3ResolvedVoice;
  /** What picking `voiceId` (null = automatic) would stale; `total` 0 when nothing is affected. */
  impactOf: (voiceId: string | null) => Rc3VoiceImpact;
  onPick: (voiceId: string | null) => Promise<void> | void;
}

/**
 * One character's voice (#1033 R2, R5, R6): an Auto / Picked badge, the 12 character voices by
 * age group (the narrator is never listed), a play button on each, and a confirm before a pick
 * that would stale existing clips (D11). The sample is our stored mp3; ElevenLabs' own preview
 * plays only if that fails to load.
 */
export function Rc3VoicePicker({ variantId, current, impactOf, onPick }: Props) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState<{ voiceId: string | null; impact: Rc3VoiceImpact } | null>(null);
  const [saving, setSaving] = useState(false);
  const [playError, setPlayError] = useState(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => () => audioRef.current?.pause(), []);

  const voices = rc3CharacterVoices();
  const active = voices.find((v) => v.id === current.voiceId);

  const play = (voice: Rc3Voice) => {
    setPlayError(false);
    audioRef.current?.pause();
    const start = (url: string, fallback: string | null) => {
      const audio = new Audio(url);
      audioRef.current = audio;
      const failed = () => {
        if (audioRef.current !== audio) return;
        if (fallback) start(fallback, null);
        else setPlayError(true);
      };
      audio.addEventListener('error', failed);
      void audio.play().catch(failed);
    };
    const sample = rc3VoiceSampleUrl(voice.id);
    if (sample) start(sample, voice.previewUrl);
    else if (voice.previewUrl) start(voice.previewUrl, null);
    else setPlayError(true);
  };

  const save = async (voiceId: string | null) => {
    setSaving(true);
    try {
      await onPick(voiceId);
      setPending(null);
      setOpen(false);
    } finally {
      setSaving(false);
    }
  };

  const choose = async (voiceId: string | null) => {
    const impact = impactOf(voiceId);
    if (impact.total > 0) {
      setPending({ voiceId, impact });
      return;
    }
    await save(voiceId);
  };

  return (
    <div className="space-y-1" data-testid={`voice-${variantId}`}>
      <div className="flex items-center gap-2 text-xs">
        <span className="font-bold text-gray-700 dark:text-gray-300">{t('rc3_voice_label')}</span>
        <span
          className="rounded-full bg-blue-100 px-2 py-0.5 font-bold text-blue-800 dark:bg-blue-900/40 dark:text-blue-300"
          data-testid={`voice-badge-${variantId}`}
        >
          {current.picked ? t('rc3_voice_picked_badge') : t('charsheet_voice_auto_badge')}
        </span>
      </div>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-2 rounded border border-gray-300 px-2 py-1.5 text-xs text-gray-800 hover:border-gray-500 dark:border-gray-600 dark:text-gray-200"
        data-testid={`voice-toggle-${variantId}`}
      >
        <span className="truncate" data-testid={`voice-name-${variantId}`}>
          {active?.name ?? current.voiceId}
          {active && (
            <span className="text-gray-500">
              {' · '}
              {t(active.gender === 'male' ? 'charsheet_voice_gender_male' : 'charsheet_voice_gender_female')}
            </span>
          )}
        </span>
        <ChevronDown className={`h-3 w-3 shrink-0 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>

      {open && (
        <div
          className="rounded border border-gray-300 bg-white dark:border-gray-600 dark:bg-gray-900"
          data-testid={`voice-list-${variantId}`}
        >
          {GROUPS.map(({ group, labelKey }) => (
            <div key={group}>
              <div className="bg-gray-50 px-2 py-1 text-[10px] font-bold uppercase tracking-wide text-gray-500 dark:bg-gray-800">
                {t(labelKey)}
              </div>
              {voices
                .filter((v) => v.group === group)
                .map((voice) => (
                  <div
                    key={voice.id}
                    className="flex items-center justify-between gap-2 px-2 py-1.5 text-xs hover:bg-gray-100 dark:hover:bg-gray-800"
                  >
                    <button
                      type="button"
                      className="flex min-w-0 flex-1 items-center gap-2 text-left"
                      onClick={() => void choose(voice.id)}
                      data-testid={`voice-option-${voice.id}`}
                    >
                      <span className="truncate text-gray-800 dark:text-gray-200">
                        {voice.name}
                        <span className="text-gray-500">
                          {' · '}
                          {t(voice.gender === 'male' ? 'charsheet_voice_gender_male' : 'charsheet_voice_gender_female')}
                        </span>
                      </span>
                      {voice.id === current.voiceId && <Check className="h-3 w-3 shrink-0 text-blue-600" />}
                    </button>
                    <button
                      type="button"
                      className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-gray-200 hover:bg-blue-500 hover:text-white dark:bg-gray-700"
                      title={t('charsheet_voice_preview')}
                      aria-label={`${t('charsheet_voice_preview')} ${voice.name}`}
                      onClick={() => play(voice)}
                      data-testid={`voice-play-${voice.id}`}
                    >
                      <Play className="h-2.5 w-2.5" />
                    </button>
                  </div>
                ))}
            </div>
          ))}
          {current.picked && (
            <button
              type="button"
              className="w-full border-t border-gray-300 px-2 py-1.5 text-left text-xs text-gray-600 hover:bg-gray-100 dark:border-gray-600 dark:text-gray-400 dark:hover:bg-gray-800"
              onClick={() => void choose(null)}
              data-testid={`voice-reset-${variantId}`}
            >
              {t('charsheet_voice_reset_auto')}
            </button>
          )}
        </div>
      )}

      {playError && (
        <p className="text-xs text-red-600 dark:text-red-400" data-testid={`voice-play-error-${variantId}`}>
          {t('rc3_voice_sample_failed')}
        </p>
      )}

      {pending && (
        <div
          className="space-y-2 rounded border border-amber-300 bg-amber-50 p-2 text-xs text-amber-900 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-200"
          data-testid={`voice-confirm-${variantId}`}
        >
          <p>
            {interpolate(t('rc3_voice_confirm'), {
              count: pending.impact.total,
              mux: pending.impact.mux,
              lipsync: pending.impact.lipsync,
            })}
          </p>
          <div className="flex gap-2">
            <Button
              className="h-auto px-3 py-1 text-xs"
              disabled={saving}
              onClick={() => void save(pending.voiceId)}
              data-testid={`voice-confirm-save-${variantId}`}
            >
              {t('rc3_voice_confirm_save')}
            </Button>
            <Button
              variant="outline"
              className="h-auto px-3 py-1 text-xs"
              disabled={saving}
              onClick={() => setPending(null)}
              data-testid={`voice-confirm-cancel-${variantId}`}
            >
              {t('rc3_voice_confirm_cancel')}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
