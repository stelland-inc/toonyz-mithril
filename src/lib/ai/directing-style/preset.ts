import { NonNegotiableCheck } from "./validate";

export type LightSource = { id: string; label: string; descriptor: string };
export type Composition = { id: string; label: string; descriptor: string };
export type Movement = { id: string; label: string; descriptor: string };

export interface CoreTokens {
  cameraSystem: string;
  lensChoices: string[];
  lightSources: LightSource[];
  compositions: Composition[];
  atmosphereTexture: string;
  movementPrinciples: Movement[];
  gradingPrinciples: string;
  nonNegotiables: string[];
}

export interface StylePreset {
  id: string;
  displayName: string;
  core: CoreTokens;
  assemblyOrder: Array<
    | "camera" | "lens" | "aspect" | "lighting" | "palette"
    | "composition" | "atmosphere" | "movement" | "grading"
    | "attribution" | "negative"
  >;
  /** Positive style-attribution clause emitted for the "attribution" slot. */
  attribution: string;
  /** Raw negative cues; folded into positive language by translateForGemini(). */
  negativeCues: string[];
  /** Preset-specific non-negotiable checks; falls back to WKW_CHECKS when omitted. */
  validationChecks?: NonNegotiableCheck[];
}

const wkwCore: CoreTokens = {
  cameraSystem:
    "anamorphic 35mm film stock, practical-light only, handheld or fluid-head, lens flares permitted",

  lensChoices: ["50mm f/1.4", "85mm f/1.4", "28mm ultra-wide"],

  lightSources: [
    {
      id: "P1",
      label: "tungsten table lamp",
      descriptor:
        "tungsten table lamp casting warm amber spill, hard shadow on adjacent wall",
    },
    {
      id: "P2",
      label: "neon sign",
      descriptor:
        "neon sign glow, saturated colour cast (red, pink, or blue), flickering edge light",
    },
    {
      id: "P3",
      label: "LED strip",
      descriptor:
        "LED strip underlighting, cool teal or acid-white practical source",
    },
    {
      id: "P4",
      label: "street lamp / sodium vapour",
      descriptor:
        "sodium vapour street lamp, orange-yellow overhead wash, deep coloured shadows beneath",
    },
    {
      id: "P5",
      label: "window backlight",
      descriptor:
        "motivated window backlight, overexposed rim, silhouetted interior subject",
    },
    {
      id: "P6",
      label: "reflector-bounced sunlight",
      descriptor:
        "reflector-bounced natural sunlight, soft warm fill, high-contrast daylight exterior",
    },
    {
      id: "P7",
      label: "candle / match flame",
      descriptor:
        "candle or match flame, intimate flicker, warm amber corona, deep penumbra",
    },
  ],

  compositions: [
    {
      id: "C1",
      label: "rule-of-thirds off-centre subject",
      descriptor:
        "rule-of-thirds off-centre subject placement, ample negative space on one side",
    },
    {
      id: "C2",
      label: "foreground frame-within-frame",
      descriptor:
        "foreground frame-within-frame using lattice, venetian blinds, or doorway arch",
    },
    {
      id: "C3",
      label: "extreme negative space",
      descriptor:
        "extreme negative space dominating the frame, subject anchored to corner or edge",
    },
    {
      id: "C4",
      label: "rack-focus isolation",
      descriptor:
        "rack-focus isolation pulling from foreground detail to subject, shallow depth of field",
    },
    {
      id: "C5",
      label: "overlapping reflections",
      descriptor:
        "overlapping reflections in wet glass, rain-slicked surface, or mirror panel",
    },
    {
      id: "C6",
      label: "slow lateral dolly reframe",
      descriptor:
        "slow lateral dolly reframe, subject drifts across frame as environment slides",
    },
    {
      id: "C7",
      label: "dutch tilt",
      descriptor: "subtle dutch tilt no greater than 12 degrees, unsettling unease",
    },
    {
      id: "C8",
      label: "crowded urban frame",
      descriptor:
        "crowded urban frame, subject partially obscured by anonymous pedestrians and signage",
    },
    {
      id: "C9",
      label: "single-subject silhouette",
      descriptor:
        "single-subject silhouette against luminous background, form defined by rim light only",
    },
  ],

  atmosphereTexture:
    "fine silver-halide grain (ISO 400–800), halation bloom on practicals, lens diffusion glow, optional step-printing at 12fps playback",

  movementPrinciples: [
    {
      id: "M1",
      label: "slow rack-focus",
      descriptor: "slow rack-focus shift revealing or concealing subject within the same shot",
    },
    {
      id: "M2",
      label: "lateral tracking shot",
      descriptor:
        "lateral tracking shot, camera moves parallel to subject, environment streams behind",
    },
    {
      id: "M3",
      label: "freeze-frame cut",
      descriptor:
        "freeze-frame cut at peak emotional moment, time suspended in a single grain-heavy still",
    },
    {
      id: "M4",
      label: "slow-motion undercrank",
      descriptor:
        "slow-motion undercrank (overcranked playback), motion stretched to reveal texture of gesture",
    },
    {
      id: "M5",
      label: "handheld micro-tremble",
      descriptor:
        "handheld micro-tremble, slight organic instability suggesting intimate observational proximity",
    },
    {
      id: "M6",
      label: "static locked-off wait",
      descriptor:
        "static locked-off wait, camera holds on empty space before or after subject exits frame",
    },
  ],

  gradingPrinciples:
    "split-tone: warm amber/orange shadows, cool teal/emerald or magenta highlights; avoid neutral grey midtones",

  nonNegotiables: [
    "visible practical light source in frame (tungsten, neon, candle, or sodium vapour)",
    "coloured (non-black) shadows — amber, teal, crimson, or emerald shadow fill",
    "textured surfaces — textile, wet concrete, rough plaster, peeling paint",
    "grain and halation present — silver-halide grain plus bloom on bright practicals",
    "offset composition — subject not centred, rule-of-thirds or negative space dominant",
    "graded palette — no neutral grey allowed, warm-cool split-tone throughout",
    "anamorphic bokeh — oval, stretched out-of-focus highlights",
    "motivated lighting only — every light source visible or implied by scene geography",
    "cinematic aspect ratio — 1.66:1, 1.85:1, or equivalent wide-format framing",
    "film stock texture — 35mm, silver-halide, ISO 400–800 visual character",
  ],
};

