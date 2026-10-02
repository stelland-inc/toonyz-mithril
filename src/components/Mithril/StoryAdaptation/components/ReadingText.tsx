"use client";

import { createContext, useContext } from "react";
import type { PromptReadingTranslation } from "../../hooks/usePromptReadingTranslation";

// The adaptation is stored in the source's language (often English). On a Korean UI the
// story-adaptation screens show a Korean reading of the text; the stored text is never
// rewritten by the translation, and editing switches back to the stored original.
export const ReadingContext = createContext<PromptReadingTranslation | null>(null);

export function ReadingText({ text, className }: { text: string; className?: string }) {
  const reading = useContext(ReadingContext);
  const display = reading?.active && text.trim() ? reading.getDisplay(text, undefined) : null;
  return (
    <span ref={(el) => { if (reading?.active) reading.registerNode(el, text, "video"); }} className={className}>
      {display?.isTranslated ? display.text : text}
    </span>
  );
}
