"use client";

import { useState, useCallback, useEffect } from 'react';
import { Input } from '@/components/shadcnUI/Input';

/**
 * A controlled numeric setting input that lets the user type freely.
 *
 * The naive `value={n} onChange={Math.max(min, Number(...))}` pattern clamps to
 * the minimum on every keystroke and writes it straight back into a controlled
 * value, so clearing the field (`Number('')===0`) or typing any partial value
 * below `min` snaps back instantly — the user can't type, only use the spinners.
 *
 * Instead we keep a local draft string while editing and only clamp + commit on
 * blur / Enter. The draft re-syncs whenever the external value changes (spinner
 * steps, resets), so the field still reflects programmatic updates.
 */
export function NumberInput({
  value,
  min,
  max,
  step,
  onCommit,
  className,
}: {
  value: number;
  min: number;
  max: number;
  step?: number;
  onCommit: (n: number) => void;
  className?: string;
}) {
  const [draft, setDraft] = useState(String(value));

  useEffect(() => {
    setDraft(String(value));
  }, [value]);

  const commit = useCallback(() => {
    const n = Number(draft);
    if (draft.trim() === '' || Number.isNaN(n)) {
      setDraft(String(value)); // revert invalid/empty input
      return;
    }
    const clamped = Math.min(max, Math.max(min, n));
    onCommit(clamped);
    setDraft(String(clamped));
  }, [draft, value, min, max, onCommit]);

  return (
    <Input
      type="number"
      min={min}
      max={max}
      step={step}
      value={draft}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === 'Enter') (e.target as HTMLInputElement).blur();
      }}
      className={className}
    />
  );
}

