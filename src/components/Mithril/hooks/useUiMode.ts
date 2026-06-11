"use client";

import { useCallback, useEffect, useState } from "react";
import type { UiMode } from "@/components/Mithril/config/projectTypes";

/**
 * Shared client-side persistence + sync for the Mithril UI mode toggle
 * ('simple' guided flow vs 'expert' pipeline stepper).
 *
 * localStorage is the authoritative client persistence. A custom window event
 * keeps all subscribers (MithrilContext, MithrilHeader, etc.) in sync when the
 * value is changed from any one of them, regardless of whether they share a
 * React provider.
 */

export const UI_MODE_STORAGE_KEY = "mithril_ui_mode";
const UI_MODE_EVENT = "mithril-ui-mode-change";
const DEFAULT_UI_MODE: UiMode = "simple";

function isUiMode(value: unknown): value is UiMode {
  return value === "simple" || value === "expert";
}

/** Read the persisted UI mode from localStorage (SSR-safe). */
export function readUiMode(): UiMode {
  if (typeof window === "undefined") return DEFAULT_UI_MODE;
  try {
    const stored = window.localStorage.getItem(UI_MODE_STORAGE_KEY);
    if (isUiMode(stored)) return stored;
  } catch {
    // ignore (privacy mode / quota)
  }
  return DEFAULT_UI_MODE;
}

/** Whether localStorage already holds a UI mode value. */
export function hasStoredUiMode(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return isUiMode(window.localStorage.getItem(UI_MODE_STORAGE_KEY));
  } catch {
    return false;
  }
}

/** Persist + broadcast a UI mode change. Best-effort; never throws. */
export function writeUiMode(mode: UiMode): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(UI_MODE_STORAGE_KEY, mode);
  } catch {
    // ignore quota / privacy errors — in-memory state still updates via the event
  }
  try {
    window.dispatchEvent(new CustomEvent<UiMode>(UI_MODE_EVENT, { detail: mode }));
  } catch {
    // ignore
  }
}

/**
 * Subscribe to UI mode and expose a setter. Stays in sync across hook instances
 * (and tabs, via the storage event) without requiring a shared React provider.
 */
export function useUiMode(): {
  uiMode: UiMode;
  setUiMode: (mode: UiMode) => void;
  /**
   * False until the stored value has been read from localStorage post-mount.
   * Consumers that route/redirect on uiMode MUST wait for this — otherwise they
   * act on the transient default during the first render and can ping-pong
   * between /mithril and /mithril/studio.
   */
  hydrated: boolean;
} {
  // Initialize to the default so server and first client render agree (avoids a
  // hydration mismatch); the effect below promotes to the stored value post-mount.
  const [uiMode, setUiModeState] = useState<UiMode>(DEFAULT_UI_MODE);
  const [hydrated, setHydrated] = useState(false);

  useEffect(() => {
    const handleCustom = (e: Event) => {
      const detail = (e as CustomEvent<UiMode>).detail;
      if (isUiMode(detail)) setUiModeState(detail);
    };
    const handleStorage = (e: StorageEvent) => {
      if (e.key === UI_MODE_STORAGE_KEY && isUiMode(e.newValue)) {
        setUiModeState(e.newValue);
      }
    };
    window.addEventListener(UI_MODE_EVENT, handleCustom);
    window.addEventListener("storage", handleStorage);
    // Re-sync in case the value changed between the lazy initializer and mount.
    setUiModeState(readUiMode());
    setHydrated(true);
    return () => {
      window.removeEventListener(UI_MODE_EVENT, handleCustom);
      window.removeEventListener("storage", handleStorage);
    };
  }, []);

  const setUiMode = useCallback((mode: UiMode) => {
    setUiModeState(mode);
    writeUiMode(mode);
  }, []);

  return { uiMode, setUiMode, hydrated };
}
