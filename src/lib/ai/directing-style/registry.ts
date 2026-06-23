import { StylePreset, WKW_PRESET } from "./preset";
import { Card, ITMFL_CARD, CHUNGKING_CARD } from "./cards";

export interface StyleEntry {
  preset: StylePreset;
  card: Card;
}

const REGISTRY: Record<string, StyleEntry> = {
  "wkw-itmfl": { preset: WKW_PRESET, card: ITMFL_CARD },
  "wkw-chungking": { preset: WKW_PRESET, card: CHUNGKING_CARD },
};

export function getStyleEntry(styleId: string): StyleEntry | undefined {
  return REGISTRY[styleId];
}

export const ALL_STYLE_IDS = Object.keys(REGISTRY);
