import type { HTMLAttributes } from 'react';
import { cn } from '../lib/cn';

/** Placeholder block with a slow sheen. Size it with className. */
export function Skeleton({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      aria-hidden
      className={cn(
        'rounded-xl bg-surface-raised bg-sheen bg-[length:200%_100%] animate-m-sheen motion-reduce:animate-none',
        className,
      )}
      {...props}
    />
  );
}
