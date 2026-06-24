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
};