export const WKW_PRESET: StylePreset = {
  id: "wkw",
  displayName: "Wong Kar-wai Universal",
  core: wkwCore,
  assemblyOrder: [
    "camera",
    "lens",
    "aspect",
    "lighting",
    "palette",
    "composition",
    "atmosphere",
    "movement",
    "grading",
    "attribution",
    "negative",
  ],
  attribution:
    "anime style, hand-drawn animation, Wong Kar-wai animated film, Christopher Doyle cinematography reimagined in anime, lush painterly backgrounds, expressive linework, cinematic anime still",
  negativeCues: [
    "avoid flat unmotivated lighting",
    "avoid neutral grey palette",
    "avoid centred composition",
    "avoid clean digital sharpness",
  ],
  // validationChecks omitted → validate() falls back to WKW_CHECKS.
};

// ---------------------------------------------------------------------------
// Piccoma webtoon-origin AI animation PV
//
// Derived from the "웹툰 원작 AI 애니메이션 PV" directing-grammar analysis of 6
// Piccoma anime PVs. This look is deliberately the INVERSE of WKW: high-key,
// grainless, evenly (un)motivated illustration lighting, smooth digital tween
// motion, and a direct-to-camera gaze. Its non-negotiables and validation
// checks are therefore distinct from WKW's.
// ---------------------------------------------------------------------------

