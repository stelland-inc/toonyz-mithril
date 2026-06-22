'use client';

import type { EvalScoreSchemaDoc } from '../services/firestore/types';

interface EvalBadgeProps {
  schemaScore: EvalScoreSchemaDoc | null;
}

export function EvalBadge({ schemaScore }: EvalBadgeProps) {
  if (schemaScore === null) return null;

  if (schemaScore.passed) {
    return (
      <span className="inline-flex items-center rounded-full bg-green-100 px-2 py-0.5 text-xs font-medium text-green-800 dark:bg-green-900/40 dark:text-green-300">
        ✓ Schema
      </span>
    );
  }

  return (
    <span
      className="inline-flex items-center rounded-full bg-red-100 px-2 py-0.5 text-xs font-medium text-red-800 dark:bg-red-900/40 dark:text-red-300 cursor-help"
      title={schemaScore.errors.join('\n')}
    >
      Schema: {schemaScore.error_count} errors
    </span>
  );
}
