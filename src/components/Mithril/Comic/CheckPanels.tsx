'use client';

import { useRef } from 'react';
import { ArrowDown, ArrowUp, Plus, RefreshCw, X } from 'lucide-react';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import { Button } from '@/components/shadcnUI/Button';
import type { MangaPage } from '../ImageToVideo/ImageSplitter/types';
import { lineNeedsSpeakerOrText, markChecked, needsCheck, type ComicLine, type ComicPanel, type LineKind, type RosterEntry } from './comicText';

const KINDS: LineKind[] = ['speech', 'thought', 'narration', 'sfx'];
const FIELD = 'w-full rounded-lg border border-line bg-canvas/40 px-2 py-1 text-sm';

export interface CheckPanelsProps {
  pages: MangaPage[];
  /** One entry per box of the page; undefined is a panel not read yet. */
  panelsOf: (page: MangaPage) => (ComicPanel | undefined)[];
  roster: RosterEntry[];
  disabled: boolean;
  onChange: (pageId: string, panels: ComicPanel[]) => void;
  onRename: (characterId: string, name: string) => void;
  onReread: (page: MangaPage, index: number) => void;
}

/** The panel's picture, cut from its page by its box (D17), so nothing extra is loaded or stored. */
function PanelPicture({ page, box }: { page: MangaPage; box: number[] }) {
  const [ymin, xmin, ymax, xmax] = box;
  const width = Math.max(xmax - xmin, 1);
  const height = Math.max(ymax - ymin, 1);
  return (
    <div
      className="relative w-full overflow-hidden rounded-lg border border-line"
      style={{ aspectRatio: `${width * (page.width || 1)} / ${height * (page.height || 1)}` }}
    >
      <img
        src={page.previewUrl}
        alt=""
        loading="lazy"
        className="absolute max-w-none"
        style={{
          width: `${(1000 / width) * 100}%`,
          left: `${(-xmin / width) * 100}%`,
          top: `${(-ymin / height) * 100}%`,
        }}
      />
    </div>
  );
}

