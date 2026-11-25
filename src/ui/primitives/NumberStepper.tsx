'use client';

import { Minus, Plus } from 'lucide-react';
import { type ChangeEvent } from 'react';
import { cn } from '../lib/cn';
import { useFieldProps } from './Field';

type NumberStepperProps = {
  value: number;
  min: number;
  max: number;
  /** Called by the − and + buttons with the next value, already kept within min..max. */
  onValueChange: (value: number) => void;
  /**
   * Called with the raw text when the number is typed. Defaults to parsing it and
   * keeping it within min..max (an unreadable entry falls back to `min`).
   */
  onInputChange?: (raw: string) => void;
  /** Accessible names of the buttons, already translated. */
  decrementLabel: string;
  incrementLabel: string;
  disabled?: boolean;
  className?: string;
};

/**
 * A small whole-number control: − [ 8 ] +. The number can also be typed. Inside a
 * `Field` the input picks up the field's id, so the visible label names it.
 */
export function NumberStepper({
  value,
  min,
  max,
  onValueChange,
  onInputChange,
  decrementLabel,
  incrementLabel,
  disabled,
  className,
}: NumberStepperProps) {
  const fieldProps = useFieldProps({});
  const clamp = (n: number) => Math.max(min, Math.min(max, n));
  const handleInput = (e: ChangeEvent<HTMLInputElement>) => {
    if (onInputChange) onInputChange(e.target.value);
    else onValueChange(clamp(parseInt(e.target.value, 10) || min));
  };
  const stepButton =
    'flex size-9 shrink-0 items-center justify-center rounded-lg text-ink-muted outline-none transition-[background-color,color,transform] duration-200 ease-out-expo ' +
    'hover:bg-white/[0.08] hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/60 active:scale-95 motion-reduce:active:scale-100 ' +
    'disabled:pointer-events-none disabled:opacity-35 [&_svg]:size-4';

  return (
    <div
      className={cn(
        'inline-flex h-11 w-fit items-center gap-1 self-start rounded-xl border border-line bg-white/[0.025] p-1',
        'transition-[border-color,box-shadow] duration-200 hover:border-line-strong',
        'focus-within:border-brand-strong/60 focus-within:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.14)]',
        disabled && 'pointer-events-none opacity-50',
        className,
      )}
    >
      <button
        type="button"
        aria-label={decrementLabel}
        title={decrementLabel}
        disabled={disabled || value <= min}
        onClick={() => onValueChange(clamp(value - 1))}
        className={stepButton}
      >
        <Minus aria-hidden />
      </button>
      <input
        type="number"
        inputMode="numeric"
        min={min}
        max={max}
        value={value}
        disabled={disabled}
        onChange={handleInput}
        {...fieldProps}
        className="h-full w-12 min-w-0 rounded-md border-0 bg-transparent p-0 text-center shadow-none ring-0 focus:ring-0 text-body font-semibold tabular-nums text-ink outline-none [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
      />
      <button
        type="button"
        aria-label={incrementLabel}
        title={incrementLabel}
        disabled={disabled || value >= max}
        onClick={() => onValueChange(clamp(value + 1))}
        className={stepButton}
      >
        <Plus aria-hidden />
      </button>
    </div>
  );
}
