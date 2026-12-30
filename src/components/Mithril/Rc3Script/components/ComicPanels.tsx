'use client';

/** #1209 section 6: what a character's or a place's card shows of the webtoon it is drawn from. */
import { useState } from 'react';

import { Button, Checkbox } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import {
  characterCandidates,
  matchRoster,
  panelKey,
  panelRef,
  placeCandidates,
  samePictures,
  type PanelPick,
} from '../../Comic/comicPanels';
import type { RosterEntry } from '../../Comic/comicText';
import { MAX_REFERENCES, type UseRc3Sheets } from '../hooks/useRc3Sheets';
import type { ComicPanelsState } from '../hooks/useComicPanels';
import type { Rc3NextDrawing } from '../utils/nextDrawing';
import type { ScreenplayScene } from '../utils/screenplay';
import type { Rc3SheetRow } from '../utils/sheets';

/** One panel: its saved crop, or the page shown through its box. Loaded only when near the screen. */
function PanelThumb({ url, box, size, alt }: { url: string; box?: number[]; size?: number[]; alt: string }) {
  if (!box) {
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={url} alt={alt} loading="lazy" className="size-20 rounded-lg border border-line bg-black/30 object-contain" />;
  }
  const [ymin, xmin, ymax, xmax] = box;
  const [w, h] = [xmax - xmin, ymax - ymin];
  // shortcut: an old list has no pixel size, so its box's shape stands in and the picture can look stretched.
  const ratio = size ? size[0] / size[1] : w / h;
  return (
    <span
      className="relative block overflow-hidden rounded-lg border border-line bg-black/30"
      style={{ width: ratio >= 1 ? '5rem' : `${5 * ratio}rem`, aspectRatio: String(ratio) }}
    >
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={url}
        alt={alt}
        loading="lazy"
        className="absolute max-w-none"
        style={{
          width: `${(1000 / w) * 100}%`,
          height: `${(1000 / h) * 100}%`,
          left: `${(-xmin / w) * 100}%`,
          top: `${(-ymin / h) * 100}%`,
        }}
      />
    </span>
  );
}

const thumbOf = (pick: PanelPick, alt: string) =>
  pick.url !== undefined ? (
    <PanelThumb url={pick.url} alt={alt} />
  ) : (
    <PanelThumb url={pick.pageImageUrl} box={pick.box} size={pick.size} alt={alt} />
  );

interface Props {
  row: Rc3SheetRow;
  comic: ComicPanelsState;
  scenes: ScreenplayScene[];
  /** What the next draw sends (`nextDrawing`). */
  next: Pick<Rc3NextDrawing, 'panels' | 'panelRefs' | 'references'>;
  /** The card has an approved text look as well. */
  fromRecord: boolean;
  disabled: boolean;
  actions: Pick<UseRc3Sheets, 'saveComicPicks' | 'saveComicMatch'>;
}

