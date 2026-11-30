import { useEffect, useState } from 'react';

/** What the backend says a script job runs on: the deploy default and each selectable provider's model. */
export interface Rc3ScriptModels {
  default: { provider: string; model: string } | null;
  choices: Record<string, string>;
}

/**
 * Stage 40's AI model picker: the model names to show. Null until loaded, and stays null when the request fails (the
 * picker then shows its labels without model names).
 */
export function useRc3ScriptModels(enabled: boolean): Rc3ScriptModels | null {
  const [models, setModels] = useState<Rc3ScriptModels | null>(null);
  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    fetch('/api/rc3-script/orchestrator/models')
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        if (cancelled || !data) return;
        const fallback = data.default;
        setModels({
          default:
            fallback && typeof fallback.provider === 'string' && typeof fallback.model === 'string'
              ? { provider: fallback.provider, model: fallback.model }
              : null,
          choices: data.choices && typeof data.choices === 'object' ? data.choices : {},
        });
      })
      .catch((err) => console.error('Failed to read the RC3 script models:', err));
    return () => {
      cancelled = true;
    };
  }, [enabled]);
  return models;
}
