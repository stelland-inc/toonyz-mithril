"use client";

import React, { useMemo } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { Character, Mode } from "./types";
import { shortDisplayName } from "../shared/displayName";
import { SheetGrid, type SheetGridItem } from "../shared/SheetViews";

const asImageSrc = (url?: string, base64?: string): string | null => {
  if (url) return url;
  if (!base64) return null;
  return base64.startsWith("data:") ? base64 : `data:image/png;base64,${base64}`;
};

function characterItem(character: Character, labels: { role: string; age: string; gender: string; appearance: string }): SheetGridItem {
  const details: Array<[string, string]> = [];
  if (character.role?.trim() && character.role !== "unknown") details.push([labels.role, character.role]);
  if (character.age?.trim()) details.push([labels.age, character.age]);
  if (character.gender?.trim()) details.push([labels.gender, character.gender]);
  if (character.appearance?.trim()) details.push([labels.appearance, character.appearance]);
  return {
    key: character.id,
    name: shortDisplayName(character.name),
    imageSrc: asImageSrc(character.masterSheetImageUrl || character.imageUrl, character.masterSheetImageBase64 || character.imageBase64),
    prompt: character.masterSheetPrompt || character.imagePrompt || "",
    details,
  };
}

function modeItem(character: Character, mode: Mode): SheetGridItem {
  return {
    key: `${character.id}:${mode.id}`,
    name: `${shortDisplayName(character.name)} · ${mode.name}`,
    imageSrc: asImageSrc(mode.imageUrl, mode.imageBase64),
    prompt: mode.prompt || "",
    details: mode.description?.trim() ? [["", mode.description]] : [],
  };
}

/** The character sheets as a grid: protagonist first, each character followed by its modes. */
export function CharacterGridView({ characters, onSelect }: { characters: Character[]; onSelect?: (key: string) => void }) {
  const { t } = useLanguage();
  const items = useMemo<SheetGridItem[]>(() => {
    const labels = {
      role: t("charsheet_grid_role"),
      age: t("charsheet_grid_age"),
      gender: t("charsheet_grid_gender"),
      appearance: t("charsheet_grid_appearance"),
    };
    const ordered = [...characters].sort((a, b) => Number(b.isProtagonist) - Number(a.isProtagonist));
    return ordered.flatMap((character) => [characterItem(character, labels), ...character.modes.map((mode) => modeItem(character, mode))]);
  }, [characters, t]);
  return <SheetGrid items={items} onSelect={onSelect} />;
}
