'use client';

import { useState } from 'react';
import { ImageIcon, Loader2 } from 'lucide-react';

import { Button } from '@/components/shadcnUI/Button';
import { useLanguage } from '@/contexts/LanguageContext';
import { usePromptReadingTranslation } from '../../hooks/usePromptReadingTranslation';
import { formatRc3RunTag } from '../utils/runLabel';
import { interpolate } from '@/lib/i18n';
import { useRc3Config } from '@/lib/rc3/useRc3Config';
import { useRc3Identity } from '../hooks/useRc3Identity';
import { IdentityPanel } from '../components/IdentityPanel';
import { SeriesJoinLine, SeriesSheetOffer } from '../components/SeriesSheetOffer';
import { useRc3SeriesAssets } from '../hooks/useRc3SeriesAssets';
import { offerRowKind } from '@/lib/rc3/rc3SeriesAssets';
import { PlaceSetPanel } from '../components/PlaceSetPanel';
import { RoomReviewPanel } from '../components/RoomReviewPanel';
import { rowKey, useRc3Sheets } from '../hooks/useRc3Sheets';
import { useRc3StyleProfile } from '../hooks/useRc3StyleProfile';
import { useRc3Upstream } from '../hooks/useRc3Upstream';
import StyleProfilePanel from '../../PropDesigner/StyleProfilePanel';
import { Rc3LanguageFlag, Rc3ShowOriginalToggle } from '../components/Rc3Reading';
import { sheetPromptCheck } from '../utils/language';
import { SheetEditArea } from '../components/SheetEditArea';
import { BackgroundViewsPanel } from '../components/BackgroundViewsPanel';
import { drawnFromOlderText, SheetHistory } from '../components/SheetHistory';
import type { Rc3SheetRow } from '../utils/sheets';
import { Rc3UpstreamPicker } from './Rc3UpstreamPicker';
import { useRc3Step } from './useRc3Step';

const GROUPS: Array<{ kind: Rc3SheetRow['kind']; titleKey: 'rc3_sheets_characters' | 'rc3_sheets_backgrounds' | 'rc3_sheets_items' }> = [
  { kind: 'character', titleKey: 'rc3_sheets_characters' },
  { kind: 'background', titleKey: 'rc3_sheets_backgrounds' },
  { kind: 'item', titleKey: 'rc3_sheets_items' },
];

