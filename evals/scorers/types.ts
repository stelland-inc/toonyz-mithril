export interface ScorerResult {
  score: number;
  breakdown: Record<string, unknown>;
  notes: string[];
}

export type EvalKind = 'storyboard' | 'image';

export interface EvalSample {
  id: string;
  genre?: string;
  length?: string;
  hasReference?: boolean;
  description?: string;
  expectPass: boolean;
  output: unknown;
}

export interface GoldenDataset {
  samples: EvalSample[];
}

export interface AggregateEvalResult {
  sampleId: string;
  kind: EvalKind;
  expectPass: boolean;
  scorers: Record<string, ScorerResult>;
  overallScore: number;
  passed: boolean;
}
