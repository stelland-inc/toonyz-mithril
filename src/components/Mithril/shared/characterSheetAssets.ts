import { characterBaseKey } from "./sheetMatching";

export interface SheetAsset {
  id: string;
  name: string;
  imageUrl: string;
}

/** The slice of a character-sheet-stage character that the image and video stages need. */
export interface SheetStageCharacter {
  id: string;
  name: string;
  masterSheetImageId?: string | null;
  imageId?: string | null;
}

const isUsableImage = (value: string | null | undefined): value is string =>
  !!value && /^(https?:|data:image\/)/i.test(value);

const keyOf = (asset: { id: string; name: string }) => characterBaseKey(asset.id) ?? characterBaseKey(asset.name);

/**
 * Character sheets made in the character sheet stage (stage 3, also the character tab of the character hub) live in
 * their own collection, apart from the prop designer's design sheets. The image and video stages used to read only
 * the prop designer's, so a character designed in the character stage reached the model as plain text and looked
 * different in every frame. Sheets from that stage are added here for every character no design sheet covers yet;
 * a prop designer sheet of the same character wins.
 */
export function withCharacterStageSheets<T extends SheetAsset>(
  base: T[],
  characters: SheetStageCharacter[] | null | undefined,
): Array<T | SheetAsset> {
  const covered = new Set(base.map(keyOf).filter((k): k is string => !!k));
  const added: SheetAsset[] = [];
  for (const char of characters ?? []) {
    const imageUrl = [char.masterSheetImageId, char.imageId].find(isUsableImage);
    if (!imageUrl) continue;
    const key = keyOf(char);
    if (key && covered.has(key)) continue;
    if (key) covered.add(key);
    added.push({ id: char.id, name: char.name, imageUrl });
  }
  return [...base, ...added];
}
