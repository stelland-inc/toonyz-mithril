'use client';

import { Check } from 'lucide-react';
import { forwardRef, type InputHTMLAttributes } from 'react';
import { cn } from '../lib/cn';

type CheckboxProps = Omit<InputHTMLAttributes<HTMLInputElement>, 'type'> & {
  /** Classes for the box wrapper (spacing). */
  wrapperClassName?: string;
};

/**
 * The checkbox square in the Mithril look. It is a real `<input type="checkbox">` (role,
 * keyboard, `click` in tests all work); put it inside your own `<label>` with its text.
 */
export const Checkbox = forwardRef<HTMLInputElement, CheckboxProps>(function Checkbox(
  { className, wrapperClassName, ...props },
  ref,
) {
  return (
    <span className={cn('relative inline-flex size-[18px] shrink-0', wrapperClassName)}>
      <input
        ref={ref}
        type="checkbox"
        {...props}
        className={cn(
          'peer size-[18px] cursor-pointer appearance-none rounded-[6px] border border-line-strong bg-white/[0.03] outline-none',
          'transition-[background-color,border-color,box-shadow] duration-200 ease-out-expo hover:border-white/30',
          'checked:border-transparent checked:bg-brand-gradient checked:shadow-[0_4px_12px_-4px_rgb(var(--m-brand)/0.8)]',
          'focus-visible:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.18)] disabled:cursor-not-allowed disabled:opacity-50',
          className,
        )}
      />
      <Check
        aria-hidden
        strokeWidth={3.2}
        className="pointer-events-none absolute inset-0 m-auto size-3 scale-50 text-white opacity-0 transition-[opacity,transform] duration-200 ease-out-expo peer-checked:scale-100 peer-checked:opacity-100"
      />
    </span>
  );
});