export function ComicPanels({ row, comic, scenes, next, fromRecord, disabled, actions }: Props) {
  const { t } = useLanguage();
  // The ticked panels while the list is open; null: closed.
  const [ticked, setTicked] = useState<Map<string, PanelPick> | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [choosing, setChoosing] = useState(false);
  if (comic.status === 'off') return null;

  // A place has no one to match: its panels are those of its scenes.
  const place = row.kind === 'background';
  const ready = comic.status === 'ready' ? comic : null;
  const match = ready && !place ? matchRoster(row.label, ready.roster, row.comicRosterId) : null;
  const candidates = !ready
    ? null
    : place
      ? { panels: placeCandidates(ready.panels, scenes, row.id), otherVersion: false }
      : match
        ? characterCandidates(ready.panels, scenes, row.id, match.id)
        : null;
  const all = ready ? ready.panels.flatMap((panel) => panel ?? []) : [];
  const byKey = ticked && new Map(all.map((panel) => [panelKey(panel), panel]));
  const picks = next.panels;
  const sent = next.panelRefs;
  // Uploads and a base sheet take places first.
  const room = MAX_REFERENCES - (next.references.length - sent.length);
  const drawnFrom = row.currentDraw?.panels ?? [];
  // Only the picks the next draw sends count. After a new match nothing is saved, but the picture still has its panels.
  const changed =
    Boolean(row.imageRef && (row.comicPanels || (ready && drawnFrom.length > 0))) &&
    !samePictures(drawnFrom, sent);
  const asking = Boolean(ready) && !place && (choosing || (!match && row.comicRosterId === undefined));

  const listed = (): PanelPick[] => {
    const found: PanelPick[] = showAll || !candidates ? all : candidates.panels;
    // A saved pick stays in the list, also when it is no longer a candidate.
    const inList = new Set(found.map(panelKey));
    return [...picks.filter((pick) => !inList.has(panelKey(pick))), ...found];
  };
  const open = () => {
    setShowAll(false);
    setTicked(new Map(picks.map((pick) => [panelKey(pick), pick])));
  };
  const toggle = (pick: PanelPick) =>
    setTicked((now) => {
      const nextTicked = new Map(now);
      if (!nextTicked.delete(panelKey(pick))) nextTicked.set(panelKey(pick), pick);
      return nextTicked;
    });
  const save = () => {
    if (!ticked) return;
    // A saved pick keeps its file.
    const saved = new Map((row.comicPanels ?? []).map((pick) => [panelKey(pick), pick]));
    void actions.saveComicPicks?.(row, [...ticked.values()].map((pick) => saved.get(panelKey(pick)) ?? pick));
    setTicked(null);
  };
  const choose = (rosterId: string) => {
    setChoosing(false);
    setTicked(null);
    void actions.saveComicMatch?.(row, rosterId);
  };
  const pictureOf = (entry: RosterEntry) => {
    const page = all.find((panel) => panel.pageId === entry.referencePageId);
    return page && <PanelThumb url={page.pageImageUrl} box={entry.referenceBox} alt="" />;
  };
  const busy = disabled || !row.docId;

  return (
    <section className="space-y-2 rounded-2xl border border-line p-4 text-xs leading-relaxed text-ink-muted" data-testid={`comic-panels-${row.id}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-small font-semibold text-ink">{t('rc3_comic_panels_title')}</h4>
        <div className="flex gap-2">
          {ready && !place && !asking && (
            <Button variant="secondary" size="sm" disabled={busy} onClick={() => setChoosing(true)}>
              {match ? match.name : t('rc3_comic_panels_nobody')}
            </Button>
          )}
          {candidates && (
            <Button variant="secondary" size="sm" disabled={busy} aria-expanded={ticked !== null} onClick={ticked ? () => setTicked(null) : open}>
              {t(ticked ? 'cancel' : 'rc3_comic_panels_change')}
            </Button>
          )}
        </div>
      </div>

      {comic.status === 'loading' && <p role="status">{t('rc3_comic_panels_loading')}</p>}
      {comic.status === 'unmatched' && <p className="text-status-draft">{t('rc3_comic_panels_unmatched')}</p>}

      {asking && ready && (
        <div className="space-y-2">
          <p className="font-medium text-ink">{t('rc3_comic_panels_who')}</p>
          <div className="flex flex-wrap gap-2">
            {ready.roster.map((entry) => (
              <button
                key={entry.id}
                type="button"
                disabled={busy}
                aria-pressed={match?.id === entry.id}
                onClick={() => choose(entry.id)}
                className="flex flex-col items-center gap-1 rounded-xl border border-line p-2 text-ink hover:border-brand-strong/60 disabled:opacity-40 aria-pressed:border-brand-strong"
              >
                {pictureOf(entry)}
                <span>{entry.name}</span>
              </button>
            ))}
            <Button variant="secondary" size="sm" disabled={busy} onClick={() => choose('')}>
              {t('rc3_comic_panels_nobody')}
            </Button>
          </div>
        </div>
      )}

      {picks.length > 0 ? (
        <ul className="flex flex-wrap items-end gap-2">
          {picks.map((pick, i) => (
            <li key={panelKey(pick)} className="space-y-1">
              {thumbOf(pick, interpolate(t('rc3_comic_panels_alt'), { n: i + 1 }))}
              {!sent.includes(panelRef(pick)) && <span className="block text-status-draft">{t('rc3_sheets_reference_not_sent')}</span>}
            </li>
          ))}
        </ul>
      ) : (
        comic.status !== 'loading' && comic.status !== 'failed' && <p className="font-medium text-status-draft">{t('rc3_comic_panels_none')}</p>
      )}
      {!row.comicPanels && candidates?.otherVersion && <p className="text-status-draft">{t('rc3_comic_panels_other_version')}</p>}
      {fromRecord && picks.length > 0 && <p>{t('rc3_comic_panels_over_look')}</p>}
      {changed && <p className="text-status-draft">{t('rc3_comic_panels_changed')}</p>}

      {ticked && candidates && (
        <div className="space-y-2 border-t border-line pt-3">
          {candidates?.otherVersion && <p className="text-status-draft">{t('rc3_comic_panels_other_version')}</p>}
          <label className="flex items-center gap-2">
            <Checkbox checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
            {t('rc3_comic_panels_show_all')}
          </label>
          <ul className="flex max-h-96 flex-wrap items-start gap-2 overflow-y-auto">
            {listed().map((pick, i) => {
              const key = panelKey(pick);
              const checked = ticked.has(key);
              const others = byKey?.get(key)?.characterIds.some((id) => id !== match?.id);
              return (
                <li key={key} className="w-24">
                  <label className="flex flex-col gap-1">
                    <Checkbox checked={checked} disabled={!checked && ticked.size >= room} onChange={() => toggle(pick)} />
                    {thumbOf(pick, interpolate(t('rc3_comic_panels_alt'), { n: i + 1 }))}
                    {others && <span className="text-status-draft">{t(place ? 'rc3_comic_panels_people' : 'rc3_comic_panels_others')}</span>}
                  </label>
                </li>
              );
            })}
          </ul>
          <Button size="sm" disabled={busy || ticked.size > room} onClick={save}>
            {interpolate(t('rc3_comic_panels_use'), { n: ticked.size, max: Math.max(0, room) })}
          </Button>
        </div>
      )}
    </section>
  );
}
