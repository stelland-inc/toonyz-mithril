'use client';

import { useRef, useState } from 'react';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import { shrinkImage } from './shrinkImage';

const MAX_REFERENCES = 8;
const MAX_PROMPT_CHARS = 4000;
const DURATIONS = [5, 8, 10] as const;
const ASPECTS = ['16:9', '9:16'] as const;

type Duration = (typeof DURATIONS)[number];
type Aspect = (typeof ASPECTS)[number];

interface DirectionTestFormProps {
  onSubmitted?: () => void;
}

export default function DirectionTestForm({ onSubmitted }: DirectionTestFormProps) {
  const { t } = useLanguage();
  const [startImage, setStartImage] = useState<string | null>(null);
  const [references, setReferences] = useState<string[]>([]);
  const [prompt, setPrompt] = useState('');
  const [duration, setDuration] = useState<Duration>(5);
  const [aspect, setAspect] = useState<Aspect>('16:9');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const startInput = useRef<HTMLInputElement>(null);
  const refInput = useRef<HTMLInputElement>(null);

  const trimmed = prompt.trim();
  const missing = !startImage ? t('direction_test_need_start') : !trimmed ? t('direction_test_need_prompt') : null;
  const canSubmit = missing === null && !submitting;

  const readFiles = async (files: FileList | null): Promise<string[]> => {
    if (!files) return [];
    try {
      return await Promise.all(Array.from(files).map((f) => shrinkImage(f)));
    } catch {
      setError(t('direction_test_image_read_failed'));
      return [];
    }
  };

  const onStartChosen = async (files: FileList | null) => {
    const [first] = await readFiles(files);
    if (first) {
      setStartImage(first);
      setError(null);
    }
  };

  const onReferencesChosen = async (files: FileList | null) => {
    const room = MAX_REFERENCES - references.length;
    if (room <= 0) return;
    const chosen = files ? Array.from(files).slice(0, room) : [];
    const read: string[] = [];
    try {
      for (const f of chosen) read.push(await shrinkImage(f));
    } catch {
      setError(t('direction_test_image_read_failed'));
    }
    if (read.length > 0) setReferences((prev) => [...prev, ...read].slice(0, MAX_REFERENCES));
  };

  const move = (index: number, delta: -1 | 1) => {
    setReferences((prev) => {
      const target = index + delta;
      if (target < 0 || target >= prev.length) return prev;
      const next = [...prev];
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
  };

  const submit = async () => {
    if (!canSubmit || !startImage) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await fetch('/api/direction-test/submit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          startImageUrl: startImage,
          referenceImageUrls: references,
          prompt: trimmed,
          duration,
          aspectRatio: aspect,
        }),
      });
      if (!res.ok) {
        let message: string | null = null;
        try {
          const body = (await res.json()) as { error?: unknown };
          if (typeof body.error === 'string' && body.error) message = body.error;
        } catch {
          // body was not JSON; fall through to the generic message
        }
        setError(message ?? t('direction_test_error_generic'));
        return;
      }
      onSubmitted?.();
    } catch {
      setError(t('direction_test_error_generic'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="space-y-4">
      <div className="space-y-2">
        <h2 className="font-medium">{t('direction_test_start_frame')}</h2>
        <input
          ref={startInput}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          className="hidden"
          data-testid="start-input"
          onChange={(e) => {
            void onStartChosen(e.target.files);
            e.target.value = '';
          }}
        />
        {startImage ? (
          <div className="flex items-center gap-3">
            {/* eslint-disable-next-line @next/next/no-img-element -- local data URL preview */}
            <img src={startImage} alt="Image 1" className="h-24 w-24 rounded object-cover" />
            <button type="button" className="btn btn-sm btn-ghost" onClick={() => setStartImage(null)}>
              {t('direction_test_remove')}
            </button>
          </div>
        ) : (
          <button type="button" className="btn btn-sm" onClick={() => startInput.current?.click()}>
            {t('direction_test_add_image')}
          </button>
        )}
      </div>

      <div className="space-y-2">
        <h2 className="font-medium">{t('direction_test_references')}</h2>
        <input
          ref={refInput}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          multiple
          className="hidden"
          data-testid="reference-input"
          onChange={(e) => {
            void onReferencesChosen(e.target.files);
            e.target.value = '';
          }}
        />
        <ul className="flex flex-wrap gap-3">
          {references.map((url, i) => (
            <li key={`${i}-${url.slice(-40)}`} className="space-y-1" data-testid="reference-item">
              {/* eslint-disable-next-line @next/next/no-img-element -- local data URL preview */}
              <img src={url} alt={`Image ${i + 2}`} className="h-20 w-20 rounded object-cover" />
              <div className="flex gap-1">
                <button type="button" className="btn btn-xs" aria-label={t('direction_test_move_earlier')} disabled={i === 0} onClick={() => move(i, -1)}>
                  &larr;
                </button>
                <button type="button" className="btn btn-xs" aria-label={t('direction_test_move_later')} disabled={i === references.length - 1} onClick={() => move(i, 1)}>
                  &rarr;
                </button>
                <button type="button" className="btn btn-xs" aria-label={t('direction_test_remove')} onClick={() => setReferences((prev) => prev.filter((_, j) => j !== i))}>
                  &times;
                </button>
              </div>
            </li>
          ))}
        </ul>
        {references.length < MAX_REFERENCES ? (
          <button type="button" className="btn btn-sm" onClick={() => refInput.current?.click()}>
            {t('direction_test_add_image')}
          </button>
        ) : null}
      </div>

      <div className="space-y-1">
        <label className="font-medium" htmlFor="direction-test-prompt">{t('direction_test_prompt_label')}</label>
        <textarea
          id="direction-test-prompt"
          className="textarea textarea-bordered w-full"
          rows={6}
          maxLength={MAX_PROMPT_CHARS}
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
        />
        <p className="text-xs text-gray-400">{t('direction_test_prompt_hint')}</p>
      </div>

      <div className="flex flex-wrap gap-6">
        <div className="space-y-1">
          <div className="font-medium">{t('direction_test_duration')}</div>
          <div className="join">
            {DURATIONS.map((d) => (
              <button
                key={d}
                type="button"
                className={`btn btn-sm join-item ${duration === d ? 'btn-active' : ''}`}
                aria-pressed={duration === d}
                onClick={() => setDuration(d)}
              >
                {interpolate(t('direction_test_seconds'), { n: d })}
              </button>
            ))}
          </div>
        </div>
        <div className="space-y-1">
          <div className="font-medium">{t('direction_test_aspect')}</div>
          <div className="join">
            {ASPECTS.map((a) => (
              <button
                key={a}
                type="button"
                className={`btn btn-sm join-item ${aspect === a ? 'btn-active' : ''}`}
                aria-pressed={aspect === a}
                onClick={() => setAspect(a)}
              >
                {a}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="space-y-2">
        <button type="button" className="btn btn-primary" disabled={!canSubmit} onClick={() => void submit()}>
          {submitting ? t('direction_test_submitting') : t('direction_test_submit')}
        </button>
        {missing ? <p className="text-sm text-gray-400" data-testid="missing-hint">{missing}</p> : null}
        {error ? <p className="text-sm text-error" role="alert">{error}</p> : null}
      </div>
    </section>
  );
}
