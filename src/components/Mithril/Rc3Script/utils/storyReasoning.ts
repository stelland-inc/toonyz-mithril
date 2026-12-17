/**
 * Production overhaul (2026-12-18): the Story Reasoning review stored on a direction (`storyReasoning`, written by
 * `mithril-backend/app/core/rc4_story_reasoning_review.py`). Read defensively: anything that does not look like a
 * review item is left out. Advice only: a critical issue is a warning, never a blocking error.
 */
import type { TranslationKey } from '@/lib/i18n';

export const STORY_REASONING_CODES = [
  'MISSING_BEAT',
  'BROKEN_CAUSE',
  'MOTIVATION_CONTRADICTION',
  'CHRONOLOGY',
  'SETUP_WITHOUT_PAYOFF',
  'PAYOFF_WITHOUT_SETUP',
  'KNOWLEDGE_LEAK',
  'UNNATURAL_TRANSITION',
  'PACING',
  'FACT_CONTRADICTION',
  'IMPOSSIBLE_STAGING',
] as const;
export type StoryReasoningCode = (typeof STORY_REASONING_CODES)[number];

export const STORY_REASONING_STAGES = ['story_understanding', 'adaptation', 'direction', 'storyboard', 'unknown'] as const;
export type StoryReasoningStage = (typeof STORY_REASONING_STAGES)[number];

export interface StoryReasoningIssue {
  code: StoryReasoningCode;
  severity: 'critical' | 'major' | 'minor';
  refs: string[];
  introducedAt: StoryReasoningStage;
  why: string;
  fix: string;
}

export interface StoryReasoningView {
  status: 'ok' | 'failed' | 'skipped';
  issues: StoryReasoningIssue[];
  /** The review read an older version of the shots than the one shown now. */
  stale: boolean;
}

const strings = (value: unknown): string[] => (Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : []);

function readIssue(raw: unknown): StoryReasoningIssue | null {
  if (!raw || typeof raw !== 'object') return null;
  const item = raw as Record<string, unknown>;
  const code = STORY_REASONING_CODES.find((c) => c === item.code);
  const severity = item.severity === 'critical' || item.severity === 'major' || item.severity === 'minor' ? item.severity : null;
  if (!code || !severity || typeof item.why !== 'string' || typeof item.fix !== 'string') return null;
  const stage = STORY_REASONING_STAGES.find((s) => s === item.introducedAt) ?? 'unknown';
  return { code, severity, refs: strings(item.refs), introducedAt: stage, why: item.why, fix: item.fix };
}

/** The review of `direction`, or null when there is none to show. */
export function readStoryReasoning(direction: { storyReasoning?: unknown; directionDigest?: string | null }): StoryReasoningView | null {
  const raw = direction.storyReasoning;
  if (!raw || typeof raw !== 'object') return null;
  const record = raw as Record<string, unknown>;
  const status = record.status === 'ok' || record.status === 'failed' || record.status === 'skipped' ? record.status : null;
  if (!status) return null;
  const issues = Array.isArray(record.issues) ? record.issues.map(readIssue).filter((i): i is StoryReasoningIssue => i !== null) : [];
  const reviewed = typeof record.directionDigest === 'string' ? record.directionDigest : null;
  const stale = Boolean(reviewed && direction.directionDigest && reviewed !== direction.directionDigest);
  return { status, issues, stale };
}

/** Each code's plain name on the review rail. */
export const STORY_REASONING_CODE_WORDS: Record<StoryReasoningCode, TranslationKey> = {
  MISSING_BEAT: 'rc4_story_reasoning_code_MISSING_BEAT',
  BROKEN_CAUSE: 'rc4_story_reasoning_code_BROKEN_CAUSE',
  MOTIVATION_CONTRADICTION: 'rc4_story_reasoning_code_MOTIVATION_CONTRADICTION',
  CHRONOLOGY: 'rc4_story_reasoning_code_CHRONOLOGY',
  SETUP_WITHOUT_PAYOFF: 'rc4_story_reasoning_code_SETUP_WITHOUT_PAYOFF',
  PAYOFF_WITHOUT_SETUP: 'rc4_story_reasoning_code_PAYOFF_WITHOUT_SETUP',
  KNOWLEDGE_LEAK: 'rc4_story_reasoning_code_KNOWLEDGE_LEAK',
  UNNATURAL_TRANSITION: 'rc4_story_reasoning_code_UNNATURAL_TRANSITION',
  PACING: 'rc4_story_reasoning_code_PACING',
  FACT_CONTRADICTION: 'rc4_story_reasoning_code_FACT_CONTRADICTION',
  IMPOSSIBLE_STAGING: 'rc4_story_reasoning_code_IMPOSSIBLE_STAGING',
};

/** Each stage's plain name ("where it started"). */
export const STORY_REASONING_STAGE_WORDS: Record<StoryReasoningStage, TranslationKey> = {
  story_understanding: 'rc4_story_reasoning_stage_story_understanding',
  adaptation: 'rc4_story_reasoning_stage_adaptation',
  direction: 'rc4_story_reasoning_stage_direction',
  storyboard: 'rc4_story_reasoning_stage_storyboard',
  unknown: 'rc4_story_reasoning_stage_unknown',
};
