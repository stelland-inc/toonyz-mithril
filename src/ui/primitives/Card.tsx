import { cva, type VariantProps } from 'class-variance-authority';
import { forwardRef, type HTMLAttributes } from 'react';
import { cn } from '../lib/cn';

const cardVariants = cva('relative rounded-2xl border', {
  variants: {
    variant: {
      default: 'border-line bg-surface shadow-card',
      raised: 'border-line-strong bg-surface-raised shadow-card',
      /** Hover feedback for cards that are themselves clickable. */
      interactive:
        'border-line bg-surface shadow-card transition-colors duration-200 ease-out-expo hover:border-line-strong hover:bg-surface-raised',
      /** Translucent panel over artwork or gradients. */
      glass: 'border-line-strong bg-surface/60 backdrop-blur-xl',
    },
    padding: {
      none: '',
      sm: 'p-4',
      md: 'p-6',
      lg: 'p-8',
    },
  },
  defaultVariants: { variant: 'default', padding: 'md' },
});

export type CardProps = HTMLAttributes<HTMLDivElement> & VariantProps<typeof cardVariants>;

export const Card = forwardRef<HTMLDivElement, CardProps>(function Card({ className, variant, padding, ...props }, ref) {
  return <div ref={ref} className={cn(cardVariants({ variant, padding }), className)} {...props} />;
});
