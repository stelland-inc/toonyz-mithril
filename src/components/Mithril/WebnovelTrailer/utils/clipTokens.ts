/**
 * Every place a clip names its characters and items.
 *
 * A clip's characters are not always in the prompt of the variant on screen: in real storyboards the A image
 * prompt often has none ("Extreme close-up of a broken spearhead...") while B, C and D name the character, and the
 * dialogue speaker carries a token too. Reading only one prompt made character tags empty and sent no character
 * sheet to the video model for those clips.
 */
export interface ClipTokenSource {
  imagePromptA?: string | null;
  imagePromptB?: string | null;
  imagePromptC?: string | null;
  imagePromptD?: string | null;
  dialogue?: string | null;
  story?: string | null;
}

/** All prompt-ish text of a clip, plus the video prompt being edited or sent, joined for token matching. */
export function clipTokenText(frame: ClipTokenSource, videoPrompt?: string | null): string {
  return [frame.imagePromptA, frame.imagePromptB, frame.imagePromptC, frame.imagePromptD, frame.dialogue, frame.story, videoPrompt]
    .filter((part): part is string => !!part && part.trim().length > 0)
    .join(" ");
}

const TOKEN_CHARS = "A-Za-z0-9\\uAC00-\\uD7A3_";

/** Distinct `C_...` / `I_...` tokens in the text, in order of first appearance. */
export function clipTokens(text: string, kind: "C" | "I"): string[] {
  const found = text.match(new RegExp(`(?<![${TOKEN_CHARS}])${kind}_[${TOKEN_CHARS}]+`, "g")) ?? [];
  return Array.from(new Set(found));
}
