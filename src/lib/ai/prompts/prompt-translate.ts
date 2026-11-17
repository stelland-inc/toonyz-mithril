import type { PromptTemplate } from './types';

// ---------------------------------------------------------------------------
// prompt-translate (#803)
//
// Normalizes a director's Korean (or mixed Korean/English) manual prompt
// edit into English before it reaches an image/video provider. Callers must
// mask canonical glossary IDs and entity names to ⟦TOK<N>⟧ placeholders
// before rendering this template, and restore them from the output — this
// prompt only instructs the model to leave placeholders untouched, it does
// not itself guarantee verbatim survival.
// ---------------------------------------------------------------------------

export interface PromptTranslateVars {
  text: string;
  kind: 'image' | 'video';
}

export const promptTranslateV1: PromptTemplate<PromptTranslateVars> = {
  id: 'prompt-translate-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash-lite',
  render: ({ text, kind }) => `Translate the following ${kind} generation prompt into natural, fluent English suitable for direct use as an AI ${kind} generation prompt. The input may be entirely Korean, entirely English, or a mix of both.

Rules:
1. Translate all Korean text to natural English. If the text is already English, leave it as-is.
2. The text may contain placeholder tokens in the exact form ⟦TOK0⟧, ⟦TOK1⟧, ⟦TOK2⟧, etc. These are opaque identifiers — do NOT translate them, do NOT romanize them, do NOT explain them, do NOT alter their brackets or digits in any way. Copy each placeholder token into the output exactly as it appears, in the same relative position in the sentence.
3. Output ONLY the translated prompt text. No explanation, no quotes, no labels, no markdown.

Text to translate:
${text}`,
};

// ---------------------------------------------------------------------------
// prompt-translate-en-ko (#804)
//
// Reverse direction of promptTranslateV1: renders an English (or mixed)
// generation prompt into natural Korean for display to Korean directors.
// This is a read-side rendering only — callers must never write the output
// back onto a canonical (English) prompt field. Same masked-placeholder
// contract as the KO->EN template.
// ---------------------------------------------------------------------------

export const promptTranslateEnKoV1: PromptTemplate<PromptTranslateVars> = {
  id: 'prompt-translate-en-ko-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash-lite',
  render: ({ text, kind }) => `Translate the following ${kind} generation prompt into natural, fluent Korean suitable for a Korean director to read and review. The input may be entirely English, entirely Korean, or a mix of both.

Rules:
1. Translate all English text to natural Korean. If the text is already Korean, leave it as-is.
2. The text may contain placeholder tokens in the exact form ⟦TOK0⟧, ⟦TOK1⟧, ⟦TOK2⟧, etc. These are opaque identifiers — do NOT translate them, do NOT romanize them, do NOT explain them, do NOT alter their brackets or digits in any way. Copy each placeholder token into the output exactly as it appears, in the same relative position in the sentence.
3. Output ONLY the translated prompt text. No explanation, no quotes, no labels, no markdown.

Text to translate:
${text}`,
};
