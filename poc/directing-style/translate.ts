import { StylePreset } from "./preset";
import { Card } from "./cards";
import { Scene } from "./scenes";

export function assemble(preset: StylePreset, card: Card, scene: Scene): string {
  const { core, assemblyOrder } = preset;
  const slots: string[] = [];

  for (const slot of assemblyOrder) {
    switch (slot) {
      case "camera":
        slots.push(core.cameraSystem);
        break;

      case "lens":
        slots.push(
          `${card.lensBias}, anamorphic bokeh, ${core.lensChoices.join(" / ")}`
        );
        break;

      case "aspect":
        slots.push(`aspect ratio ${card.aspect}`);
        break;

      case "lighting": {
        const top3 = core.lightSources.slice(0, 3).map((ls) => ls.descriptor).join("; ");
        slots.push(`${card.lightingBias}; available light sources: ${top3}`);
        break;
      }

      case "palette":
        slots.push(`colour palette: ${card.palette.join(", ")}`);
        break;

      case "composition": {
        const c1 = core.compositions[0]?.descriptor ?? "";
        const c2 = core.compositions[1]?.descriptor ?? "";
        const motifs = card.signatureMotifs.slice(0, 3).join(", ");
        slots.push(`${c1}; ${c2}; signature motifs: ${motifs}`);
        break;
      }

      case "atmosphere":
        slots.push(core.atmosphereTexture);
        break;

      case "movement": {
        const mvDesc = core.movementPrinciples
          .slice(0, 3)
          .map((m) => m.descriptor)
          .join("; ");
        slots.push(mvDesc);
        break;
      }

      case "grading":
        slots.push(core.gradingPrinciples);
        break;

      case "attribution":
        slots.push(
          "anime style, hand-drawn animation, Wong Kar-wai animated film, Christopher Doyle cinematography reimagined in anime, lush painterly backgrounds, expressive linework, cinematic anime still"
        );
        break;

      case "negative":
        // Negative tokens are intentionally left here as raw text and will be
        // folded into positive language by translateForGemini()
        slots.push(
          "avoid flat unmotivated lighting, avoid neutral grey palette, avoid centred composition, avoid clean digital sharpness"
        );
        break;
    }
  }

  const sceneBlock = `Subject: ${scene.subject}. Location: ${scene.location}. Action: ${scene.action}.`;
  return slots.join(", ") + " — " + sceneBlock;
}

// Mapping of negative patterns to their positive equivalents
const NEGATIVE_MAP: Array<[RegExp, string]> = [
  [/avoid flat unmotivated lighting/gi, "richly motivated practical lighting only"],
  [/avoid neutral grey palette/gi, "fully graded warm-cool split-tone palette throughout"],
  [/avoid centred composition/gi, "strong off-centre rule-of-thirds or negative-space composition"],
  [/avoid clean digital sharpness/gi, "organic 35mm grain and analogue texture present"],
  [/\bno\s+(\w+(?:\s+\w+){0,3})\b/gi, "with $1 absent from frame"],
  [/\bwithout\s+(\w+(?:\s+\w+){0,3})\b/gi, "$1 deliberately excluded"],
  [/\bexclude\s+(\w+(?:\s+\w+){0,3})\b/gi, "scene free of $1"],
  [/--no\s+\S+/gi, ""],
];

export function translateForGemini(rawPrompt: string): string {
  let prompt = rawPrompt;
  for (const [pattern, replacement] of NEGATIVE_MAP) {
    prompt = prompt.replace(pattern, replacement);
  }
  // Strip any remaining --flag tokens
  prompt = prompt.replace(/--\S+/g, "").replace(/\s{2,}/g, " ").trim();
  return prompt;
}

export function resolveAspect(
  cardAspect: string,
  projectFormat: "landscape" | "portrait" | "square"
): string {
  if (projectFormat === "portrait") return "9:16";
  if (projectFormat === "square") return "1:1";
  // landscape: map cinematic ratios to 16:9
  // 1.66:1 and 1.85:1 both map to 16:9 for Gemini compatibility
  return "16:9";
}
