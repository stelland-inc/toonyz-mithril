"use client";

import React, { useCallback, useEffect, useState } from "react";
import { ImageOff, LayoutGrid, List as ListIcon, User as UserIcon } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/shadcnUI/Dialog";

export type SheetView = "list" | "grid";

const STORAGE_KEY = "mithril.sheetView";
const FOCUS_CARD_EVENT = "mithril-focus-card";

/** List / grid choice shared by the character, item and background pages; remembered per browser. */
export function useSheetView(cardIdPrefix?: string): [SheetView, (next: SheetView) => void] {
  const [view, setView] = useState<SheetView>("list");
  // A card asked for from elsewhere (the sidebar) only exists in the list view: switch this page to it first.
  useEffect(() => {
    if (!cardIdPrefix) return;
    const onFocusCard = (event: Event) => {
      const id = (event as CustomEvent<{ id?: string }>).detail?.id;
      if (id && id.startsWith(cardIdPrefix)) setView("list");
    };
    window.addEventListener(FOCUS_CARD_EVENT, onFocusCard);
    return () => window.removeEventListener(FOCUS_CARD_EVENT, onFocusCard);
  }, [cardIdPrefix]);
  useEffect(() => {
    try {
      if (window.localStorage.getItem(STORAGE_KEY) === "grid") setView("grid");
    } catch {
      // storage can be blocked; the list view is the default
    }
  }, []);
  const change = useCallback((next: SheetView) => {
    setView(next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // not worth surfacing
    }
  }, []);
  return [view, change];
}

