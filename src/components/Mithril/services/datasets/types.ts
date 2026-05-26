export interface D1Meta {
  ip: string;
  genre: string;
  episode: number;
  format_sec: number;
  platform: string;
  central_emotion: string;
}

export interface D1AdaptationEntry {
  id: string;
  original: string;
  action: "keep" | "compress" | "transform" | "remove";
  reason: string;
  output_cuts: string[];
}

export interface CharacterEvaluation {
  name: string;
  wantScore: 1 | 2 | 3;
  needScore: 1 | 2 | 3;
  issues: string[];
}

export interface EvaluationReport {
  overallScore: number;
  perCharacter: CharacterEvaluation[];
  consistencyIssues: string[];
  repairedFields: string[];
  passed: boolean;
}

export interface D1Character {
  name: string;
  description?: string;
  want: string;
  need: string;
  speech: string;
}

export interface D1Shot {
  cut_id: string;
  time: string;
  shot_type: string;
  angle: string;
  movement: string;
  key_pose: string;
  emotion: string;
  color_hex: string;
  technique: string[];
  dialogue: string;
  sound: string;
  hook_type: string | null;
  render_complexity: string;
  transition: string;
}

export interface D1Record {
  dataset_id: string;
  review_status: "pending" | "needs_review";
  meta: D1Meta;
  adaptation_log: D1AdaptationEntry[];
  characters: D1Character[];
  shots: D1Shot[];
  qa: { score: number; fails: string[] };
  evaluation?: EvaluationReport;
}

export interface D2Rule {
  cut_id: string;
  shot_type: string;
  angle: string;
  movement: string;
  emotion: string;
  hook_type: string | null;
  transition: string;
  render_complexity: string;
}

export interface D2Record {
  dataset_id: string;
  source_d1_id: string;
  rules: D2Rule[];
}

export interface PendingDataset {
  d1: D1Record;
  d2: D2Record;
  partIndex: number;
}
