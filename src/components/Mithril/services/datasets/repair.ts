import type { D1Record, EvaluationReport } from "./types";
import type { AdaptedScene } from "../firestore/types";

export async function repairD1(
  d1: D1Record,
  evaluation: EvaluationReport,
  sourceText: string,
  adaptedScenes: AdaptedScene[],
): Promise<D1Record> {
  const toRepair = evaluation.perCharacter
    .filter(c => c.wantScore < 2 || c.needScore < 2)
    .map(c => {
      const character = d1.characters.find(ch => ch.name === c.name);
      return { name: c.name, description: character?.description ?? "" };
    });

  if (toRepair.length === 0) return d1;

  const response = await fetch("/api/datasets/repair", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sourceText, adaptedScenes, characters: toRepair }),
  });

  if (!response.ok) return d1;

  const data = await response.json() as { repairs: { name: string; want: string; need: string }[] };
  const repairedFields: string[] = [];

  const patchedCharacters = d1.characters.map(character => {
    const repair = data.repairs.find(r => r.name === character.name);
    if (!repair) return character;

    const charEval = evaluation.perCharacter.find(e => e.name === character.name);
    const patched = { ...character };

    if (charEval && charEval.wantScore < 2 && repair.want) {
      patched.want = repair.want;
      repairedFields.push(`${character.name}.want`);
    }
    if (charEval && charEval.needScore < 2 && repair.need) {
      patched.need = repair.need;
      repairedFields.push(`${character.name}.need`);
    }

    return patched;
  });

  return {
    ...d1,
    characters: patchedCharacters,
    evaluation: d1.evaluation ? { ...d1.evaluation, repairedFields } : undefined,
  };
}
