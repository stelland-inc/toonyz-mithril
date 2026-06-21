import type { EvalKind, AggregateEvalResult, ScorerResult } from './types';
import { scoreStructural } from './structural';
import { scoreRequiredFields } from './requiredFields';
import { scorePlaceholderLeakage } from './placeholderLeakage';
import { scoreClipSanity } from './clipSanity';
import { scoreBlockedContent } from './blockedContent';
import { scoreImageOutput } from './imageOutput';
import { scoreTemplateAdherence } from './templateAdherence';

export * from './types';
export { scoreStructural } from './structural';
export { scoreRequiredFields } from './requiredFields';
export { scorePlaceholderLeakage } from './placeholderLeakage';
export { scoreClipSanity } from './clipSanity';
export { scoreBlockedContent } from './blockedContent';
export { scoreImageOutput } from './imageOutput';
export { scoreTemplateAdherence } from './templateAdherence';

export function runEval(
  sampleId: string,
  kind: EvalKind,
  output: unknown,
  expectPass: boolean,
): AggregateEvalResult {
  const scorers: Record<string, ScorerResult> = {
    structural: scoreStructural(kind, output),
    requiredFields: scoreRequiredFields(kind, output),
    placeholderLeakage: scorePlaceholderLeakage(output),
    blockedContent: scoreBlockedContent(output),
  };

  if (kind === 'storyboard') {
    scorers.clipSanity = scoreClipSanity(output);
    scorers.templateAdherence = scoreTemplateAdherence(output);
  } else {
    scorers.imageOutput = scoreImageOutput(output);
  }

  const scores = Object.values(scorers).map(r => r.score);
  const overallScore = scores.reduce((a, b) => a + b, 0) / scores.length;
  // A sample passes only if the average is high AND no individual scorer hard-failed (score=0).
  const passed = overallScore >= 0.8 && scores.every(s => s > 0);

  return { sampleId, kind, expectPass, scorers, overallScore, passed };
}
