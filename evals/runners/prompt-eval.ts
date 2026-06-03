import { runEval, type AggregateEvalResult, type GoldenDataset } from '../scorers/index';
import { saveBaseline, loadLatestBaseline, compareToBaseline } from '../compare';
import storyboardGolden from '../golden/storyboard.json';
import imageGolden from '../golden/image.json';

function icon(score: number): string {
  if (score >= 0.8) return '✓';
  if (score >= 0.5) return '~';
  return '✗';
}

function printEvalResult(r: AggregateEvalResult): void {
  const matchesExpect = r.passed === r.expectPass;
  const status = matchesExpect
    ? r.passed ? '✓ PASS' : '✓ FAIL (expected)'
    : r.passed ? '! UNEXPECTED PASS' : '✗ FAIL (expected pass)';
  const pct = (r.overallScore * 100).toFixed(1);
  console.log(`\n  [${r.sampleId}] ${status}  overall=${pct}%`);
  for (const [name, result] of Object.entries(r.scorers)) {
    const scorePct = (result.score * 100).toFixed(0).padStart(3);
    const firstNote = result.notes[0] ? ` — ${result.notes[0]}` : '';
    console.log(`    ${icon(result.score)} ${name.padEnd(20)} ${scorePct}%${firstNote}`);
  }
}

function printRegressions(kind: string, regressions: { sampleId: string; scorer: string; baseline: number; current: number; delta: number }[]): void {
  if (regressions.length === 0) return;
  console.log(`\n⚠  ${kind.toUpperCase()} REGRESSIONS (vs baseline):`);
  for (const r of regressions) {
    const base = (r.baseline * 100).toFixed(1);
    const curr = (r.current * 100).toFixed(1);
    const delta = (r.delta * 100).toFixed(1);
    console.log(`   ${r.sampleId}/${r.scorer}: ${base}% → ${curr}% (Δ${delta}%)`);
  }
}

export async function runPromptEval(options: { saveBaseline: boolean; threshold: number }): Promise<AggregateEvalResult[]> {
  const allResults: AggregateEvalResult[] = [];

  // --- Storyboard eval ---
  console.log('\n══════════════════════ STORYBOARD EVAL ══════════════════════');
  const sbSamples = (storyboardGolden as unknown as GoldenDataset).samples;
  const sbResults: AggregateEvalResult[] = [];
  for (const sample of sbSamples) {
    const result = runEval(sample.id, 'storyboard', sample.output, sample.expectPass);
    sbResults.push(result);
    printEvalResult(result);
  }
  allResults.push(...sbResults);

  const sbBaseline = loadLatestBaseline('storyboard');
  if (sbBaseline) {
    const { regressions } = compareToBaseline(sbResults, sbBaseline, options.threshold);
    printRegressions('storyboard', regressions);
  } else {
    console.log('\n  (no storyboard baseline — run with --save-baseline to create one)');
  }

  // --- Image eval ---
  console.log('\n══════════════════════ IMAGE EVAL ════════════════════════════');
  const imgSamples = (imageGolden as unknown as GoldenDataset).samples;
  const imgResults: AggregateEvalResult[] = [];
  for (const sample of imgSamples) {
    const result = runEval(sample.id, 'image', sample.output, sample.expectPass);
    imgResults.push(result);
    printEvalResult(result);
  }
  allResults.push(...imgResults);

  const imgBaseline = loadLatestBaseline('image');
  if (imgBaseline) {
    const { regressions } = compareToBaseline(imgResults, imgBaseline, options.threshold);
    printRegressions('image', regressions);
  } else {
    console.log('\n  (no image baseline — run with --save-baseline to create one)');
  }

  // --- Save baseline ---
  if (options.saveBaseline) {
    const sbFile = saveBaseline('storyboard', sbResults);
    const imgFile = saveBaseline('image', imgResults);
    console.log(`\nBaseline saved:\n  ${sbFile}\n  ${imgFile}`);
  }

  // --- Summary ---
  const matched = allResults.filter(r => r.passed === r.expectPass).length;
  const regressionCount = allResults.filter(r => !r.passed && r.expectPass).length;
  console.log('\n══════════════════════ SUMMARY ═══════════════════════════════');
  console.log(`  ${matched}/${allResults.length} samples matched expected outcome`);
  if (regressionCount > 0) {
    console.log(`  ${regressionCount} sample(s) failed that were expected to pass`);
  }

  return allResults;
}
