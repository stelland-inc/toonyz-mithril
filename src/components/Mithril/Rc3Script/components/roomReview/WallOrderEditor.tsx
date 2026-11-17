'use client';

import { useState } from 'react';
import { ArrowDown, ArrowUp } from 'lucide-react';

import { Button } from '@/components/shadcnUI/Button';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import type { LayoutEditor } from '../../hooks/useLayoutEditor';
import { CATEGORIES, DESCRIPTION_MAX, inSlot, NAME_MAX, PERMANENCES, SLOTS, type WallSlot } from '../../utils/roomLayout';
import { CATEGORY_KEYS, LayoutChanges, ObjectChips, PERMANENCE_KEYS, SLOT_KEYS, valueLabel } from './RoomLayoutView';

const small = 'h-8 min-w-8 px-2 py-0.5 text-xs';
const field =
  'rounded border border-gray-300 bg-white px-1 py-0.5 text-xs text-gray-900 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100';

const PROBLEM_KEYS: Record<string, TranslationKey> = {
  limit: 'rc3_bible_layout_problem_limit',
  name: 'rc3_bible_layout_problem_name',
  description: 'rc3_bible_layout_problem_description',
  category: 'rc3_bible_layout_problem_category',
  stale: 'rc3_bible_layout_problem_stale',
};

/**
 * RC4 E2-4: the wall-order editor (E2-D6). Qualitative only: each object has a wall and an order along it, changed with
 * buttons (keyboard-friendly, no drag library). An object a zone anchors keeps its wall and cannot be removed (Q5).
 * Presentation only: the edit state is the `useLayoutEditor` hook's.
 */
