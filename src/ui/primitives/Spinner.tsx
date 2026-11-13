import { cn } from '../lib/cn';

type SpinnerProps = {
  className?: string;
  /** Accessible label. Omit when a visible label is already next to the spinner. */
  label?: string;
};

/** Circular loading indicator; inherits the current text color. */
export function Spinner({ className, label }: SpinnerProps) {
  return (
    <span
      role={label ? 'status' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      className={cn('inline-flex size-4 shrink-0', className)}
    >
      <svg viewBox="0 0 24 24" fill="none" className="size-full animate-spin motion-reduce:animate-[spin_3s_linear_infinite]">
        <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.2" strokeWidth="2.5" />
        <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" />
      </svg>
    </span>
  );
}