export function SheetViewToggle({ view, onChange }: { view: SheetView; onChange: (next: SheetView) => void }) {
  const { t } = useLanguage();
  const options = [
    { id: "list", label: t("charsheet_view_list"), Icon: ListIcon },
    { id: "grid", label: t("charsheet_view_grid"), Icon: LayoutGrid },
  ] as const;
  return (
    <div role="group" className="flex items-center rounded-lg border border-gray-600/60 p-0.5">
      {options.map(({ id, label, Icon }) => (
        <button
          key={id}
          type="button"
          aria-pressed={view === id}
          onClick={() => onChange(id)}
          className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 text-sm font-medium transition-colors ${
            view === id ? "bg-[#619CD1] text-white" : "text-gray-400 hover:text-white"
          }`}
        >
          <Icon className="h-4 w-4" />
          {label}
        </button>
      ))}
    </div>
  );
}

/** "아이템 (3)" with the blue bar the character page uses, and room on the right for the view toggle. */
export function SheetSectionHeader({ title, count, children, id }: { title: string; count: number; children?: React.ReactNode; id?: string }) {
  return (
    <div id={id} className="flex scroll-mt-2 flex-col items-start justify-between gap-2 sm:flex-row sm:items-center">
      <h3 className="flex items-center gap-2 text-lg font-semibold text-gray-800 dark:text-gray-100">
        <span className="h-5 w-1 rounded-full bg-[#619CD1]" />
        {title} ({count})
      </h3>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </div>
  );
}

export interface SheetGridItem {
  key: string;
  name: string;
  imageSrc: string | null;
  prompt: string;
  /** Label / value pairs shown above the prompt in the detail window. An empty label spans the row. */
  details?: Array<[string, string]>;
}

/**
 * Image and name per card, no prompt. Clicking a card opens the image large with its prompt.
 * Editing and generating stay in the list view. With `onSelect` a click hands the card to the page instead
 * (the background page opens its own full card rather than a popup).
 */
export function SheetGrid({ items, onSelect }: { items: SheetGridItem[]; onSelect?: (key: string) => void }) {
  const { t } = useLanguage();
  const [openKey, setOpenKey] = useState<string | null>(null);
  const open = items.find((item) => item.key === openKey) ?? null;

  if (items.length === 0) {
    return <p className="rounded-lg border border-dashed border-gray-700 py-8 text-center text-sm text-gray-500">{t("sheetgrid_empty")}</p>;
  }

  return (
    <>
      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-4">
        {items.map((item) => (
          <button
            key={item.key}
            type="button"
            onClick={() => (onSelect ? onSelect(item.key) : setOpenKey(item.key))}
            className="group flex flex-col overflow-hidden rounded-xl border border-gray-800 bg-gray-950/60 text-left transition-colors hover:border-[#619CD1]/60"
          >
            <div className="relative aspect-video w-full bg-gray-900">
              {item.imageSrc ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={item.imageSrc} alt={item.name} className="h-full w-full object-contain" />
              ) : (
                <div className="flex h-full w-full flex-col items-center justify-center gap-1 text-gray-600">
                  <ImageOff className="h-6 w-6" />
                  <span className="text-[11px]">{t("charsheet_grid_no_image")}</span>
                </div>
              )}
            </div>
            <div className="flex items-center gap-1.5 px-3 py-2.5">
              <UserIcon className="h-3.5 w-3.5 shrink-0 text-[#8DB9E3]" />
              <span className="truncate text-sm font-medium text-gray-100">{item.name}</span>
            </div>
          </button>
        ))}
      </div>

      <Dialog open={open !== null} onOpenChange={(next) => !next && setOpenKey(null)}>
        <DialogContent
          showCloseButton
          closeOnOutsideClick
          overlayClassName="!bg-black/90 !bg-none !backdrop-blur-none"
          className="max-h-[90vh] max-w-3xl overflow-y-auto border-white/10 bg-black text-white"
        >
          {open && (
            <>
              <DialogHeader>
                <DialogTitle>{open.name}</DialogTitle>
              </DialogHeader>
              <div className="space-y-4">
                <div className="flex w-full items-center justify-center overflow-hidden rounded-lg bg-gray-900">
                  {open.imageSrc ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={open.imageSrc} alt={open.name} className="max-h-[55vh] w-full object-contain" />
                  ) : (
                    <div className="flex h-48 w-full flex-col items-center justify-center gap-1 text-gray-600">
                      <ImageOff className="h-8 w-8" />
                      <span className="text-xs">{t("charsheet_grid_no_image")}</span>
                    </div>
                  )}
                </div>

                {open.details && open.details.length > 0 && (
                  <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
                    {open.details.map(([label, value]) => (
                      <React.Fragment key={`${label}:${value}`}>
                        {label && <dt className="text-gray-500">{label}</dt>}
                        <dd className={`text-gray-200 ${label ? "" : "sm:col-span-2"}`}>{value}</dd>
                      </React.Fragment>
                    ))}
                  </dl>
                )}

                <div>
                  <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-gray-500">{t("sheetgrid_prompt")}</p>
                  <pre className="max-h-60 overflow-y-auto whitespace-pre-wrap break-words rounded-lg border border-gray-800 bg-gray-900/70 p-3 text-xs leading-relaxed text-gray-300">
                    {open.prompt.trim() || t("charsheet_grid_no_prompt")}
                  </pre>
                </div>
              </div>
            </>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}

/**
 * The page renders a desktop and a mobile layout side by side (one is hidden), so an id can exist twice:
 * the one that is actually on screen is the one to scroll to.
 */
function visibleById(id: string): HTMLElement | null {
  const matches = Array.from(document.querySelectorAll<HTMLElement>(`[id="${id}"]`));
  return matches.find((el) => el.getBoundingClientRect().height > 0) ?? matches[0] ?? null;
}

/**
 * A grid card on the page's own set opens that set's real card in the list view, not a popup: switch to the
 * list, wait a frame for it to render, scroll the card into view and flash its border so it is easy to find.
 */
export function focusOwnCard(elementId: string) {
  window.setTimeout(() => {
    const el = visibleById(elementId);
    if (!el) return;
    el.scrollIntoView({ block: "center" });
    el.classList.add("ring-2", "ring-[#619CD1]");
    window.setTimeout(() => el.classList.remove("ring-2", "ring-[#619CD1]"), 1800);
  }, 150);
}

/** Bring a sheet card into view from anywhere: its page switches to the list view, then the card is scrolled to. */
export function focusCard(elementId: string) {
  window.dispatchEvent(new CustomEvent(FOCUS_CARD_EVENT, { detail: { id: elementId } }));
  focusOwnCard(elementId);
}
