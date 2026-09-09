"use client";

interface LlmProvenanceBadgeProps {
  llmProvider?: 'gemini' | 'openai' | 'anthropic';
  llmModel?: string;
}

/** #865: which LLM produced this adaptation. Provider + model, not provider alone — the
 *  model is what actually changed. Renders nothing when the document predates this field
 *  or came from a JSON import (both leave `llmProvider`/`llmModel` absent). */
export function LlmProvenanceBadge({ llmProvider, llmModel }: LlmProvenanceBadgeProps) {
  if (!llmProvider && !llmModel) return null;

  return (
    <span className="inline-flex items-center rounded-full bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-800 dark:bg-blue-900/40 dark:text-blue-300">
      {llmProvider}
      {llmProvider && llmModel ? ": " : ""}
      {llmModel}
    </span>
  );
}
