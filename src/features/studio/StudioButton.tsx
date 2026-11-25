'use client';

import * as React from 'react';
import { Slot } from '@radix-ui/react-slot';
import { cva, type VariantProps } from 'class-variance-authority';
import { cn } from '@/ui';

/**
 * The button the stage workspaces use. Same API as `@/components/shadcnUI/Button` (variant,
 * size, asChild), so a workspace switches by changing its import; the look comes from the
 * design-system tokens instead of shadcn's white/neutral theme.
 */
const studioButtonVariants = cva(
  [
    'inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-xl text-sm font-medium outline-none',
    'transition-[background-color,border-color,color,box-shadow,opacity] duration-200',
    'focus-visible:ring-2 focus-visible:ring-brand-strong/60 focus-visible:ring-offset-0',
    'disabled:pointer-events-none disabled:opacity-45',
    '[&_svg]:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0',
  ].join(' '),
  {
    variants: {
      variant: {
        default:
          'bg-brand text-white shadow-[0_8px_24px_-12px_rgb(var(--m-brand)/0.9)] hover:bg-brand-hover hover:shadow-[0_10px_28px_-10px_rgb(var(--m-brand)/0.95)]',
        destructive: 'border border-status-failed/35 bg-status-failed/15 text-status-failed hover:bg-status-failed/25',
        outline: 'border border-line-strong bg-white/[0.03] text-ink hover:border-white/20 hover:bg-white/[0.07]',
        secondary: 'bg-surface-raised text-ink hover:bg-surface-overlay',
        ghost: 'text-ink-muted hover:bg-white/[0.06] hover:text-ink',
        link: 'text-brand-strong underline-offset-4 hover:underline',
      },
      size: {
        default: 'h-9 px-4 py-2',
        sm: 'h-8 px-3 text-xs',
        lg: 'h-10 px-6',
        icon: 'h-9 w-9',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'default',
    },
  },
);

export interface StudioButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof studioButtonVariants> {
  asChild?: boolean;
}

export const Button = React.forwardRef<HTMLButtonElement, StudioButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : 'button';
    return <Comp className={cn(studioButtonVariants({ variant, size }), className)} ref={ref} {...props} />;
  },
);
Button.displayName = 'StudioButton';

export { studioButtonVariants };
