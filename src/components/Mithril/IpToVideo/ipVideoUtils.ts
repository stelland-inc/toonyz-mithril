import type { PropDocument } from "../services/firestore/types";
import type { IpVideoClipDocument } from "../services/firestore/ipVideoClips";

/** Matches the provider id union the submit route accepts. */
export type IpProviderId = "sora" | "veo3" | "seedance" | "grok_i2v" | "grok_imagine_i2v" | "wan_i2v" | "wan22_i2v";

/** Providers that accept several reference images in one request. */
export const MULTI_REFERENCE_PROVIDERS: readonly string[] = ["seedance"];
/** Seedance's limit for reference images per request (character sheets + uploads together). */
export const MAX_REFERENCE_IMAGES = 9;

export function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

// `\b` is defined in terms of `\w`, which Hangul isn't part of, so a pure-Korean name never gets a
// boundary; "not followed by another name-ish character" works for ASCII and CJK alike.
// eslint-disable-next-line mithril/no-raw-hangul -- Hangul syllable/jamo range in a regex character class, not user-facing text.
export const MENTION_STOP_LOOKAHEAD = "(?![\\wㄱ-힣])";

export function characterImage(c: PropDocument): string | undefined {
  return c.designSheetImageRef || c.referenceImageRef || c.referenceImageRefs?.[0] || undefined;
}

/** Characters whose `@Name` appears in the text. */
export function mentionedCharacters(text: string, characters: PropDocument[]): PropDocument[] {
  return characters.filter(
    (c) => c.name && new RegExp(`@${escapeRegExp(c.name)}${MENTION_STOP_LOOKAHEAD}`, "i").test(text)
  );
}

/** "@이미지2" / "@image2": names the 2nd reference image of a clip so the prompt can talk about it. */
// eslint-disable-next-line mithril/no-raw-hangul -- the Korean spelling of the tag, matched as well as the English one.
export const IMAGE_TAG_PREFIX = "@(?:\\uC774\\uBBF8\\uC9C0|image)\\s?";
/** Same tag without a capture group, for splitting text around it. */
export const IMAGE_TAG_SOURCE = `${IMAGE_TAG_PREFIX}\\d+`;

export function referenceImageTag(position: number, label: string): string {
  return `@${label}${position}`;
}

export interface ClipSubmission {
  /** Prompt with the descriptions of image-less characters folded in. */
  prompt: string;
  /** First reference image: the start image for providers that take only one. */
  imageUrl?: string;
  /** Every reference image (characters first, then uploads), without duplicates, capped. */
  referenceImageUrls: string[];
  /** Characters actually used (picked + @mentioned). */
  characters: PropDocument[];
}

/**
 * What to send for a card: the picked characters plus the `@`-mentioned ones, their sheet images,
 * and the uploaded reference images. Characters without a sheet image still shape the result: their
 * text description is appended to the prompt.
 */
export function buildClipSubmission(clip: IpVideoClipDocument, characters: PropDocument[]): ClipSubmission {
  const picked = clip.characterIds
    .map((id) => characters.find((c) => c.id === id))
    .filter((c): c is PropDocument => !!c);
  const mentioned = mentionedCharacters(clip.prompt, characters);
  const used = [...picked, ...mentioned.filter((m) => !picked.some((p) => p.id === m.id))];

  const urls: string[] = [];
  const push = (u?: string) => {
    if (u && !urls.includes(u)) urls.push(u);
  };
  used.forEach((c) => push(characterImage(c)));
  clip.referenceImageUrls.forEach(push);
  const referenceImageUrls = urls.slice(0, MAX_REFERENCE_IMAGES);

  const textOnly = used.filter((c) => !characterImage(c) && c.description);
  // "@이미지2" means the 2nd uploaded image; the model sees the whole list (sheets first), so name that slot.
  const text = clip.prompt.trim().replace(new RegExp(`${IMAGE_TAG_PREFIX}(\\d+)`, "gi"), (whole, n: string) => {
    const url = clip.referenceImageUrls[Number(n) - 1];
    const slot = url ? referenceImageUrls.indexOf(url) : -1;
    return slot >= 0 ? `[Image ${slot + 1}]` : whole;
  });
  const prompt = textOnly.length ? `${text} (${textOnly.map((c) => `${c.name}: ${c.description}`).join(". ")})` : text;

  return { prompt, imageUrl: referenceImageUrls[0], referenceImageUrls, characters: used };
}

/** The history entry the player shows: the chosen one, else the latest. */
export function visibleEntry(clip: IpVideoClipDocument) {
  if (clip.history.length === 0) return null;
  return clip.history.find((h) => h.jobId === clip.selectedJobId) ?? clip.history[clip.history.length - 1];
}
