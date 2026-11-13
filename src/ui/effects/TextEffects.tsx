import type { ReactNode } from 'react';
import { cn } from '../lib/cn';

/**
 * React Bits-style shiny text: a light sheen sweeps across muted text.
 * CSS-only; static under reduced motion.
 */
export function ShinyText({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span
      className={cn(
        'inline-block bg-clip-text text-transparent animate-m-shine motion-reduce:animate-none',
        'bg-[length:200%_100%] [background-image:linear-gradient(110deg,rgb(var(--m-brand-strong))_35%,rgb(255_255_255)_50%,rgb(var(--m-brand-strong))_65%)]',
        className,
      )}
    >
      {children}
    </span>
  );
}

/**
 * React Bits-style gradient text: a slow-moving violet gradient fill, used for
 * the one emphasized word of a headline.
 */
export function GradientText({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span
      className={cn(
        'inline-block bg-clip-text pb-[0.08em] text-transparent animate-m-gradient-x motion-reduce:animate-none',
        'bg-[length:200%_auto] [background-image:linear-gradient(100deg,rgb(var(--m-brand-strong)),rgb(232_224_255),rgb(var(--m-brand)),rgb(var(--m-brand-strong)))]',
        className,
      )}
    >
      {children}
    </span>
  );
}
