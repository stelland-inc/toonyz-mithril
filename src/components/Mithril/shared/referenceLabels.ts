import { humanizeIdTokens, shortDisplayName } from "./displayName";

/** "Character: 설용호" / "Item: 진홍빛 바위 심장" for a sheet, from its id or name token. */
export function referenceLabel(id: string, name: string): string {
  const token = [id, name].find((v) => /^[CIB]_/i.test(v)) ?? name;
  const kind = /^I_/i.test(token) ? "Item" : /^B_/i.test(token) ? "Background" : "Character";
  const readable = humanizeIdTokens(shortDisplayName(name) || id) || name || id;
  return `${kind}: ${readable}`;
}

export interface ReferenceSources {
  /** Character and item sheets (url = the sheet image). */
  assets: { id: string; name: string; imageUrl?: string | null }[];
  /** Background sheets: angle images and the master image. */
  backgrounds?: { name: string; masterImageRef?: string | null; angles?: { imageRef?: string | null }[] }[];
}

/** One label per reference URL, same order. URLs that are not a known sheet are named by what they usually are. */
export function labelReferenceUrls(urls: string[], sources: ReferenceSources): string[] {
  return urls.map((url) => {
    const asset = sources.assets.find((a) => a.imageUrl === url);
    if (asset) return referenceLabel(asset.id, asset.name);
    const bg = sources.backgrounds?.find((b) => b.masterImageRef === url || b.angles?.some((angle) => angle.imageRef === url));
    if (bg) return `Background: ${bg.name}`;
    return "Previous frame or character reference of the same story";
  });
}
