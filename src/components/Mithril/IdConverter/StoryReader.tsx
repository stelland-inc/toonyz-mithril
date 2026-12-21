"use client";

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { BookOpenText, ChevronDown, Maximize2, Minus, Plus } from "lucide-react";
import { Button, Dialog, DialogContent, DialogDescription, DialogTitle, IconButton, cn } from "@/ui";
import { SegmentTabs } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { isHeadingLine, isSceneBreak, toParagraphs } from "./storyText";

/** One readable unit of the story: the whole text, or one part of the split. */
export interface ReaderPart {
  key: string;
  /** Heading shown above the text ("Part 2", "EP 3", the file name). */
  label: string;
  text: string;
  /** Optional line under the heading (e.g. the part's cliffhanger). */
  note?: string;
}

export type ReaderView = "story" | "analysis";

/** Reading sizes in px. 17 is the default: comfortable for Korean body text on a desktop. */
export const READER_SIZES = [14, 15, 16, 17, 18, 20, 22] as const;
const DEFAULT_SIZE = 17;
const SIZE_STORAGE_KEY = "mithril.storyReader.fontSize";
/** Paragraphs rendered at first; the rest come in batches so a whole novel never blocks the page. */
const PARAGRAPH_BATCH = 300;

function readStoredSize(): number {
  try {
    const stored = Number(window.localStorage.getItem(SIZE_STORAGE_KEY));
    return (READER_SIZES as readonly number[]).includes(stored) ? stored : DEFAULT_SIZE;
  } catch {
    return DEFAULT_SIZE;
  }
}

function ReadingColumn({ text, size, limit, onShowMore }: { text: string; size: number; limit: number; onShowMore: () => void }) {
  const { t } = useLanguage();
  const paragraphs = useMemo(() => toParagraphs(text), [text]);
  const shown = paragraphs.slice(0, limit);
  return (
    <article
      className="mx-auto max-w-[68ch] font-ui text-ink [overflow-wrap:anywhere]"
      style={{ fontSize: `${size}px`, lineHeight: 1.85 }}
    >
      {shown.map((paragraph, index) =>
        isSceneBreak(paragraph) ? (
          <div key={index} role="separator" aria-hidden className="my-6 flex items-center justify-center gap-2 text-ink-subtle">
            <span className="size-1 rounded-full bg-current" />
            <span className="size-1 rounded-full bg-current" />
            <span className="size-1 rounded-full bg-current" />
          </div>
        ) : isHeadingLine(paragraph) ? (
          <h5 key={index} className="mb-[0.6em] mt-[1.4em] font-semibold text-ink first:mt-0" style={{ fontSize: "1.08em" }}>
            {paragraph}
          </h5>
        ) : (
          <p key={index} className="mb-[0.85em] whitespace-pre-wrap">
            {paragraph}
          </p>
        )
      )}
      {paragraphs.length > shown.length && (
        <div className="pt-2 text-center">
          <Button variant="secondary" size="sm" onClick={onShowMore}>
            {interpolate(t("story_reader_show_more"), { count: (paragraphs.length - shown.length).toLocaleString() })}
          </Button>
        </div>
      )}
    </article>
  );
}

/**
 * The original story as a page to read: a dedicated column with a comfortable line length,
 * adjustable text size (remembered per viewer), part headings, and a full-screen view for long
 * reading. `analysis` is shown in place of the text on the Analysis tab.
 */
