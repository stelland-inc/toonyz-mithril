'use client';

import { useEffect, useMemo, useState } from 'react';
import { ImageIcon, Loader2 } from 'lucide-react';

import { Button } from '@/components/shadcnUI/Button';
import { useLanguage } from '@/contexts/LanguageContext';
import { subscribeToRc3Clips, subscribeToRc3VideoPlans } from '../../services/firestore/rc3Runs';
import type { Rc3Clip, Rc3VideoPlan } from '../../services/firestore/types';
import { usePromptReadingTranslation } from '../../hooks/usePromptReadingTranslation';
import { formatRc3RunTag } from '../utils/runLabel';
import { interpolate } from '@/lib/i18n';
import { rc3GlossaryGenders, rc3ResolveVoice } from '@/lib/rc3/voices';
import { useRc3Glossary } from '../hooks/useRc3Glossary';
import { rowKey, useRc3Sheets } from '../hooks/useRc3Sheets';
import { useRc3StyleProfile } from '../hooks/useRc3StyleProfile';
import { useRc3Voices } from '../hooks/useRc3Voices';
import { useRc3Upstream } from '../hooks/useRc3Upstream';
import StyleProfilePanel from '../../PropDesigner/StyleProfilePanel';
import { Rc3LanguageFlag, Rc3ShowOriginalToggle } from '../components/Rc3Reading';
import { sheetPromptCheck } from '../utils/language';
import { Rc3VoicePicker } from '../components/Rc3VoicePicker';
import { SheetEditArea } from '../components/SheetEditArea';
import { drawnFromOlderText, SheetHistory } from '../components/SheetHistory';
import { rc3RedrawImpact } from '../utils/redrawImpact';
import { rc3VoiceImpact } from '../utils/voiceImpact';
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
  // #1027 S16: depth 3 so the frames a redraw would touch are known; plans and clips follow.
  const up = useRc3Upstream(step.projectId, step.enabled, 3, step.rc3Selection);
  const sheets = useRc3Sheets(step.enabled ? step.projectId : null, up.run);
  const style = useRc3StyleProfile(step.enabled ? step.projectId : null);
  const reading = usePromptReadingTranslation(step.enabled ? step.projectId : null);
  const [showOriginal, setShowOriginal] = useState(false);
  const [plans, setPlans] = useState<Rc3VideoPlan[]>([]);
  const [clips, setClips] = useState<Rc3Clip[]>([]);
  const voices = useRc3Voices(step.enabled ? step.projectId : null);
  const glossary = useRc3Glossary(step.enabled ? step.projectId : null);
  const genders = useMemo(() => rc3GlossaryGenders(glossary), [glossary]);

  const runId = up.run?.id ?? null;
  const directionId = up.direction?.id ?? null;
  const storyboardId = up.storyboard?.id ?? null;
  const projectId = step.enabled ? step.projectId : null;
  useEffect(() => {
    setPlans([]);
    if (!projectId || !runId || !directionId || !storyboardId) return;
    return subscribeToRc3VideoPlans(projectId, runId, directionId, storyboardId, setPlans);
  }, [projectId, runId, directionId, storyboardId]);

  // The newest plan (plans arrive newest first): the one a redraw would leave behind.
  const planId = plans[0]?.id ?? null;
  useEffect(() => {
    setClips([]);
    if (!projectId || !runId || !directionId || !storyboardId || !planId) return;
    return subscribeToRc3Clips(projectId, runId, directionId, storyboardId, planId, setClips);
  }, [projectId, runId, directionId, storyboardId, planId]);

  // #1033 D12: "Change voice" on the video step names a character. Scroll to its picker once the
  // rows are there, then clear the focus.
  const focusVoice = step.rc3Selection.focusVoice ?? null;
  const setSelection = step.setRc3Selection;
  useEffect(() => {
    if (!focusVoice || sheets.loading) return;
    const node = Array.from(document.querySelectorAll<HTMLElement>('[data-voice-row]')).find(
      (el) => el.dataset.voiceRow === focusVoice.variantId
    );
    node?.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
    // Rows that have not arrived yet: keep the focus until they do. An unknown ID is dropped.
    if (node || sheets.rows.length > 0) setSelection({ focusVoice: null });
  }, [focusVoice, sheets.loading, sheets.rows, setSelection]);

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
                          {row.kind === 'character' && (() => {
                            // The backend reads the sheet text or the glossary text, never a story fact.
                            const text = row.docId || row.inGlossary ? row.description : '';
                            return (
                              <div data-voice-row={row.id}>
                              <Rc3VoicePicker
                                variantId={row.id}
                                current={voices.voiceFor(row.id, genders[row.id], text)}
                                impactOf={(voiceId) =>
                                  rc3VoiceImpact(
                                    clips,
                                    row.id,
                                    voiceId ?? rc3ResolveVoice(row.id, null, genders[row.id], text)
                                  )
                                }
                                onPick={(voiceId) => voices.pick(row.id, voiceId)}
                              />
                              </div>
                            );
                          })()}
                          {row.imageRef && up.direction && (() => {
                            const impact = rc3RedrawImpact(row.docId, up.direction.assetSources, up.frames, clips);
                            if (impact.frames === 0 && impact.clips === 0) return null;
                            return (
                              <div
                                className="text-xs text-amber-700 dark:text-amber-400"
                                data-testid={`redraw-impact-${row.id}`}
                              >
                                {interpolate(t('rc3_sheets_redraw_impact'), { frames: impact.frames, clips: impact.clips })}
                              </div>
                            );
                          })()}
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
                          <SheetEditArea
                            row={row}
                            actions={sheets}
                            busy={generating}
                            reading={reading}
                            showOriginal={showOriginal}
                          />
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
