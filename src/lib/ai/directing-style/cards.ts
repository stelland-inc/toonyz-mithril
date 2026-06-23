export interface Card {
  id: string;
  filmTitle: string;
  aspect: string;
  palette: string[];
  lightingBias: string;
  lensBias: string;
  signatureMotifs: string[];
}

export const ITMFL_CARD: Card = {
  id: "itmfl",
  filmTitle: "In the Mood for Love",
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
  filmTitle: "Chungking Express",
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

export const ALL_CARDS: Card[] = [ITMFL_CARD, CHUNGKING_CARD];