const piccomaCore: CoreTokens = {
  cameraSystem:
    "static webtoon illustration animated via smooth digital tween, eye-level frontal framing, locked-off camera with zero handheld shake and smooth optical-smear-free motion",

  // Illustration-native — no optical lens system. Left empty; the "lens" slot
  // is intentionally excluded from assemblyOrder below.
  lensChoices: [],

  lightSources: [
    {
      id: "L1",
      label: "even ambient glow",
      descriptor:
        "flat even ambient glow across the whole figure, airbrushed soft rim-light, unmotivated even illumination lighting the face uniformly",
    },
    {
      id: "L2",
      label: "magic effect emission",
      descriptor:
        "magic-circle, aura, and eye-highlight emission act as the dominant light source and set the scene colour temperature",
    },
    {
      id: "L3",
      label: "soft diffusion",
      descriptor:
        "soft diffused near-shadowless product-shot lighting, catalogue / beauty-ad even illumination",
    },
    {
      id: "L4",
      label: "power-reveal backlight",
      descriptor:
        "rim / back light silhouette reserved for the power-reveal hero cut",
    },
  ],

  compositions: [
    {
      id: "C1",
      label: "centered close-up",
      descriptor:
        "centered single-character close-up, background thrown out of focus, direct gaze toward camera",
    },
    {
      id: "C2",
      label: "symmetric two-shot",
      descriptor:
        "symmetric two-shot, characters mirrored left / right facing each other (romance) or back-to-back (conflict)",
    },
    {
      id: "C3",
      label: "text-image layout",
      descriptor:
        "text-image layout reserving lower-third negative space for title copy and dialogue",
    },
    {
      id: "C4",
      label: "power-reveal full shot",
      descriptor:
        "power-reveal full shot, low-angle silhouette or backlit hero framing, used once or twice for maximum impact",
    },
  ],

  atmosphereTexture:
    "high-key bright grade, clean digital finish, grainless and halation-free, particle overlay (light dust / petals / magic sparks) drifting in local loops, title-card space reserved in the lower third",

  movementPrinciples: [
    {
      id: "M1",
      label: "Ken-Burns zoom / pan",
      descriptor:
        "slow Ken-Burns push-in / pull-out over the static illustration, timed to the beat",
    },
    {
      id: "M2",
      label: "multi-layer parallax",
      descriptor:
        "multi-layer parallax — background / mid-ground / character / foreground particle layers drift at different speeds for 2.5D depth",
    },
    {
      id: "M3",
      label: "local loop animation",
      descriptor:
        "local loop animation — hair sway, cloth flutter, eye blink, magic-circle rotation, particle drift; a living still, not full acting",
    },
  ],

  gradingPrinciples:
    "high-key: keep shadows saturated and readable, never crushed to black, bright vivid tone; skin pushed bright and clear toward pastel; highest saturation reserved for magic / emotion accents",

  nonNegotiables: [
    "uniform bright lighting — even ambient / rim glow, never single-source low-key gloom",
    "gaze by format — direct-to-camera gaze for PV cuts, eye-to-partner gaze for episode cuts",
    "smooth digital tween motion — no handheld shake, no step-printing smear",
    "palette as genre code — midnight-navy = action, warm-rose = villainess, low-sat green = nature fantasy, monochromatic-blue = possession",
    "reserve title / text negative space at the framing stage, not after",
  ],
};

const PICCOMA_CHECKS: NonNegotiableCheck[] = [
  { label: "High-key bright grade", keywords: ["high-key", "bright", "clean digital", "vivid"] },
  {
    label: "Even / unmotivated lighting",
    keywords: ["ambient", "rim-light", "rim light", "diffusion", "airbrush", "uniformly lit"],
  },
  {
    label: "Digital tween motion",
    keywords: ["tween", "ken-burns", "parallax", "push-in", "pull-out", "loop"],
  },
  { label: "Direct / eye-level gaze", keywords: ["gaze", "toward camera", "eye-level", "frontal"] },
  {
    label: "Genre-coded palette",
    keywords: ["palette", "navy", "rose", "green", "monochromatic", "gold", "beige"],
  },
  { label: "Particle overlay", keywords: ["particle", "petals", "sparks", "dust", "glow"] },
  {
    label: "Centered / symmetric composition",
    keywords: ["centered", "centred", "symmetric", "close-up", "two-shot", "negative space", "lower third"],
  },
  { label: "Clean finish (no grain)", keywords: ["clean digital", "clean finish", "high-key"] },
  { label: "Reserved title / text space", keywords: ["title-card", "lower third", "negative space"] },
];

export const PICCOMA_PV_PRESET: StylePreset = {
  id: "piccoma-pv",
  displayName: "Piccoma",
  core: piccomaCore,
  // Note: no "lens" slot — this look is illustration-native, not lens-based.
  assemblyOrder: [
    "camera",
    "aspect",
    "lighting",
    "palette",
    "composition",
    "atmosphere",
    "movement",
    "grading",
    "attribution",
    "negative",
  ],
  attribution:
    "anime style, webtoon-origin AI animation PV, high-key idol-grade key art, clean cel-shaded 2D anime, bright vivid promotional anime still",
  // Phrased positively on purpose: Gemini responds to affirmative cues, and this
  // avoids the generic no/without → positive rewrite in translateForGemini()
  // mangling hyphenated terms (e.g. "low-key") mid-sentence.
  negativeCues: [
    "grainless clean digital finish",
    "halation-free bright highlights",
    "locked tween motion with zero handheld shake",
    "high-key exposure, never underexposed",
    "bright clear pastel skin, never muddy or desaturated",
  ],
  validationChecks: PICCOMA_CHECKS,
};
