import { StylePreset, WKW_PRESET, PICCOMA_PV_PRESET } from "./preset";
import {
  Card,
  ITMFL_CARD,
  CHUNGKING_CARD,
  KOUSHAKU_CARD,
  AKUYAKU_CARD,
  RYOKUIN_CARD,
  DAREDARE_CARD,
  JAMAMONO_CARD,
  OSUSUME_CARD,
} from "./cards";

export interface StyleEntry {
  preset: StylePreset;
  card: Card;
}

const REGISTRY: Record<string, StyleEntry> = {
  "wkw-itmfl": { preset: WKW_PRESET, card: ITMFL_CARD },
  "wkw-chungking": { preset: WKW_PRESET, card: CHUNGKING_CARD },
  "piccoma-koushaku": { preset: PICCOMA_PV_PRESET, card: KOUSHAKU_CARD },
  "piccoma-akuyaku": { preset: PICCOMA_PV_PRESET, card: AKUYAKU_CARD },
  "piccoma-ryokuin": { preset: PICCOMA_PV_PRESET, card: RYOKUIN_CARD },
  "piccoma-daredare": { preset: PICCOMA_PV_PRESET, card: DAREDARE_CARD },
  "piccoma-jamamono": { preset: PICCOMA_PV_PRESET, card: JAMAMONO_CARD },
  "piccoma-osusume": { preset: PICCOMA_PV_PRESET, card: OSUSUME_CARD },
};

export function getStyleEntry(styleId: string): StyleEntry | undefined {
  return REGISTRY[styleId];
}

export const ALL_STYLE_IDS = Object.keys(REGISTRY);