export function CheckPanels({ pages, panelsOf, roster, disabled, onChange, onRename, onReread }: CheckPanelsProps) {
  const { t } = useLanguage();
  const list = useRef<HTMLDivElement>(null);
  const at = useRef(-1);
  const toCheck = pages.reduce((n, page) => n + panelsOf(page).filter((p) => p && needsCheck(p)).length, 0);

  const next = () => {
    const marked = list.current?.querySelectorAll('[data-needs-check="true"]');
    if (!marked?.length) return;
    at.current = (at.current + 1) % marked.length;
    marked[at.current].scrollIntoView({ behavior: 'smooth', block: 'center' });
  };

  let number = 0;
  return (
    <div ref={list} className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-sm">{interpolate(t('rc3_comic_to_check'), { n: toCheck })}</span>
        <Button type="button" variant="outline" size="sm" onClick={next} disabled={!toCheck}>
          {t('rc3_comic_next_check')}
        </Button>
      </div>

      {roster.length > 0 && (
        <fieldset className="flex flex-wrap gap-2" disabled={disabled}>
          <legend className="mb-1 text-xs text-ink-subtle">{t('rc3_comic_characters')}</legend>
          {roster.map((r) => (
            <input
              // Keyed by the name too, so a name from a new reading replaces the box's text.
              key={`${r.id}:${r.name}`}
              defaultValue={r.name}
              title={r.description}
              aria-label={r.description || r.name}
              className={`${FIELD} !w-40`}
              onBlur={(e) => {
                const name = e.target.value.trim();
                if (name && name !== r.name) onRename(r.id, name);
              }}
            />
          ))}
        </fieldset>
      )}
      <datalist id="comic-roster">
        {roster.map((r) => <option key={r.id} value={r.name} />)}
      </datalist>

      {pages.map((page) => {
        const panels = panelsOf(page);
        const read = panels.filter((p): p is ComicPanel => !!p);
        return panels.map((panel, index) => {
          number += 1;
          if (!panel) {
            return (
              <p key={`${page.id}:${index}`} className="rounded-xl border border-dashed border-line p-3 text-sm text-ink-subtle">
                {interpolate(t('rc3_comic_unread_panel'), { n: number })}
              </p>
            );
          }
          const save = (changed: ComicPanel) => onChange(page.id, read.map((p) => (p === panel ? changed : p)));
          const edit = (fields: Partial<ComicPanel>) => save({ ...panel, ...fields, edited: true });
          const setLines = (lines: ComicLine[]) =>
            edit({ missedWords: false, lines: lines.map((l) => ({ ...l, check: lineNeedsSpeakerOrText(l) })) });
          // An edited line is re-judged on its own; the marks on the other lines stay.
          const setLine = (i: number, fields: Partial<ComicLine>) =>
            edit({
              lines: panel.lines.map((l, j) => {
                if (j !== i) return l;
                const line = { ...l, ...fields };
                return { ...line, check: lineNeedsSpeakerOrText(line) };
              }),
            });
          const move = (i: number, by: number) => {
            const lines = [...panel.lines];
            [lines[i], lines[i + by]] = [lines[i + by], lines[i]];
            edit({ lines });
          };
          const marked = needsCheck(panel);
          return (
            <fieldset
              key={`${page.id}:${index}`}
              disabled={disabled}
              data-needs-check={marked}
              style={{ contentVisibility: 'auto', containIntrinsicSize: '0 260px' }}
              className={`grid gap-3 rounded-xl border p-3 md:grid-cols-[14rem_1fr] ${marked ? 'border-status-draft' : 'border-line'} ${panel.leftOut ? 'opacity-50' : ''}`}
            >
              <div className="space-y-2">
                <span className="text-xs text-ink-subtle">#{number}</span>
                <PanelPicture page={page} box={panel.box} />
                <label className="flex items-center gap-2 text-xs">
                  <input type="checkbox" checked={panel.leftOut} onChange={(e) => edit({ leftOut: e.target.checked })} />
                  {t('rc3_comic_leave_out')}
                </label>
              </div>
              <div className="space-y-2">
                <textarea
                  value={panel.action}
                  onChange={(e) => edit({ action: e.target.value })}
                  aria-label={t('rc3_comic_action')}
                  placeholder={t('rc3_comic_action')}
                  rows={2}
                  className={FIELD}
                />
                {panel.lines.map((line, i) => (
                  <div key={i} className={`flex flex-wrap items-start gap-1 ${line.check ? 'rounded-lg ring-1 ring-status-draft' : ''}`}>
                    <select
                      value={line.kind}
                      onChange={(e) => setLine(i, { kind: e.target.value as LineKind })}
                      aria-label={t('rc3_comic_kind')}
                      className={`${FIELD} !w-28`}
                    >
                      {KINDS.map((kind) => <option key={kind} value={kind}>{t(`rc3_comic_kind_${kind}`)}</option>)}
                    </select>
                    {(line.kind === 'speech' || line.kind === 'thought') && (
                      <input
                        list="comic-roster"
                        value={line.speakerName ?? roster.find((r) => r.id === line.speakerId)?.name ?? ''}
                        onChange={(e) => {
                          const match = roster.find((r) => r.name === e.target.value);
                          setLine(i, match ? { speakerId: match.id, speakerName: undefined } : { speakerId: undefined, speakerName: e.target.value });
                        }}
                        aria-label={t('rc3_comic_speaker')}
                        placeholder={t('rc3_comic_speaker')}
                        className={`${FIELD} !w-32`}
                      />
                    )}
                    <textarea
                      value={line.text}
                      onChange={(e) => setLine(i, { text: e.target.value })}
                      aria-label={t('rc3_comic_words')}
                      rows={1}
                      className={`${FIELD} !w-auto min-w-[12rem] flex-1`}
                    />
                    <Button type="button" variant="ghost" size="icon" disabled={i === 0} onClick={() => move(i, -1)} aria-label={t('rc3_comic_move_up')}>
                      <ArrowUp className="h-4 w-4" />
                    </Button>
                    <Button type="button" variant="ghost" size="icon" disabled={i === panel.lines.length - 1} onClick={() => move(i, 1)} aria-label={t('rc3_comic_move_down')}>
                      <ArrowDown className="h-4 w-4" />
                    </Button>
                    <Button type="button" variant="ghost" size="icon" onClick={() => setLines(panel.lines.filter((_, j) => j !== i))} aria-label={t('rc3_comic_remove_line')}>
                      <X className="h-4 w-4" />
                    </Button>
                  </div>
                ))}
                <div className="flex flex-wrap gap-2">
                  <Button type="button" variant="outline" size="sm" onClick={() => edit({ lines: [...panel.lines, { kind: 'speech', text: '', check: true }] })}>
                    <Plus className="h-4 w-4" />
                    {t('rc3_comic_add_line')}
                  </Button>
                  <Button type="button" variant="ghost" size="sm" onClick={() => onReread(page, index)}>
                    <RefreshCw className="h-4 w-4" />
                    {t('rc3_comic_read_again')}
                  </Button>
                  {marked && (
                    <Button type="button" variant="outline" size="sm" onClick={() => save(markChecked(panel))}>
                      {t('rc3_comic_looks_right')}
                    </Button>
                  )}
                </div>
              </div>
            </fieldset>
          );
        });
      })}
    </div>
  );
}
