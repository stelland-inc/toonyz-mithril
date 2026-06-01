/**
 * Eval harness entry point.
 *
 * Usage:
 *   npm run eval                          # prompt-eval (default)
 *   npm run eval -- --save-baseline       # run prompt-eval and save scores as new baseline
 *   npm run eval -- --threshold=0.1       # set regression threshold to 10% (default 5%)
 *   npm run eval:route                    # route-eval (vitest suite)
 *
 * Modes:
 *   prompt-eval  Loads golden fixture datasets, runs all scorers, compares to saved baselines.
 *                Non-live: no real AI calls. Run any time to check for regressions.
 *
 *   route-eval   Invokes Next.js API route handlers with mocked AI dependencies.
 *                Run via vitest: npm run eval:route
 *
 * Updating baselines after intentional prompt improvements:
 *   1. Make the prompt change and verify output quality manually.
 *   2. Update the golden fixtures in evals/golden/ if expected output shape changes.
 *   3. Run: npm run eval -- --save-baseline
 *   4. Commit both the prompt change and the new baseline file.
 */

import { runPromptEval } from './runners/prompt-eval';

const args = process.argv.slice(2);
const mode = args.find(a => a.startsWith('--mode='))?.split('=')[1]
  ?? (args.includes('--mode') ? args[args.indexOf('--mode') + 1] : 'prompt-eval');
const shouldSaveBaseline = args.includes('--save-baseline');
const thresholdArg = args.find(a => a.startsWith('--threshold='));
const threshold = thresholdArg ? parseFloat(thresholdArg.split('=')[1]) : 0.05;

if (mode === 'prompt-eval') {
  runPromptEval({ saveBaseline: shouldSaveBaseline, threshold })
    .then(results => {
      const unexpected = results.filter(r => r.passed !== r.expectPass);
      if (unexpected.length > 0) {
        console.error(`\n${unexpected.length} sample(s) did not match expected outcome — see above`);
        process.exit(1);
      }
      process.exit(0);
    })
    .catch((err: unknown) => {
      console.error('Eval failed:', err);
      process.exit(1);
    });
} else if (mode === 'route-eval') {
  console.log('route-eval runs via vitest. Use: npm run eval:route');
  process.exit(0);
} else {
  console.error(`Unknown mode: "${mode}". Valid modes: prompt-eval, route-eval`);
  process.exit(1);
}