export function WallOrderEditor({ editor, disabled }: { editor: LayoutEditor; disabled?: boolean }) {
  const { t } = useLanguage();
  const [name, setName] = useState('');
  const [category, setCategory] = useState<string>('furniture');
  const [description, setDescription] = useState('');
  const [slot, setSlot] = useState<WallSlot>('N');
  const { names } = editor;
  const latest = editor.latestVersion ?? '-';
  const staleKeys = new Set(editor.stale.map((o) => o.key));

  return (
    <fieldset className="space-y-3" disabled={disabled} data-testid="wall-order-editor">
      <legend className="font-semibold">{t('rc3_bible_layout_editor_title')}</legend>
      <p className="text-gray-600 dark:text-gray-400">{t('rc3_bible_layout_editor_hint')}</p>

      {editor.rebasedFrom != null && (
        // RC4 E2-4.1 (F2, A+): after a conflict reload, say exactly what a save of the whole layout would do.
        <div className="space-y-2 rounded border border-amber-200 p-2 text-amber-800 dark:border-amber-800 dark:text-amber-300" data-testid="layout-rebase-review">
          <p role="status" data-testid="layout-rebased">
            {interpolate(t('rc3_bible_layout_rebased'), { n: editor.rebasedFrom, latest })}
          </p>
          {editor.overwrites.length > 0 ? (
            <div className="space-y-1" data-testid="layout-overwrites">
              <div className="font-semibold">{interpolate(t('rc3_bible_layout_overwrites_title'), { n: editor.rebasedFrom })}</div>
              <LayoutChanges items={editor.overwrites} names={names} testId="layout-overwrites-list" />
            </div>
          ) : (
            <p data-testid="layout-no-overwrites">{interpolate(t('rc3_bible_layout_no_overwrites'), { n: editor.rebasedFrom })}</p>
          )}
          {editor.stale.length > 0 && (
            <div className="space-y-1 text-red-700 dark:text-red-400" data-testid="layout-stale">
              <div className="font-semibold">{interpolate(t('rc3_bible_layout_stale_title'), { n: latest })}</div>
              <ul className="list-disc pl-5">
                {editor.stale.map((o) => (
                  <li key={o.key}>{o.name || o.key}</li>
                ))}
              </ul>
            </div>
          )}
          <Button variant="outline" className={small} onClick={editor.reset} data-testid="layout-restart">
            {interpolate(t('rc3_bible_layout_restart'), { n: latest })}
          </Button>
        </div>
      )}

      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {SLOTS.map((s) => {
          const items = inSlot(editor.objects, s);
          return (
            <div key={s} className="space-y-1 rounded border border-gray-200 p-1 dark:border-gray-700" data-testid={`editor-slot-${s}`}>
              <div className="font-semibold">{t(SLOT_KEYS[s])}</div>
              {items.length === 0 && <p className="text-gray-500">{t('rc3_bible_layout_slot_empty')}</p>}
              <ol className="space-y-2">
                {items.map((o, i) => (
                  <li key={o.key} className="space-y-1 rounded border border-gray-100 p-1 dark:border-gray-800" data-testid={`editor-object-${o.key}`}>
                    <div className="flex flex-wrap items-center gap-1">
                      {o.order != null && <span className="font-mono">{o.order}.</span>}
                      <span className="font-semibold">{o.name}</span>
                      {!o.objectId && <span className="text-green-700 dark:text-green-400">{t('rc3_bible_layout_new')}</span>}
                      {staleKeys.has(o.key) && (
                        <span className="rounded-full bg-red-100 px-2 py-0.5 text-xs text-red-800 dark:bg-red-900/40 dark:text-red-300" data-testid={`editor-stale-${o.key}`}>
                          {interpolate(t('rc3_bible_layout_stale_chip'), { n: latest })}
                        </span>
                      )}
                      <ObjectChips object={o} />
                    </div>
                    <div className="flex flex-wrap items-center gap-1">
                      {s !== 'none' && (
                        <>
                          <Button
                            variant="outline"
                            className={small}
                            disabled={i === 0}
                            aria-label={interpolate(t('rc3_bible_layout_move_up'), { name: o.name })}
                            onClick={() => editor.moveUp(o.key)}
                          >
                            <ArrowUp className="h-3 w-3" />
                          </Button>
                          <Button
                            variant="outline"
                            className={small}
                            disabled={i === items.length - 1}
                            aria-label={interpolate(t('rc3_bible_layout_move_down'), { name: o.name })}
                            onClick={() => editor.moveDown(o.key)}
                          >
                            <ArrowDown className="h-3 w-3" />
                          </Button>
                        </>
                      )}
                      <select
                        className={field}
                        value={s}
                        disabled={o.anchored}
                        aria-label={interpolate(t('rc3_bible_layout_wall_of'), { name: o.name })}
                        onChange={(e) => editor.moveTo(o.key, e.target.value as WallSlot)}
                      >
                        {SLOTS.map((option) => (
                          <option key={option} value={option}>
                            {t(SLOT_KEYS[option])}
                          </option>
                        ))}
                      </select>
                      <label className="flex items-center gap-1">
                        <input
                          type="checkbox"
                          checked={o.continuityEssential}
                          aria-label={interpolate(t('rc3_bible_layout_essential_of'), { name: o.name })}
                          onChange={(e) => editor.setEssential(o.key, e.target.checked)}
                        />
                        {t('rc3_bible_layout_essential')}
                      </label>
                      <select
                        className={field}
                        value={o.permanence}
                        aria-label={interpolate(t('rc3_bible_layout_permanence_of'), { name: o.name })}
                        onChange={(e) => editor.setPermanence(o.key, e.target.value)}
                      >
                        {/* F3: a legacy value outside the list stays selectable as it is. */}
                        {!(PERMANENCES as readonly string[]).includes(o.permanence) && <option value={o.permanence}>{o.permanence}</option>}
                        {PERMANENCES.map((p) => (
                          <option key={p} value={p}>
                            {valueLabel(t, PERMANENCE_KEYS, p)}
                          </option>
                        ))}
                      </select>
                      <Button
                        variant="outline"
                        className={small}
                        disabled={o.anchored}
                        aria-label={interpolate(t('rc3_bible_layout_remove'), { name: o.name })}
                        onClick={() => editor.remove(o.key)}
                      >
                        {t('rc3_bible_layout_remove_short')}
                      </Button>
                    </div>
                  </li>
                ))}
              </ol>
            </div>
          );
        })}
      </div>

      <div className="space-y-1 rounded border border-gray-200 p-2 dark:border-gray-700" data-testid="layout-add">
        <div className="font-semibold">{t('rc3_bible_layout_add_title')}</div>
        <div className="flex flex-col gap-1 sm:flex-row sm:flex-wrap sm:items-center">
          <input
            className={field}
            value={name}
            maxLength={NAME_MAX}
            aria-label={t('rc3_bible_layout_add_name')}
            placeholder={t('rc3_bible_layout_add_name')}
            onChange={(e) => setName(e.target.value)}
          />
          <select className={field} value={category} aria-label={t('rc3_bible_layout_add_category')} onChange={(e) => setCategory(e.target.value)}>
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {valueLabel(t, CATEGORY_KEYS, c)}
              </option>
            ))}
          </select>
          <select className={field} value={slot} aria-label={t('rc3_bible_layout_add_wall')} onChange={(e) => setSlot(e.target.value as WallSlot)}>
            {SLOTS.map((option) => (
              <option key={option} value={option}>
                {t(SLOT_KEYS[option])}
              </option>
            ))}
          </select>
          <input
            className={field}
            value={description}
            maxLength={DESCRIPTION_MAX}
            aria-label={t('rc3_bible_layout_add_description')}
            placeholder={t('rc3_bible_layout_add_description')}
            onChange={(e) => setDescription(e.target.value)}
          />
          <Button
            variant="outline"
            className={small}
            disabled={!name.trim()}
            onClick={() => {
              editor.add({ name, category, description, slot });
              setName('');
              setDescription('');
            }}
          >
            {t('rc3_bible_layout_add')}
          </Button>
        </div>
      </div>

      {editor.problems.length > 0 && (
        <ul className="text-amber-700 dark:text-amber-400" data-testid="layout-problems">
          {editor.problems.map((p) => (
            <li key={p}>{t(PROBLEM_KEYS[p])}</li>
          ))}
        </ul>
      )}

      <div className="space-y-1">
        <div className="font-semibold">{t('rc3_bible_layout_preview')}</div>
        <LayoutChanges items={editor.edits} names={names} testId="layout-preview" />
      </div>
    </fieldset>
  );
}
