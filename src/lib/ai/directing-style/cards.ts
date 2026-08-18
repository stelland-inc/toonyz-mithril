import type { TranslationKey } from "@/lib/i18n";

export interface Card {
  id: string;
  filmTitle: string;
  /** translations.csv key for the localized display title (falls back to filmTitle) */
  titleKey: TranslationKey;
  aspect: string;
  palette: string[];
  lightingBias: string;
  lensBias: string;
  signatureMotifs: string[];
}

export const ITMFL_CARD: Card = {
  id: "itmfl",
  filmTitle: "캐릭터 매력 강조",
  titleKey: "directing_style_title_itmfl",
  aspect: "1.66:1",
  palette: ["amber", "deep crimson", "forest emerald", "burnished gold", "shadow umber"],
  lightingBias: "single tungsten practical, warm amber spill, deep shadow pools",
  lensBias: "85mm f/1.4 shallow depth, occasional 50mm",
  signatureMotifs: [
    "slow-motion staircase descent",
    "cheongsam textile patterns in frame",
    "narrow corridor claustrophobia",
    "reflective wet surfaces",
    "clock face or time motif",
  ],
};

export const CHUNGKING_CARD: Card = {
  id: "chungking",
  filmTitle: "과정 묘사",
  titleKey: "directing_style_title_chungking",
  aspect: "1.85:1",
  palette: ["neon pink", "acid yellow", "electric blue", "washed-out white", "deep cyan shadow"],
  lightingBias: "neon sign chaos, multiple competing colour casts, harsh overhead fluorescent",
  lensBias: "28mm ultra-wide, step-printing at 12fps for crowd sequences",
  signatureMotifs: [
    "step-printed crowds in motion blur",
    "cramped urban food stall",
    "handheld chase through Chungking Mansions",
    "can of pineapple or expiry date",
    "overlapping reflections in wet pavement",
  ],
};

// ---------------------------------------------------------------------------
// Piccoma webtoon-origin AI animation PV — per-title palette cards.
// Colours are the representative hex values extracted in the source analysis,
// rendered here as descriptive names. `lensBias` is illustration-native (the
// PICCOMA_PV_PRESET assemblyOrder has no "lens" slot, so it is unused).
// ---------------------------------------------------------------------------

export const KOUSHAKU_CARD: Card = {
  id: "koushaku",
  filmTitle: "특정 상황 강조",
  titleKey: "directing_style_title_koushaku",
  aspect: "16:9",
  palette: ["midnight navy", "slate indigo", "lavender grey", "dusty purple", "rose mauve", "silver lilac"],
  lightingBias:
    "dark navy-to-violet base with gold magic emission as the only high-saturation accent; glowing FX substitutes for the light source",
  lensBias: "illustration-native framing, no optical lens",
  signatureMotifs: [
    "low-angle hero shot looking up at the protagonist",
    "radial speed-lines + particle burst on spell activation",
    "gold magic-circle emission",
  ],
};

export const AKUYAKU_CARD: Card = {
  id: "akuyaku",
  filmTitle: "디테일 묘사",
  titleKey: "directing_style_title_akuyaku",
  aspect: "16:9",
  palette: ["dark brown", "warm grey", "taupe", "sand beige", "dusty rose", "blush"],
  lightingBias:
    "soft diffusion, near-shadowless catalogue / beauty-ad even illumination — lowest shadow contrast of the set",
  lensBias: "illustration-native framing, no optical lens",
  signatureMotifs: [
    "macro-detail insert of dress embroidery and jewels",
    "expression-acting close-ups (surprise / smile / smirk)",
    "high-key warm product-shot framing",
  ],
};

export const RYOKUIN_CARD: Card = {
  id: "ryokuin",
  filmTitle: "공간감 형성",
  titleKey: "directing_style_title_ryokuin",
  aspect: "16:9",
  palette: ["forest black", "moss grey", "olive shadow", "dark sage"],
  lightingBias:
    "lowest saturation and narrowest tonal contrast of the set — consistent low-sat green-grey shade palette throughout",
  lensBias: "illustration-native framing, no optical lens",
  signatureMotifs: [
    "strong foreground parallax of leaves / branches streaming past",
    "serif gold-foil title typography",
    "canopy shade depth",
  ],
};

export const DAREDARE_CARD: Card = {
  id: "daredare",
  filmTitle: "효과 강조",
  titleKey: "directing_style_title_daredare",
  aspect: "16:9",
  palette: ["deep navy", "midnight blue", "cobalt", "steel blue", "dusty sky", "pale blue"],
  lightingBias:
    "coldest monochromatic-blue tone of the set, expressing the unease and estrangement of possession",
  lensBias: "illustration-native framing, no optical lens",
  signatureMotifs: [
    "symmetric two-shot mirroring the possessor and the original self",
    "fog / light-particle layers overlapping in front of and behind the figure",
    "blurred-boundary reflections",
  ],
};

// NOTE: jamamono is an actual EPISODE 1, not a PV. Its grammar diverges from the
// PV preset (partner-gaze not camera-gaze, per-scene fluid palette, longer cuts).
// Registered under PICCOMA_PV_PRESET for now; a dedicated episode preset is TODO.
export const JAMAMONO_CARD: Card = {
  id: "jamamono",
  filmTitle: "속도감 연출",
  titleKey: "directing_style_title_jamamono",
  aspect: "16:9",
  palette: ["wood brown", "amber wood", "slate blue", "pale cobalt", "light grey", "off-white"],
  lightingBias:
    "per-scene fluid colour script (interior warm / exterior cool) rather than a single mood-board — episode grammar, not PV",
  lensBias: "illustration-native framing, no optical lens",
  signatureMotifs: [
    "shot / reverse-shot dialogue with gaze toward the partner, not camera",
    "wide establishing shots + prop / document inserts",
    "longer 3-6s narration-rhythm cuts",
  ],
};

export const OSUSUME_CARD: Card = {
  id: "osusume",
  filmTitle: "다양한 크기 샷 연결",
  titleKey: "directing_style_title_osusume",
  aspect: "16:9",
  palette: ["dark slate", "warm grey", "taupe", "olive gold", "sand", "off-white"],
  lightingBias:
    "each title keeps its own palette; ultra-fast omnibus mastered at 1080p",
  lensBias: "illustration-native framing, no optical lens",
  signatureMotifs: [
    "1-2 signature cuts per title (power reveal / close-up / logo)",
    "logo / title card between titles",
    "fastest cut rhythm of the set (~1-2s)",
  ],
};

export const ALL_CARDS: Card[] = [
  ITMFL_CARD,
  CHUNGKING_CARD,
  KOUSHAKU_CARD,
  AKUYAKU_CARD,
  RYOKUIN_CARD,
  DAREDARE_CARD,
  JAMAMONO_CARD,
  OSUSUME_CARD,
];
