import { cva, type VariantProps } from 'class-variance-authority';
import type { HTMLAttributes } from 'react';
import { cn } from '../lib/cn';

const badgeVariants = cva(
  'inline-flex h-6 items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 text-small font-medium',
  {
    variants: {
      tone: {
        neutral: 'bg-white/[0.06] text-ink-muted',
        brand: 'bg-brand-soft text-brand-strong',
        outline: 'border border-line-strong text-ink-muted',
        /** Readable on top of artwork/thumbnails. */
        overlay: 'bg-canvas/70 text-ink backdrop-blur-md',
      },
    },
    defaultVariants: { tone: 'neutral' },
  },
);

export type BadgeProps = HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badgeVariants>;

export function Badge({ className, tone, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ tone }), className)} {...props} />;
}

export type ProjectStatus = 'generating' | 'draft' | 'completed' | 'failed' | 'info';

const STATUS_STYLES: Record<ProjectStatus, { text: string; dot: string; bg: string }> = {
  generating: { text: 'text-brand-strong', dot: 'bg-status-generating', bg: 'bg-status-generating/15' },
  draft: { text: 'text-status-draft', dot: 'bg-status-draft', bg: 'bg-status-draft/10' },
  completed: { text: 'text-status-completed', dot: 'bg-status-completed', bg: 'bg-status-completed/10' },
  failed: { text: 'text-status-failed', dot: 'bg-status-failed', bg: 'bg-status-failed/10' },
  info: { text: 'text-status-info', dot: 'bg-status-info', bg: 'bg-status-info/10' },
};

type StatusBadgeProps = HTMLAttributes<HTMLSpanElement> & {
  status: ProjectStatus;
  /** Use `overlay` when the badge sits on top of an image. */
  surface?: 'tinted' | 'overlay' | 'plain';
};

/**
 * Colored dot + label. The label is passed in (already translated) — this
 * component never decides wording. `generating` pulses unless reduced motion.
 */
export function StatusBadge({ status, surface = 'tinted', className, children, ...props }: StatusBadgeProps) {
  const s = STATUS_STYLES[status];
  return (
    <span
      className={cn(
        'inline-flex h-6 items-center gap-1.5 whitespace-nowrap rounded-full text-small font-medium',
        surface === 'plain' ? 'px-0' : 'px-2.5',
        surface === 'tinted' && s.bg,
        surface === 'overlay' && 'bg-canvas/70 backdrop-blur-md',
        s.text,
        className,
      )}
      {...props}
    >
      <span className="relative flex size-2 shrink-0" aria-hidden>
        {status === 'generating' && (
          <span className={cn('absolute inset-0 animate-ping rounded-full opacity-60 motion-reduce:animate-none', s.dot)} />
        )}
        <span className={cn('relative size-2 rounded-full', s.dot)} />
      </span>
      {children}
    </span>
  );
}
