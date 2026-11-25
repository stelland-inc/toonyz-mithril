'use client';

import { Slot } from '@radix-ui/react-slot';
import { cva, type VariantProps } from 'class-variance-authority';
import { forwardRef, type ButtonHTMLAttributes } from 'react';
import { cn } from '../lib/cn';
import { Spinner } from './Spinner';

export const buttonVariants = cva(
  [
    'relative inline-flex items-center justify-center gap-2 whitespace-nowrap font-medium select-none',
    'transition-[background-color,border-color,color,box-shadow,filter,transform] duration-200 ease-out-expo',
    'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/70 focus-visible:ring-offset-2 focus-visible:ring-offset-canvas',
    'active:scale-[0.98] motion-reduce:active:scale-100 disabled:pointer-events-none disabled:opacity-50',
    '[&_svg]:pointer-events-none [&_svg]:shrink-0',
  ],
  {
    variants: {
      variant: {
        /** Main call to action: gradient pill with glow. One per view. */
        primary: 'rounded-full bg-brand-gradient text-white shadow-glow hover:shadow-glow-lg hover:brightness-110',
        /** Secondary action next to a primary: outlined glass pill. */
        secondary:
          'rounded-full border border-line-strong bg-white/[0.03] text-ink backdrop-blur-sm hover:border-brand-strong/50 hover:bg-brand-soft',
        /** Quiet filled button for toolbars and cards. */
        subtle: 'rounded-xl bg-surface-raised text-ink hover:bg-surface-overlay',
        /** No chrome until hovered. */
        ghost: 'rounded-xl text-ink-muted hover:bg-white/[0.06] hover:text-ink',
        /** Destructive confirmation. */
        danger: 'rounded-full bg-status-failed/90 text-white hover:bg-status-failed',
        /** Inline text action, e.g. "View all →". */
        link: 'rounded-md text-brand-strong underline-offset-4 hover:underline',
      },
      size: {
        sm: 'h-8 px-3.5 text-small [&_svg]:size-3.5',
        md: 'h-10 px-5 text-body [&_svg]:size-4',
        lg: 'h-12 px-7 text-body-lg [&_svg]:size-[18px]',
        icon: 'size-10 [&_svg]:size-[18px]',
        'icon-sm': 'size-8 [&_svg]:size-4',
      },
    },
    compoundVariants: [{ variant: 'link', className: 'h-auto px-0' }],
    defaultVariants: { variant: 'primary', size: 'md' },
  },
);

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> &
  VariantProps<typeof buttonVariants> & {
    /** Render the single child (e.g. a Next <Link>) with button styling. */
    asChild?: boolean;
    /** Shows a spinner, disables the button and sets aria-busy. */
    loading?: boolean;
  };

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { className, variant, size, asChild = false, loading = false, disabled, children, type, ...props },
  ref,
) {
  const classes = cn(buttonVariants({ variant, size }), className);
  if (asChild) {
    return (
      <Slot ref={ref} className={classes} {...props}>
        {children}
      </Slot>
    );
  }
  return (
    <button
      ref={ref}
      type={type ?? 'button'}
      className={classes}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...props}
    >
      {loading && <Spinner />}
      {children}
    </button>
  );
});

type IconButtonProps = Omit<ButtonProps, 'size' | 'aria-label'> & {
  /** Required accessible name (also shown as a native tooltip). Pass translated text. */
  label: string;
  size?: 'icon' | 'icon-sm';
};

/** Square icon-only button. `label` is mandatory so it is never unlabeled. */
export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { label, size = 'icon', variant = 'ghost', title, ...props },
  ref,
) {
  return <Button ref={ref} size={size} variant={variant} aria-label={label} title={title ?? label} {...props} />;
});
