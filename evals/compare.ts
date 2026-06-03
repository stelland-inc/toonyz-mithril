import { readFileSync, readdirSync, writeFileSync, mkdirSync } from 'fs';
import { join, dirname } from 'path';
import { fileURLToPath } from 'url';
import type { AggregateEvalResult, EvalKind } from './scorers/index';

const __dirname = dirname(fileURLToPath(import.meta.url));
const BASELINES_DIR = join(__dirname, 'baselines');

interface BaselineEntry {
  sampleId: string;
  overallScore: number;
  scorers: Record<string, number>;
}

export interface Baseline {
  kind: EvalKind;
  timestamp: string;
  results: BaselineEntry[];
}

export interface Regression {
  sampleId: string;
  scorer: string;
  baseline: number;
  current: number;
  delta: number;
}

export function saveBaseline(kind: EvalKind, results: AggregateEvalResult[]): string {
  mkdirSync(BASELINES_DIR, { recursive: true });
  const baseline: Baseline = {
    kind,
    timestamp: new Date().toISOString(),
    results: results.map(r => ({
      sampleId: r.sampleId,
      overallScore: r.overallScore,
      scorers: Object.fromEntries(Object.entries(r.scorers).map(([k, v]) => [k, v.score])),
    })),
  };
  const filename = join(BASELINES_DIR, `${kind}-${Date.now()}.json`);
  writeFileSync(filename, JSON.stringify(baseline, null, 2));
  return filename;
}

export function loadLatestBaseline(kind: EvalKind): Baseline | null {
  try {
    const files = readdirSync(BASELINES_DIR)
      .filter(f => f.startsWith(`${kind}-`) && f.endsWith('.json'))
      .sort()
      .reverse();
    if (files.length === 0) return null;
    return JSON.parse(readFileSync(join(BASELINES_DIR, files[0]), 'utf-8')) as Baseline;
  } catch {
    return null;
  }
}

export function compareToBaseline(
  current: AggregateEvalResult[],
  baseline: Baseline,
  threshold = 0.05,
): { regressions: Regression[]; improvements: Regression[] } {
  const regressions: Regression[] = [];
  const improvements: Regression[] = [];
  const baselineMap = new Map(baseline.results.map(r => [r.sampleId, r]));

  for (const result of current) {
    const base = baselineMap.get(result.sampleId);
    if (!base) continue;

    const overallDelta = result.overallScore - base.overallScore;
    if (overallDelta < -threshold) {
      regressions.push({ sampleId: result.sampleId, scorer: 'overall', baseline: base.overallScore, current: result.overallScore, delta: overallDelta });
    } else if (overallDelta > threshold) {
      improvements.push({ sampleId: result.sampleId, scorer: 'overall', baseline: base.overallScore, current: result.overallScore, delta: overallDelta });
    }

    for (const [name, sr] of Object.entries(result.scorers)) {
      const baseScore = base.scorers[name] ?? 1;
      const delta = sr.score - baseScore;
      if (delta < -threshold) {
        regressions.push({ sampleId: result.sampleId, scorer: name, baseline: baseScore, current: sr.score, delta });
      }
    }
  }

  return { regressions, improvements };
}