export function StoryReader({
  parts,
  activeKey,
  onActiveKeyChange,
  analysis,
  analysisWaits,
  meta,
  banner,
  emptyState,
  className,
}: {
  parts: ReaderPart[];
  activeKey?: string;
  onActiveKeyChange?: (key: string) => void;
  analysis: ReactNode;
  /** Nothing found yet and nothing running: the Analysis tab waits, with this reason. */
  analysisWaits?: string;
  /** Short facts under the text ("8,268 characters · 1 episode"). */
  meta?: ReactNode;
  /** A notice above the text (e.g. "you are viewing the new draft"). */
  banner?: ReactNode;
  emptyState: ReactNode;
  className?: string;
}) {
  const { t } = useLanguage();
  const [view, setView] = useState<ReaderView>("story");
  const [size, setSize] = useState(DEFAULT_SIZE);
  const [expanded, setExpanded] = useState(false);
  const [localKey, setLocalKey] = useState<string | undefined>(undefined);
  const [limit, setLimit] = useState(PARAGRAPH_BATCH);

  useEffect(() => setSize(readStoredSize()), []);
  const changeSize = (next: number) => {
    setSize(next);
    try {
      window.localStorage.setItem(SIZE_STORAGE_KEY, String(next));
    } catch {
      /* private mode: the size just isn't remembered */
    }
  };
  const sizeIndex = (READER_SIZES as readonly number[]).indexOf(size);

  const currentKey = activeKey ?? localKey ?? parts[0]?.key;
  const current = parts.find((part) => part.key === currentKey) ?? parts[0];
  const selectPart = (key: string) => {
    setLocalKey(key);
    onActiveKeyChange?.(key);
  };
  // The text starts as one screen's worth with a soft end, so the settings beside it stay in balance; "Read the whole
  // story" opens it in place. It never scrolls inside the card.
  const [whole, setWhole] = useState(false);
  const [cut, setCut] = useState(false);
  const textRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    setLimit(PARAGRAPH_BATCH);
    setWhole(false);
  }, [current?.key, current?.text]);
  useEffect(() => {
    const el = textRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const measure = () => setCut(el.scrollHeight > el.clientHeight + 4);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [current?.key, current?.text, size, whole, view]);
  const shownView = analysisWaits ? "story" : view;

  return (
    <section
      className={cn("flex min-w-0 flex-col overflow-clip rounded-3xl border border-line bg-surface-raised/40 shadow-card", className)}
      aria-label={t("story_reader_title")}
    >
      <header className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2.5 border-b border-line px-5 py-3">
        <div className="min-w-0">
          <h3 className="flex min-w-0 items-center gap-2 text-small font-semibold text-ink">
            <BookOpenText className="size-4 shrink-0 text-brand-strong" aria-hidden />
            <span className="truncate">{t("story_reader_title")}</span>
          </h3>
          {meta && <div className="mt-0.5 flex min-w-0 flex-wrap items-center gap-x-3 pl-6 text-[12px] tabular-nums text-ink-subtle">{meta}</div>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {shownView === "story" && current && (
            <div className="inline-flex items-center gap-0.5 rounded-full border border-line bg-white/[0.03] p-0.5" role="group" aria-label={t("story_reader_text_size")}>
              <IconButton
                size="icon-sm"
                label={t("story_reader_smaller")}
                onClick={() => changeSize(READER_SIZES[Math.max(0, sizeIndex - 1)])}
                disabled={sizeIndex <= 0}
                className="rounded-full"
              >
                <Minus aria-hidden />
              </IconButton>
              <span aria-hidden className="px-0.5 font-display text-[13px] text-ink-subtle">Aa</span>
              <IconButton
                size="icon-sm"
                label={t("story_reader_larger")}
                onClick={() => changeSize(READER_SIZES[Math.min(READER_SIZES.length - 1, sizeIndex + 1)])}
                disabled={sizeIndex === READER_SIZES.length - 1}
                className="rounded-full"
              >
                <Plus aria-hidden />
              </IconButton>
            </div>
          )}
          <SegmentTabs<ReaderView>
            label={t("story_reader_title")}
            value={shownView}
            onChange={setView}
            items={[
              { id: "story", label: t("story_reader_view_story") },
              { id: "analysis", label: t("story_reader_view_analysis"), disabled: !!analysisWaits, hint: analysisWaits },
            ]}
          />
          <IconButton size="icon-sm" label={t("story_reader_expand")} onClick={() => setExpanded(true)} disabled={!current || shownView !== "story"} className="rounded-full border border-line">
            <Maximize2 aria-hidden />
          </IconButton>
        </div>
      </header>

      {banner}

      {shownView === "analysis" ? (
        <div className="min-h-[18rem] px-5 py-5">
          {analysis}
        </div>
      ) : !current ? (
        <div className="flex min-h-[18rem] flex-1 items-center justify-center px-6 py-10">{emptyState}</div>
      ) : (
        <>
          {parts.length > 1 && (
            <div className="flex gap-1.5 overflow-x-auto border-b border-line px-4 py-2.5 [scrollbar-width:thin]" role="tablist" aria-label={t("story_reader_parts")}>
              {parts.map((part) => {
                const active = part.key === current.key;
                return (
                  <button
                    key={part.key}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => selectPart(part.key)}
                    className={cn(
                      "h-8 shrink-0 rounded-full border px-3 text-[12px] font-semibold outline-none transition-colors duration-200 focus-visible:ring-2 focus-visible:ring-brand-strong/60",
                      active
                        ? "border-brand-strong/50 bg-brand/20 text-ink"
                        : "border-line bg-white/[0.02] text-ink-muted hover:border-line-strong hover:text-ink"
                    )}
                  >
                    {part.label}
                  </button>
                );
              })}
            </div>
          )}
          <div
            ref={textRef}
            className={cn(
              "min-h-[18rem] px-5 pb-8 pt-6 sm:px-8",
              !whole && "max-h-[46rem] overflow-hidden",
              !whole && cut && "[mask-image:linear-gradient(180deg,#000_calc(100%-9rem),transparent)]"
            )}
          >
            <div className="mx-auto mb-6 max-w-[68ch] space-y-1.5">
              <h4 className="font-display text-[1.35rem] font-medium leading-tight text-ink">{current.label}</h4>
              {current.note && (
                <p className="border-l-2 border-brand-strong/50 pl-3 text-small italic leading-relaxed text-ink-muted">{current.note}</p>
              )}
            </div>
            <ReadingColumn text={current.text} size={size} limit={limit} onShowMore={() => setLimit((n) => n + PARAGRAPH_BATCH)} />
          </div>
          {(whole || cut) && (
            <div className="flex justify-center border-t border-line px-5 py-3">
              <Button variant="ghost" size="sm" onClick={() => setWhole((v) => !v)} aria-expanded={whole}>
                {t(whole ? "story_reader_less" : "story_reader_whole")}
                <ChevronDown aria-hidden className={cn("transition-transform duration-300", whole && "rotate-180")} />
              </Button>
            </div>
          )}
        </>
      )}

      <Dialog open={expanded} onOpenChange={setExpanded}>
        <DialogContent className="flex max-h-[92vh] w-[calc(100vw-2rem)] max-w-4xl flex-col">
          <DialogTitle>{current?.label ?? t("story_reader_title")}</DialogTitle>
          <DialogDescription className="sr-only">{t("story_reader_expanded_hint")}</DialogDescription>
          {current && (
            <div className="-mx-2 mt-4 min-h-0 flex-1 overflow-y-auto px-2 pb-4 [scrollbar-color:rgb(255_255_255/0.15)_transparent]">
              <ReadingColumn text={current.text} size={size} limit={limit} onShowMore={() => setLimit((n) => n + PARAGRAPH_BATCH)} />
            </div>
          )}
        </DialogContent>
      </Dialog>
    </section>
  );
}