/** RC3 stepper step: character and background sheets for one approved script (#991 D7). */
export default function Rc3SheetsStep() {
  const { t } = useLanguage();
  const step = useRc3Step();
  const up = useRc3Upstream(step.projectId, step.enabled, 1, step.rc3Selection);
  const sheets = useRc3Sheets(step.enabled ? step.projectId : null, up.run);
  const style = useRc3StyleProfile(step.enabled ? step.projectId : null);
  const reading = usePromptReadingTranslation(step.enabled ? step.projectId : null);
  const [showOriginal, setShowOriginal] = useState(false);
  const config = useRc3Config();
  const identityOn = Boolean(config?.identityAssets);
  const characters = sheets.rows.filter((row) => row.kind === 'character');
  // Audit P1.3: crops and identity records, re-read when a character sheet changes.
  const identity = useRc3Identity(
    step.enabled ? step.projectId : null,
    identityOn,
    characters.map((row) => row.imageRef ?? '').join('|')
  );
  // Audit P2.5: sheets other episodes of the series drew, re-read when this project's sheets change.
  const series = useRc3SeriesAssets(
    step.enabled ? step.projectId : null,
    Boolean(config?.seriesAssets),
    sheets.rows.map((row) => `${row.id}:${row.imageRef ?? ''}`).join('|')
  );

  if (!step.enabled) {
    return <div className="p-6 text-sm text-gray-600 dark:text-gray-400">{t('rc3_script_disabled')}</div>;
  }

  const missingEntries = sheets.rows.some((row) => !row.docId);
  const drawn = sheets.rows.filter((row) => row.imageRef).length;

  return (
    <div className="w-full space-y-4">
      <h2 className="text-xl font-bold text-gray-900 dark:text-gray-100">{t('rc3_sheets_title')}</h2>
      <Rc3UpstreamPicker
        labelKey="rc3_step_pick_run"
        missingKey="rc3_step_approve_script_first"
        options={up.runs.map((r) => ({
          id: r.id,
          label: formatRc3RunTag(up.runTags[r.id], (n) => interpolate(t('rc3_script_source_part'), { n })),
        }))}
        selectedId={up.run?.id ?? null}
        onChange={(id) => step.setRc3Selection({ runId: id, directionId: null, storyboardId: null })}
        approveStageId={step.stageIdOf('rc3-script')}
        onGoApprove={step.goToStage}
      />

      {up.run && (
        <>
          <Rc3ShowOriginalToggle reading={reading} value={showOriginal} onChange={setShowOriginal} />
          {step.projectId && (
            <StyleProfilePanel
              projectId={step.projectId}
              profile={style.profile}
              onSave={(anchors, rules) => style.save(anchors, rules, sheets.styleText)}
            />
          )}
          <p className="text-sm text-gray-600 dark:text-gray-400">{t('rc3_sheets_intro')}</p>
          <div className="flex flex-wrap items-center gap-3">
            <Button
              className="h-auto gap-2 px-4 py-2 text-sm"
              onClick={() => void sheets.createEntries()}
              disabled={sheets.creating || sheets.loading || !missingEntries}
            >
              {sheets.creating && <Loader2 className="h-4 w-4 animate-spin" />}
              {sheets.creating ? t('rc3_sheets_creating') : t('rc3_sheets_create')}
            </Button>
            <span className="text-sm text-gray-700 dark:text-gray-300">
              {interpolate(t('rc3_sheets_drawn_count'), { drawn, total: sheets.rows.length })}
            </span>
            {sheets.error && <span className="text-sm text-red-600 dark:text-red-400">{sheets.error}</span>}
          </div>
          <SeriesJoinLine series={series} />

          {sheets.rows.length === 0 && !sheets.loading && (
            <p className="text-sm text-gray-500 dark:text-gray-400">{t('rc3_sheets_empty')}</p>
          )}

          {GROUPS.map(({ kind, titleKey }) => {
            const rows = sheets.rows.filter((row) => row.kind === kind);
            if (rows.length === 0) return null;
            return (
              <section key={kind} className="space-y-2">
                <h3 className="text-lg font-bold text-gray-900 dark:text-gray-100">{t(titleKey)}</h3>
                <ul className="space-y-3">
                  {rows.map((row) => {
                    const state = sheets.states[rowKey(row)];
                    const generating = state?.status === 'generating';
                    return (
                      <li
                        key={rowKey(row)}
                        className="flex flex-col items-start gap-4 rounded-lg border border-gray-200 bg-white p-3 shadow-sm md:flex-row dark:border-gray-700 dark:bg-gray-800"
                      >
                        {/* Left column: the sheet, like a Prop Designer card */}
                        <div className="w-full shrink-0 md:w-2/5">
                          <div className="relative flex aspect-[16/9] w-full items-center justify-center overflow-hidden rounded border border-gray-200 bg-gray-100 dark:border-gray-900 dark:bg-black/60">
                            {generating ? (
                              <div className="flex flex-col items-center gap-2 text-gray-500">
                                <Loader2 className="h-10 w-10 animate-spin" />
                                <span className="text-sm">{t('rc3_sheets_drawing')}</span>
                              </div>
                            ) : row.imageRef ? (
                              // eslint-disable-next-line @next/next/no-img-element
                              <img src={row.imageRef} alt={row.label} className="block h-full w-full object-contain" />
                            ) : (
                              <ImageIcon className="h-10 w-10 text-gray-400 dark:text-gray-700" strokeWidth={1} />
                            )}
                          </div>
                          {!generating && drawnFromOlderText(row.currentDraw, row.description) && (
                            <p
                              className="mt-1 text-xs text-amber-700 dark:text-amber-400"
                              data-testid={`sheet-current-older-${row.id}`}
                            >
                              {t('rc3_sheets_history_current_older_text')}
                            </p>
                          )}
                          <SheetHistory
                            row={row}
                            disabled={generating || sheets.restoring != null}
                            saving={sheets.restoring === rowKey(row)}
                            errorCode={sheets.restoreError?.rowKey === rowKey(row) ? sheets.restoreError.code : null}
                            onRestore={(r, entry) => void sheets.restore(r, entry)}
                          />
                        </div>

                        {/* Right column: name, status, draw action, text and references */}
                        <div className="flex w-full min-w-0 flex-1 flex-col gap-2">
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <div className="min-w-0">
                              <div className="flex flex-wrap items-center gap-2 text-sm font-bold text-gray-900 dark:text-gray-100">
                                <span>
                                  {row.label} <span className="font-mono text-xs font-normal text-gray-500">{row.id}</span>
                                </span>
                                <Rc3LanguageFlag
                                  check={sheetPromptCheck(row, sheets.defaultPrompt)}
                                  testId={`row-lang-flag-${row.id}`}
                                  hintKey="rc3_language_flag_sheet_hint"
                                />
                                {row.inGlossary === false && (
                                  <span
                                    className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-bold text-amber-800 dark:bg-amber-900/40 dark:text-amber-300"
                                    title={t('rc3_sheets_not_in_glossary_hint')}
                                    data-testid={`row-glossary-flag-${row.id}`}
                                  >
                                    {t('rc3_sheets_not_in_glossary')}
                                  </span>
                                )}
                              </div>
                              <div className="text-xs text-gray-600 dark:text-gray-400">
                                {!row.docId
                                  ? t('rc3_sheets_no_entry')
                                  : row.imageRef
                                    ? t('rc3_sheets_drawn')
                                    : t('rc3_sheets_not_drawn')}
                              </div>
                              {!row.docId && row.orphans && row.orphans.length > 0 && (
                                // Batch 12: a sheet drawn for an earlier ID of this character or place.
                                <label className="flex flex-wrap items-center gap-1 text-xs text-gray-600 dark:text-gray-400">
                                  {t('rc3_sheets_use_existing')}
                                  <select
                                    data-testid={`row-orphans-${row.id}`}
                                    className="rounded border border-gray-300 bg-white px-1 py-0.5 text-xs dark:border-gray-600 dark:bg-gray-900"
                                    defaultValue=""
                                    onChange={(e) => {
                                      if (e.target.value) void sheets.linkOrphan(row, e.target.value);
                                    }}
                                  >
                                    <option value="">{t('rc3_sheets_use_existing_none')}</option>
                                    {row.orphans.map((o) => (
                                      <option key={o.docId} value={o.docId}>
                                        {o.key}
                                      </option>
                                    ))}
                                  </select>
                                </label>
                              )}
                            </div>
                            <Button
                              variant="outline"
                              className="h-auto gap-2 px-3 py-1.5 text-xs"
                              disabled={!row.docId || generating}
                              onClick={() => void sheets.draw(row)}
                            >
                              {generating && <Loader2 className="h-3 w-3 animate-spin" />}
                              {generating
                                ? t('rc3_sheets_drawing')
                                : row.imageRef
                                  ? t('rc3_sheets_redraw')
                                  : t('rc3_sheets_draw')}
                            </Button>
                          </div>
                          {state?.status === 'failed' && (
                            <div className="text-xs text-red-600 dark:text-red-400">
                              {t('rc3_sheets_failed')}: {state.styleDrift ? t('rc3_sheets_style_drift') : state.error}
                            </div>
                          )}
                          {state?.status === 'failed' && state.personSentences && state.personSentences.length > 0 && (
                            <div className="space-y-1 text-xs text-gray-700 dark:text-gray-300">
                              <div>{t('rc3_sheets_person_found')}</div>
                              <ul className="list-disc pl-5">
                                {state.personSentences.map((sentence) => (
                                  <li key={sentence}>{sentence}</li>
                                ))}
                              </ul>
                              <Button
                                variant="outline"
                                className="h-auto px-3 py-1 text-xs"
                                disabled={generating}
                                onClick={() => void sheets.removeAndDraw(row)}
                              >
                                {t('rc3_sheets_person_remove_draw')}
                              </Button>
                            </div>
                          )}
                          {(() => {
                            const offer = !row.imageRef ? series.offerFor(row.id) : null;
                            return offer && offerRowKind(offer) === row.kind ? (
                              <SeriesSheetOffer offer={offer} series={series} onUsed={() => void sheets.refresh()} />
                            ) : null;
                          })()}
                          <SheetEditArea
                            row={row}
                            actions={sheets}
                            busy={generating}
                            reading={reading}
                            showOriginal={showOriginal}
                          />
                          {identityOn && row.kind === 'character' && row.docId && (
                            <IdentityPanel
                              entityId={row.id}
                              drawn={Boolean(row.imageRef)}
                              others={characters
                                .filter((other) => other.id !== row.id && other.imageRef)
                                .map((other) => ({ id: other.id, label: other.label }))}
                              identity={identity}
                            />
                          )}
                          {row.kind === 'background' && row.docId && row.imageRef && step.projectId && (
                            // Intent rc3-one-background-for-every-zone: views for other zones of this place.
                            <BackgroundViewsPanel projectId={step.projectId} backgroundId={row.docId} />
                          )}
                          {config?.placeSets && row.kind === 'background' && row.docId && row.imageRef && step.projectId && (
                            // Audit P1.4: the place as a set: record, plate walls, people checks.
                            <PlaceSetPanel projectId={step.projectId} backgroundId={row.docId} />
                          )}
                          {row.kind === 'background' && row.docId && step.projectId && (
                            // RC4 E2-3: the owner's review of the Bible room this sheet is bound to (hidden when off or unbound).
                            <RoomReviewPanel projectId={step.projectId} backgroundId={row.docId} />
                          )}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              </section>
            );
          })}
        </>
      )}
    </div>
  );
}
