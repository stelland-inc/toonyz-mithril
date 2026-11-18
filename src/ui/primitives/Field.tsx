'use client';

import {
  createContext,
  forwardRef,
  useCallback,
  useContext,
  useId,
  useLayoutEffect,
  useRef,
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

type TextareaProps = TextareaHTMLAttributes<HTMLTextAreaElement> & {
  /**
   * Grow with the text instead of scrolling inside a fixed box (no resize handle). It starts
   * at `rows` lines and stops growing at `maxRows`, then scrolls.
   */
  autoGrow?: boolean;
  maxRows?: number;
};

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(function Textarea(
  { className, autoGrow = false, maxRows = 14, onInput, ...props },
  ref,
) {
  const fieldProps = useFieldProps(props);
  const inner = useRef<HTMLTextAreaElement | null>(null);
  const setRefs = useCallback(
    (node: HTMLTextAreaElement | null) => {
      inner.current = node;
      if (typeof ref === 'function') ref(node);
      else if (ref) ref.current = node;
    },
    [ref],
  );
  const fit = useCallback(() => {
    const el = inner.current;
    if (!el || !autoGrow) return;
    const style = window.getComputedStyle(el);
    const px = (value: string) => parseFloat(value) || 0;
    const line = px(style.lineHeight) || 20;
    const borders = px(style.borderTopWidth) + px(style.borderBottomWidth);
    const max = line * maxRows + px(style.paddingTop) + px(style.paddingBottom) + borders;
    el.style.height = 'auto';
    // scrollHeight covers the text and padding; the box (border-box) adds the borders.
    const wanted = el.scrollHeight + borders;
    el.style.height = `${Math.min(wanted, max)}px`;
    el.style.overflowY = wanted > max ? 'auto' : 'hidden';
  }, [autoGrow, maxRows]);
  // Refit whenever the shown text changes (typing, a saved value coming back, a reset).
  useLayoutEffect(fit, [fit, props.value, props.defaultValue]);

  return (
    <textarea
      ref={setRefs}
      {...props}
      {...fieldProps}
      onInput={(e) => {
        fit();
        onInput?.(e);
      }}
      className={cn(
        controlBase,
        'px-4 py-3 leading-relaxed',
        autoGrow ? 'min-h-0 resize-none [scrollbar-color:rgb(255_255_255/0.15)_transparent]' : 'min-h-32 resize-y',
        className,
      )}
    />
  );
});
