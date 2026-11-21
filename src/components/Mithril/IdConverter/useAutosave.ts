import { useCallback, useEffect, useRef, useState } from "react";

export type AutosaveState = "idle" | "saving" | "saved" | "error";

/**
 * Saves `value` a moment after it stops changing, and reports what happened.
 *
 * - The first value seen while `enabled` is the baseline: loading saved settings never writes them back.
 * - A change resets the timer; only the latest value is written (`delay` ms after the last change).
 * - A failed save keeps the value pending and reports `error`; `retry()` tries again. Nothing typed is dropped.
 * - `flush()` writes a pending value now. Unmounting flushes too, so leaving the stage mid-debounce
 *   never loses an edit. Audit N5: it resolves `true` when the latest value is saved (or nothing was
 *   pending) and `false` when that save failed; it never throws.
 * - A save that finishes after a newer one started is ignored (no stale "saved" over newer edits).
 * - Audit F8: `onError` (optional) hears about the latest failed save with the value that failed, and
 *   `clearError()` puts the status back to idle. Without them it behaves as above.
 */
export function useAutosave<T>(
  value: T,
  save: (value: T) => Promise<void>,
  {
    enabled,
    delay = 700,
    onError,
  }: { enabled: boolean; delay?: number; onError?: (failedValue: T) => void },
): {
  state: AutosaveState;
  flush: () => Promise<boolean>;
  retry: () => Promise<boolean>;
  pending: boolean;
  clearError: () => void;
} {
  const [state, setState] = useState<AutosaveState>("idle");
  const [pending, setPending] = useState(false);
  const serialized = JSON.stringify(value);

  const baselineRef = useRef<string | null>(null);
  const savedRef = useRef<string | null>(null);
  const latestRef = useRef<{ serialized: string; value: T }>({ serialized, value });
  const saveRef = useRef(save);
  const onErrorRef = useRef(onError);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const sequenceRef = useRef(0);
  const mountedRef = useRef(true);

  latestRef.current = { serialized, value };
  saveRef.current = save;
  onErrorRef.current = onError;

  const run = useCallback(async (): Promise<boolean> => {
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    const { serialized: current, value: currentValue } = latestRef.current;
    if (current === savedRef.current) {
      if (mountedRef.current) setPending(false);
      return true;
    }
    const sequence = ++sequenceRef.current;
    if (mountedRef.current) setState("saving");
    try {
      await saveRef.current(currentValue);
      savedRef.current = current;
      if (mountedRef.current && sequence === sequenceRef.current) {
        setState("saved");
        setPending(latestRef.current.serialized !== current);
      }
      return true;
    } catch (error) {
      console.error("[autosave] save failed:", error);
      if (mountedRef.current && sequence === sequenceRef.current) {
        setState("error");
        setPending(true);
        onErrorRef.current?.(currentValue);
      }
      return false;
    }
  }, []);

  useEffect(() => {
    if (!enabled) return;
    if (baselineRef.current === null) {
      baselineRef.current = serialized;
      savedRef.current = serialized;
      return;
    }
    if (serialized === savedRef.current) {
      setPending(false);
      return;
    }
    setPending(true);
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => {
      void run();
    }, delay);
  }, [serialized, enabled, delay, run]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      // Leaving mid-debounce: write now instead of dropping the edit.
      if (timerRef.current) void run();
    };
  }, [run]);

  const clearError = useCallback(() => {
    setState((current) => (current === "error" ? "idle" : current));
  }, []);

  return { state, flush: run, retry: run, pending, clearError };
}
