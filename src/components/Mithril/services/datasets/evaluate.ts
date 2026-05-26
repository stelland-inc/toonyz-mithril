import type { D1Record, EvaluationReport, CharacterEvaluation } from "./types";
import type { AdaptedScene } from "../firestore/types";

function runConsistencyChecks(d1: D1Record): string[] {
  const issues: string[] = [];

  if (d1.shots.length === 0) issues.push("no_shots");

  const missingCutIds = d1.shots.filter(s => !s.cut_id).length;
  if (missingCutIds > 0) issues.push(`missing_cut_id:${missingCutIds}`);

  if (d1.shots.length > 0) {
    const standardCount = d1.shots.filter(s => s.shot_type === "standard").length;
    if (standardCount / d1.shots.length > 0.5) {
      issues.push(`high_standard_shot_ratio:${standardCount}/${d1.shots.length}`);
    }
  }

  const emptyReasons = d1.adaptation_log.filter(e => !e.reason || e.reason.length < 10).length;
  if (emptyReasons > 0) issues.push(`missing_adaptation_reason:${emptyReasons}`);

  const missingOutputCuts = d1.adaptation_log.filter(
    e => e.action !== "remove" && e.output_cuts.length === 0,
  ).length;
  if (missingOutputCuts > 0) issues.push(`missing_output_cuts:${missingOutputCuts}`);

  return issues;
}

function computeScore(perCharacter: CharacterEvaluation[], consistencyIssues: string[]): number {
  let score = 100;
  for (const c of perCharacter) {
    if (c.wantScore < 2) score -= 15;
    if (c.needScore < 2) score -= 10;
  }
  score -= consistencyIssues.length * 10;
  return Math.max(0, score);
}

export async function evaluateD1Semantics(
  d1: D1Record,
  sourceText: string,
  adaptedScenes: AdaptedScene[],
): Promise<EvaluationReport> {
  const consistencyIssues = runConsistencyChecks(d1);
  let perCharacter: CharacterEvaluation[] = [];

  const sentientCharacters = d1.characters.filter(c => c.want || c.need);

  if (sentientCharacters.length > 0 && sourceText) {
    const response = await fetch("/api/datasets/evaluate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        sourceText,
        adaptedScenes,
        characters: sentientCharacters.map(c => ({
          name: c.name,
          description: c.description ?? "",
          want: c.want,
          need: c.need,
        })),
      }),
    });

    if (response.ok) {
      const data = await response.json() as { perCharacter: CharacterEvaluation[] };
      perCharacter = data.perCharacter ?? [];
    }
  }

  const overallScore = computeScore(perCharacter, consistencyIssues);

  return {
    overallScore,
    perCharacter,
    consistencyIssues,
    repairedFields: [],
    passed: overallScore >= 70,
  };
}
