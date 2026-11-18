'use client';

import { useState } from 'react';
import { ArrowDown, ArrowUp, GripVertical, Plus, RotateCcw, Trash2 } from 'lucide-react';

import { Button, Checkbox, Field, IconButton, Input, NativeSelect } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import type { LayoutEditor } from '../../hooks/useLayoutEditor';
import { CATEGORIES, DESCRIPTION_MAX, inSlot, NAME_MAX, PERMANENCES, SLOTS, type WallSlot } from '../../utils/roomLayout';
import { CATEGORY_KEYS, LayoutChanges, ObjectChips, PERMANENCE_KEYS, SLOT_KEYS, valueLabel } from './RoomLayoutView';

const sectionTitle = 'text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle';
const dense = 'h-9 rounded-lg px-3 text-small';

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
    <fieldset className="space-y-4" disabled={disabled} data-testid="wall-order-editor">
      <legend className="mb-1 text-small font-semibold text-ink">{t('rc3_bible_layout_editor_title')}</legend>
      <p className="text-[12px] leading-snug text-ink-subtle">{t('rc3_bible_layout_editor_hint')}</p>

      {editor.rebasedFrom != null && (
        // RC4 E2-4.1 (F2, A+): after a conflict reload, say exactly what a save of the whole layout would do.
        <div
          className="space-y-3 rounded-xl border border-status-draft/30 bg-status-draft/10 px-3.5 py-3 text-small text-status-draft"
          data-testid="layout-rebase-review"
        >
          <p role="status" data-testid="layout-rebased">
            {interpolate(t('rc3_bible_layout_rebased'), { n: editor.rebasedFrom, latest })}
          </p>
          {editor.overwrites.length > 0 ? (
            <div className="space-y-1.5" data-testid="layout-overwrites">
              <div className="font-semibold">{interpolate(t('rc3_bible_layout_overwrites_title'), { n: editor.rebasedFrom })}</div>
              <LayoutChanges items={editor.overwrites} names={names} testId="layout-overwrites-list" />
            </div>
          ) : (
            <p data-testid="layout-no-overwrites">{interpolate(t('rc3_bible_layout_no_overwrites'), { n: editor.rebasedFrom })}</p>
          )}
          {editor.stale.length > 0 && (
            <div className="space-y-1.5 text-status-failed" data-testid="layout-stale">
              <div className="font-semibold">{interpolate(t('rc3_bible_layout_stale_title'), { n: latest })}</div>
              <ul className="list-disc pl-5">
                {editor.stale.map((o) => (
                  <li key={o.key}>{o.name || o.key}</li>
                ))}
              </ul>
            </div>
          )}
          <Button variant="secondary" size="sm" onClick={editor.reset} data-testid="layout-restart">
            <RotateCcw aria-hidden />
            {interpolate(t('rc3_bible_layout_restart'), { n: latest })}
          </Button>
        </div>
      )}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {SLOTS.map((s) => {
          const items = inSlot(editor.objects, s);
          return (
            <div key={s} className="space-y-2.5 rounded-2xl border border-line bg-white/[0.02] p-3" data-testid={`editor-slot-${s}`}>
              <div className={sectionTitle}>{t(SLOT_KEYS[s])}</div>
              {items.length === 0 && (
                <p className="rounded-lg border border-dashed border-line px-3 py-2.5 text-center text-xs text-ink-subtle">
                  {t('rc3_bible_layout_slot_empty')}
                </p>
              )}
              <ol className="space-y-2">
                {items.map((o, i) => (
                  <li key={o.key} className="space-y-2.5 rounded-xl border border-line bg-white/[0.02] px-3 py-2.5" data-testid={`editor-object-${o.key}`}>
                    <div className="flex flex-wrap items-center gap-1.5 text-xs">
                      <GripVertical aria-hidden className="-ml-1 size-3.5 shrink-0 text-ink-subtle" />
                      {o.order != null && <span className="font-mono text-ink-subtle">{o.order}.</span>}
                      <span className="text-small font-semibold text-ink">{o.name}</span>
                      {!o.objectId && (
                        <span className="rounded-full bg-status-completed/10 px-2 py-0.5 font-semibold text-status-completed">{t('rc3_bible_layout_new')}</span>
                      )}
                      {staleKeys.has(o.key) && (
                        <span className="rounded-full bg-status-failed/15 px-2 py-0.5 text-xs text-status-failed" data-testid={`editor-stale-${o.key}`}>
                          {interpolate(t('rc3_bible_layout_stale_chip'), { n: latest })}
                        </span>
                      )}
                      <ObjectChips object={o} />
                    </div>
                    <div className="flex items-center gap-1.5">
                      {s !== 'none' && (
                        <>
                          <IconButton
                            size="icon-sm"
                            variant="subtle"
                            className="size-9 shrink-0 rounded-lg"
                            disabled={i === 0}
                            label={interpolate(t('rc3_bible_layout_move_up'), { name: o.name })}
                            onClick={() => editor.moveUp(o.key)}
                          >
                            <ArrowUp aria-hidden />
                          </IconButton>
                          <IconButton
                            size="icon-sm"
                            variant="subtle"
                            className="size-9 shrink-0 rounded-lg"
                            disabled={i === items.length - 1}
                            label={interpolate(t('rc3_bible_layout_move_down'), { name: o.name })}
                            onClick={() => editor.moveDown(o.key)}
                          >
                            <ArrowDown aria-hidden />
                          </IconButton>
                        </>
                      )}
                      <NativeSelect
                        size="sm"
                        wrapperClassName="min-w-0 flex-1"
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
                      </NativeSelect>
                    </div>
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                      <NativeSelect
                        size="sm"
                        wrapperClassName="min-w-[7rem] flex-1"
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
                      </NativeSelect>
                      <label className="flex cursor-pointer items-center gap-2 text-small text-ink-muted">
                        <Checkbox
                          checked={o.continuityEssential}
                          aria-label={interpolate(t('rc3_bible_layout_essential_of'), { name: o.name })}
                          onChange={(e) => editor.setEssential(o.key, e.target.checked)}
                        />
                        {t('rc3_bible_layout_essential')}
                      </label>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="ml-auto px-2.5 hover:bg-status-failed/15 hover:text-status-failed"
                        disabled={o.anchored}
                        aria-label={interpolate(t('rc3_bible_layout_remove'), { name: o.name })}
                        onClick={() => editor.remove(o.key)}
                      >
                        <Trash2 aria-hidden />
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

      {/* Adding an object only changes this edit; nothing is saved until the decision below is recorded. */}
      <div className="space-y-4 rounded-2xl border border-dashed border-line-strong p-4" data-testid="layout-add">
        <div className={sectionTitle}>{t('rc3_bible_layout_add_title')}</div>
        <div className="grid gap-4 md:grid-cols-2">
          <Field label={t('rc3_bible_layout_add_name')}>
            <Input
              className={dense}
              value={name}
              maxLength={NAME_MAX}
              aria-label={t('rc3_bible_layout_add_name')}
              placeholder={t('rc3_bible_layout_add_name')}
              onChange={(e) => setName(e.target.value)}
            />
          </Field>
          <Field label={t('rc3_bible_layout_add_category')}>
            <NativeSelect size="sm" value={category} aria-label={t('rc3_bible_layout_add_category')} onChange={(e) => setCategory(e.target.value)}>
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {valueLabel(t, CATEGORY_KEYS, c)}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label={t('rc3_bible_layout_add_wall')}>
            <NativeSelect size="sm" value={slot} aria-label={t('rc3_bible_layout_add_wall')} onChange={(e) => setSlot(e.target.value as WallSlot)}>
              {SLOTS.map((option) => (
                <option key={option} value={option}>
                  {t(SLOT_KEYS[option])}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label={t('rc3_bible_layout_add_description')}>
            <Input
              className={dense}
              value={description}
              maxLength={DESCRIPTION_MAX}
              aria-label={t('rc3_bible_layout_add_description')}
              placeholder={t('rc3_bible_layout_add_description')}
              onChange={(e) => setDescription(e.target.value)}
            />
          </Field>
        </div>
        <div className="flex justify-end">
          <Button
            variant="secondary"
            size="sm"
            disabled={!name.trim()}
            onClick={() => {
              editor.add({ name, category, description, slot });
              setName('');
              setDescription('');
            }}
          >
            <Plus aria-hidden />
            {t('rc3_bible_layout_add')}
          </Button>
        </div>
      </div>

      {editor.problems.length > 0 && (
        <ul className="space-y-1 rounded-xl border border-status-draft/30 bg-status-draft/10 px-3.5 py-2.5 text-small text-status-draft" data-testid="layout-problems">
          {editor.problems.map((p) => (
            <li key={p}>{t(PROBLEM_KEYS[p])}</li>
          ))}
        </ul>
      )}

      <div className="space-y-2">
        <div className={sectionTitle}>{t('rc3_bible_layout_preview')}</div>
        <LayoutChanges items={editor.edits} names={names} testId="layout-preview" />
      </div>
    </fieldset>
  );
}
