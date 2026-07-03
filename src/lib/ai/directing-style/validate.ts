export interface ValidationResult {
  passed: string[];
  warnings: string[];
}

export interface NonNegotiableCheck {
  label: string;
  keywords: string[];
}

export const WKW_CHECKS: NonNegotiableCheck[] = [
  {
    label: "Visible practical light source",
    keywords: ["practical", "tungsten", "neon", "lamp", "candle", "sodium"],
  },
  {
    label: "Coloured (non-black) shadows",
    keywords: ["shadow", "amber", "teal", "crimson", "coloured shadow"],
  },
  {
    label: "Textured surfaces",
    keywords: ["texture", "grain", "textile", "wet", "slicked", "rough", "plaster"],
  },
  {
    label: "Grain + halation present",
    keywords: ["grain", "halation"],
  },
  {
    label: "Offset composition",
    keywords: ["off-centre", "rule-of-thirds", "offset", "negative space", "frame-within-frame"],
  },
  {
    label: "Graded palette (not neutral)",
    keywords: ["split-tone", "amber", "emerald", "graded", "warm", "cool"],
  },
  {
    label: "Anamorphic bokeh",
    keywords: ["anamorphic", "bokeh"],
  },
  {
    label: "Motivated lighting only",
    keywords: ["motivated", "practical-light only", "practical light"],
  },
  {
    label: "Cinematic aspect ratio",
    keywords: ["aspect ratio", "1.66", "1.85", "16:9", "anamorphic"],
  },
  {
    label: "Film stock texture",
    keywords: ["film stock", "35mm", "silver-halide", "iso"],
  },
];

export function validate(
  prompt: string,
  checks: NonNegotiableCheck[] = WKW_CHECKS
): ValidationResult {
  const lower = prompt.toLowerCase();
  const passed: string[] = [];
  const warnings: string[] = [];

  for (const check of checks) {
    const hit = check.keywords.some((kw) => lower.includes(kw.toLowerCase()));
    if (hit) {
      passed.push(check.label);
    } else {
      warnings.push(
        `MISSING: "${check.label}" — expected one of: ${check.keywords.join(", ")}`
      );
    }
  }

  return { passed, warnings };
}
