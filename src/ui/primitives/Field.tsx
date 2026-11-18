'use client';

import {
  createContext,
  forwardRef,
  useContext,
  useId,
  type InputHTMLAttributes,
  type ReactNode,
  type TextareaHTMLAttributes,
} from 'react';
import { cn } from '../lib/cn';

type FieldContextValue = { id: string; describedBy?: string; invalid: boolean };
const FieldContext = createContext<FieldContextValue | null>(null);

type FieldProps = {
  /** Visible label, already translated. */
  label: ReactNode;
  hint?: ReactNode;
  /** Error text; when set the control is marked aria-invalid. */
  error?: ReactNode;
  /** Optional element at the right of the label row (e.g. "Forgot password?"). */
  labelAction?: ReactNode;
  id?: string;
  className?: string;
  children: ReactNode;
};

/**
 * Label + control + hint/error. Inputs placed inside pick up id,
 * aria-describedby and aria-invalid automatically.
 */
export function Field({ label, hint, error, labelAction, id, className, children }: FieldProps) {
  const autoId = useId();
  const controlId = id ?? `field-${autoId}`;
  const hintId = hint ? `${controlId}-hint` : undefined;
  const errorId = error ? `${controlId}-error` : undefined;
  const describedBy = [errorId, hintId].filter(Boolean).join(' ') || undefined;

  return (
    <FieldContext.Provider value={{ id: controlId, describedBy, invalid: Boolean(error) }}>
      <div className={cn('flex flex-col gap-2', className)}>
        <div className="flex items-baseline justify-between gap-3">
          <label htmlFor={controlId} className="text-small font-medium text-ink-muted">
            {label}
          </label>
          {labelAction}
        </div>
        {children}
        {error ? (
          <p id={errorId} className="text-small text-status-failed">
            {error}
          </p>
        ) : hint ? (
          <p id={hintId} className="text-small text-ink-subtle">
            {hint}
          </p>
        ) : null}
      </div>
    </FieldContext.Provider>
  );
}

const controlBase = [
  'w-full rounded-xl border border-line bg-surface-raised text-body text-ink placeholder:text-ink-subtle',
  'transition-[border-color,box-shadow] duration-200 ease-out-expo hover:border-line-strong',
  'focus-visible:outline-none focus-visible:border-brand-strong/60 focus-visible:ring-2 focus-visible:ring-brand/30',
  'aria-[invalid=true]:border-status-failed/70 disabled:cursor-not-allowed disabled:opacity-50',
].join(' ');

type InputProps = InputHTMLAttributes<HTMLInputElement> & {
  /** Icon or element inside the left edge (e.g. a search or mail icon). */
  leading?: ReactNode;
  /** Element inside the right edge (e.g. a show-password IconButton). */
  trailing?: ReactNode;
  wrapperClassName?: string;
};

/** id, aria-describedby and aria-invalid for a control placed inside a `Field` (props win). */
export function useFieldProps(props: Pick<InputHTMLAttributes<HTMLElement>, 'id' | 'aria-describedby' | 'aria-invalid'>) {
  const field = useContext(FieldContext);
  return {
    id: props.id ?? field?.id,
    'aria-describedby': props['aria-describedby'] ?? field?.describedBy,
    'aria-invalid': props['aria-invalid'] ?? (field?.invalid || undefined),
  };
}

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { className, leading, trailing, wrapperClassName, ...props },
  ref,
) {
  const fieldProps = useFieldProps(props);
  return (
    <div className={cn('relative flex items-center', wrapperClassName)}>
      {leading && (
        <span className="pointer-events-none absolute left-4 flex text-ink-subtle [&_svg]:size-[18px]" aria-hidden>
          {leading}
        </span>
      )}
      <input
        ref={ref}
        {...props}
        {...fieldProps}
        className={cn(controlBase, 'h-11 px-4', leading && 'pl-11', trailing && 'pr-12', className)}
      />
      {trailing && <span className="absolute right-1.5 flex">{trailing}</span>}
    </div>
  );
});

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement>>(function Textarea(
  { className, ...props },
  ref,
) {
  const fieldProps = useFieldProps(props);
  return (
    <textarea
      ref={ref}
      {...props}
      {...fieldProps}
      className={cn(controlBase, 'min-h-32 resize-y px-4 py-3 leading-relaxed', className)}
    />
  );
});
