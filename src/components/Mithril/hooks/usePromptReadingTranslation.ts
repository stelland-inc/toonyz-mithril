"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";

export interface PromptDisplayResult {
  text: string;
  isTranslated: boolean;
  isLoading: boolean;
}

interface ElementMeta {
  text: string;
  kind: "image" | "video";
}

interface EnKoBatchResultItem {
  text: string;
  cached: boolean;
  translated: boolean;
  reason?: string;
}

const BATCH_DEBOUNCE_MS = 200;
const OBSERVER_ROOT_MARGIN = "200px";

/**
 * Read-side EN->KO reading layer for machine-generated prompts (#804).
 * Instantiate once per table/panel — not once per cell — so the
 * IntersectionObserver and request batching are shared.
 *
 * Never mutates canonical prompt text. `getDisplay` returns the Korean
 * rendering for display only; the caller must keep persisting/submitting the
 * original English value it was given.
 */
export function usePromptReadingTranslation(projectId: string | null) {
  const { language, isLanguageResolved } = useLanguage();
  const active = isLanguageResolved && language === "ko" && !!projectId;

  const [, bump] = useState(0);
  const rerender = useCallback(() => bump((v) => v + 1), []);

  const resolvedRef = useRef<Map<string, string>>(new Map());
  const pendingRef = useRef<Set<string>>(new Set());
  const queueRef = useRef<Map<string, "image" | "video">>(new Map());
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const elementMetaRef = useRef<WeakMap<Element, ElementMeta>>(new WeakMap());
  const observerRef = useRef<IntersectionObserver | null>(null);

  // Read inside the observer callback and `enqueue` so neither has to change
  // identity when the language resolves or the user switches away from Korean
  // — the observer is created once and would otherwise close over a stale
  // `active`, and keep issuing requests after a switch to English.
  const activeRef = useRef(false);
  activeRef.current = active;

  // Reset during render, not in an effect. A child's ref callback runs before
  // the parent's effects in the same commit, so an effect-based reset on a
  // project switch wipes the registrations the rows just made and leaves
  // nothing observed. Comparing here happens before children render.
  const projectIdRef = useRef(projectId);
  if (projectIdRef.current !== projectId) {
    projectIdRef.current = projectId;
    resolvedRef.current = new Map();
    pendingRef.current = new Set();
    queueRef.current = new Map();
    elementMetaRef.current = new WeakMap();
    observerRef.current?.disconnect();
    observerRef.current = null;
  }

  const flush = useCallback(() => {
    if (!projectId || queueRef.current.size === 0) return;
    const entries = Array.from(queueRef.current.entries());
    queueRef.current.clear();

    // A batch of currently-visible cells is rarely mixed, but split by kind
    // defensively since the route takes one `kind` per request.
    const byKind = new Map<"image" | "video", string[]>();
    for (const [text, kind] of entries) {
      const list = byKind.get(kind) ?? [];
      list.push(text);
      byKind.set(kind, list);
    }

    for (const [kind, texts] of byKind) {
      fetch("/api/prompt-translate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ projectId, direction: "en-ko", texts, kind }),
      })
        .then((res) => (res.ok ? res.json() : null))
        .then((data: { results: EnKoBatchResultItem[] } | null) => {
          // A reply that lands after a project switch belongs to the old
          // project's caches, which have already been thrown away.
          if (projectIdRef.current !== projectId) return;
          if (!data) {
            for (const text of texts) pendingRef.current.delete(text);
            rerender();
            return;
          }
          data.results.forEach((result, i) => {
            const original = texts[i];
            pendingRef.current.delete(original);
            if (result.translated) {
              resolvedRef.current.set(original, result.text);
            }
            // Untranslated: leave unresolved — getDisplay falls back to English.
          });
          rerender();
        })
        .catch(() => {
          // Silent failure per #804 AC — cell stays English, no toast.
          if (projectIdRef.current !== projectId) return;
          for (const text of texts) pendingRef.current.delete(text);
          rerender();
        });
    }
  }, [projectId, rerender]);

  const scheduleFlush = useCallback(() => {
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(flush, BATCH_DEBOUNCE_MS);
  }, [flush]);

  const enqueue = useCallback(
    (text: string, kind: "image" | "video") => {
      if (!activeRef.current) return;
      if (!text.trim()) return;
      if (resolvedRef.current.has(text)) return;
      if (pendingRef.current.has(text)) return;
      pendingRef.current.add(text);
      queueRef.current.set(text, kind);
      scheduleFlush();
    },
    [scheduleFlush]
  );

  const getObserver = useCallback(() => {
    if (!observerRef.current) {
      observerRef.current = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            if (!entry.isIntersecting) continue;
            const meta = elementMetaRef.current.get(entry.target);
            if (!meta) continue;
            enqueue(meta.text, meta.kind);
          }
        },
        { rootMargin: OBSERVER_ROOT_MARGIN }
      );
    }
    return observerRef.current;
  }, [enqueue]);

  /** Register a cell's DOM node for viewport-scoped translation. Safe to call every render — idempotent for the same (el, text, kind). */
  const registerNode = useCallback(
    (el: Element | null, text: string, kind: "image" | "video") => {
      if (!active || !el || !text.trim()) return;
      const existing = elementMetaRef.current.get(el);
      if (existing && existing.text === text && existing.kind === kind) return;
      // `observe()` on an already-observed target is a spec no-op and fires no
      // fresh callback, so a cell whose text changed in place (an edit, a
      // reset, an upstream regeneration) would never be re-enqueued. Drop the
      // old registration first to force the callback to run again.
      if (existing) getObserver().unobserve(el);
      elementMetaRef.current.set(el, { text, kind });
      getObserver().observe(el);
    },
    [active, getObserver]
  );

  useEffect(() => {
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
      observerRef.current?.disconnect();
    };
  }, []);

  /**
   * `sourceKo` is the free hit (#803's `promptSourceKo[field]`, director-
   * authored Korean already on the row) — when present it IS the Korean
   * rendering, no model call needed. Otherwise falls back to the batched
   * EN->KO reading translation, or the raw English if not yet resolved.
   */
  const getDisplay = useCallback(
    (canonicalEnglishText: string, sourceKo: string | null | undefined): PromptDisplayResult => {
      if (sourceKo) {
        return { text: sourceKo, isTranslated: true, isLoading: false };
      }
      if (!active || !canonicalEnglishText.trim()) {
        return { text: canonicalEnglishText, isTranslated: false, isLoading: false };
      }
      const resolvedText = resolvedRef.current.get(canonicalEnglishText);
      if (resolvedText !== undefined) {
        return { text: resolvedText, isTranslated: true, isLoading: false };
      }
      if (pendingRef.current.has(canonicalEnglishText)) {
        return { text: canonicalEnglishText, isTranslated: false, isLoading: true };
      }
      return { text: canonicalEnglishText, isTranslated: false, isLoading: false };
    },
    [active]
  );

  return useMemo(
    () => ({ active, registerNode, getDisplay }),
    [active, registerNode, getDisplay]
  );
}

export type PromptReadingTranslation = ReturnType<typeof usePromptReadingTranslation>;
