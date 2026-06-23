'use client';

interface StyleWarningBadgeProps {
  warnings: string[];
}

export function StyleWarningBadge({ warnings }: StyleWarningBadgeProps) {
  if (warnings.length === 0) return null;

  return (
    <span
      className="inline-flex items-center rounded-full bg-yellow-100 px-2 py-0.5 text-xs font-medium text-yellow-800 dark:bg-yellow-900/40 dark:text-yellow-300 cursor-help"
      title={warnings.join('\n')}
    >
      ⚠ Style: {warnings.length} missing
    </span>
  );
}
