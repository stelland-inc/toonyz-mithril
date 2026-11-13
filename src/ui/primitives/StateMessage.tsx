'use client';

import { Inbox, RotateCw, TriangleAlert } from 'lucide-react';
import type { ReactNode } from 'react';
import { cn } from '../lib/cn';
import { Button } from './Button';

type StateMessageProps = {
  title: ReactNode;
  description?: ReactNode;
  icon?: ReactNode;
  /** Buttons or links; pass translated labels. */
  actions?: ReactNode;
  className?: string;
};

function StateFrame({
  title,
  description,
  icon,
  actions,
  className,
  tone,
  role,
}: StateMessageProps & { tone: 'neutral' | 'failed'; role?: 'alert' }) {
  return (
    <div
      role={role}
      className={cn(
        'flex flex-col items-center justify-center gap-4 rounded-2xl border border-dashed border-line-strong px-6 py-14 text-center',
        className,
      )}
    >
      <span
        className={cn(
          'flex size-12 items-center justify-center rounded-2xl [&_svg]:size-6',
          tone === 'failed' ? 'bg-status-failed/10 text-status-failed' : 'bg-brand-soft text-brand-strong',
        )}
        aria-hidden
      >
        {icon}
      </span>
      <div className="flex max-w-md flex-col gap-1.5">
        <p className="text-title-md font-semibold text-ink">{title}</p>
        {description && <p className="text-body text-ink-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center justify-center gap-3">{actions}</div>}
    </div>
  );
}

/** Shown when a list or page has nothing to display yet. */
export function EmptyState({ icon = <Inbox />, ...props }: StateMessageProps) {
  return <StateFrame tone="neutral" icon={icon} {...props} />;
}

type ErrorStateProps = StateMessageProps & {
  /** When given, renders a retry button with this (translated) label. */
  onRetry?: () => void;
  retryLabel?: string;
};

/** Shown when loading failed. Never swallow errors into an empty state. */
export function ErrorState({ icon = <TriangleAlert />, onRetry, retryLabel, actions, ...props }: ErrorStateProps) {
  return (
    <StateFrame
      tone="failed"
      role="alert"
      icon={icon}
      actions={
        onRetry || actions ? (
          <>
            {onRetry && retryLabel && (
              <Button variant="secondary" size="sm" onClick={onRetry}>
                <RotateCw />
                {retryLabel}
              </Button>
            )}
            {actions}
          </>
        ) : undefined
      }
      {...props}
    />
  );
}
