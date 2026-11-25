import type { ReactNode } from 'react';
import { cn } from '../lib/cn';

type SectionHeaderProps = {
  title: ReactNode;
  description?: ReactNode;
  /** Small uppercase label above the title. */
  eyebrow?: ReactNode;
  /** Right-aligned element, e.g. a "View all →" link button. */
  action?: ReactNode;
  /** `display` = serif headline (marketing, page titles); `ui` = compact app section. */
  variant?: 'display' | 'ui';
  as?: 'h1' | 'h2' | 'h3';
  align?: 'start' | 'center';
  className?: string;
};

export function SectionHeader({
  title,
  description,
  eyebrow,
  action,
  variant = 'ui',
  as: Heading = 'h2',
  align = 'start',
  className,
}: SectionHeaderProps) {
  const centered = align === 'center';
  return (
    <div
      className={cn(
        'flex gap-4',
        centered ? 'flex-col items-center text-center' : 'flex-col sm:flex-row sm:items-end sm:justify-between',
        className,
      )}
    >
      <div className={cn('flex flex-col gap-2', centered && 'items-center')}>
        {eyebrow && <p className="text-micro font-semibold uppercase text-brand-strong">{eyebrow}</p>}
        <Heading
          className={cn(
            'text-ink',
            variant === 'display' ? 'font-display text-display-lg font-medium' : 'text-title-lg font-semibold',
          )}
        >
          {title}
        </Heading>
        {description && (
          <p className={cn('max-w-2xl text-ink-muted', variant === 'display' ? 'text-body-lg' : 'text-body')}>
            {description}
          </p>
        )}
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}
