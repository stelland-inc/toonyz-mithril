"use client";

import { useEffect, useState } from "react";
import { BookA, Languages, RefreshCw, Trash2 } from "lucide-react";
import { Button, IconButton, Input, NativeSelect, cn } from "@/ui";
import { Disclosure, FormActions, StatusPill, UnsavedNote, type StatusTone } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { step3LanguageName } from "../utils/step3Names";
import { interpolate } from "@/lib/i18n";
import { callVoiceBible, VoiceBibleError, type LexiconTerm, type VoiceBibleAction } from "@/lib/rc3/rc3VoiceBible";
import { subscribeToRc3Lexicon, type Rc3Lexicon } from "../../services/firestore/rc3VoiceBible";

const LANGUAGES = ["ko", "en", "ja", "zh"] as const;

/**
 * Audio V3 (intent rc3-names-and-languages-drift): how names and coined terms are said, for the
 * whole series. The PD seeds the glossary's names, writes an alias (as it should be read) or IPA
 * for the ones that need it, saves, and syncs to the ElevenLabs dictionary every line then uses.
 */
export function PronunciationPanel({
  projectId,
  seriesId,
  approver,
}: {
  projectId: string;
  seriesId: string | null;
  approver: { id: string; name: string } | null;
}) {
  const { t } = useLanguage();
  const [lexicon, setLexicon] = useState<Rc3Lexicon | null>(null);
  const [terms, setTerms] = useState<LexiconTerm[]>([]);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState<VoiceBibleAction | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLexicon(null);
    return subscribeToRc3Lexicon(projectId, seriesId, (next) => {
      setLexicon(next);
      if (next) setTerms(next.terms.map((term) => ({ ...term })));
      setDirty(false);
    });
  }, [projectId, seriesId]);

  const run = async (action: VoiceBibleAction, body: { terms?: LexiconTerm[] } = {}) => {
    setBusy(action);
    setError(null);
    try {
      await callVoiceBible(action, { projectId, ...body });
    } catch (err) {
      console.error(`Lexicon ${action} failed:`, err);
      setError(
        err instanceof VoiceBibleError && err.code === "nothing_to_sync"
          ? t("rc3_lexicon_nothing_to_sync")
          : interpolate(t("rc3_voice_bible_failed"), { error: err instanceof Error ? err.message : String(err) })
      );
    } finally {
      setBusy(null);
    }
  };

  const update = (index: number, patch: Partial<LexiconTerm>) => {
    setTerms(terms.map((term, i) => (i === index ? { ...term, ...patch } : term)));
    setDirty(true);
  };

  const state = lexicon?.provider?.elevenlabs;
  const version = lexicon?.version ?? 0;
  const status = !state?.syncedVersion
    ? t("rc3_lexicon_not_synced")
    : state.syncedVersion === version
      ? interpolate(t("rc3_lexicon_synced"), { version, rules: state.rulesCount ?? 0 })
      : interpolate(t("rc3_lexicon_behind"), { synced: state.syncedVersion, version });
  const locked = !approver || busy !== null;

  const statusTone: StatusTone = !state?.syncedVersion ? "neutral" : state.syncedVersion === version ? "ready" : "blocked";
  // Term, language, reading, IPA, remove: one grid for the header and every row.
  const columns = "sm:grid-cols-[minmax(0,1.2fr)_6.5rem_minmax(0,1fr)_minmax(0,1fr)_2rem]";

  return (
    <div data-testid="pronunciation">
      <Disclosure
        title={t(seriesId ? "rc3_lexicon_title_series" : "rc3_lexicon_title")}
        icon={Languages}
        aside={
          <StatusPill tone={statusTone} testId="lexicon-status">
            {status}
          </StatusPill>
        }
        bodyClassName="space-y-5 p-5"
      >
        {/* Whole-lexicon actions: they work on what is saved, so they wait while edits are unsaved. */}
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            data-testid="lexicon-seed"
            disabled={locked || dirty}
            loading={busy === "lexiconSeed"}
            onClick={() => void run("lexiconSeed")}
          >
            {busy !== "lexiconSeed" && <BookA aria-hidden />}
            {t("rc3_lexicon_seed")}
          </Button>
          <Button
            variant="secondary"
            size="sm"
            data-testid="lexicon-sync"
            disabled={locked || dirty || version === 0}
            loading={busy === "lexiconSync"}
            onClick={() => void run("lexiconSync")}
          >
            {busy !== "lexiconSync" && <RefreshCw aria-hidden />}
            {t("rc3_lexicon_sync")}
          </Button>
        </div>
        <p className="text-[12px] leading-snug text-ink-subtle">{t("rc3_lexicon_note")}</p>

        <div className="space-y-2">
          {terms.length === 0 ? (
            <p className="rounded-xl border border-dashed border-line-strong px-3.5 py-3 text-small text-ink-muted">{t("rc3_lexicon_empty")}</p>
          ) : (
            <div className="-mx-2">
              <div
                aria-hidden
                className={cn(
                  "hidden gap-2 px-3 pb-1 text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle sm:grid",
                  columns
                )}
              >
                <span>{t("rc3_lexicon_term")}</span>
                <span>{t("rc3_voice_trait_language")}</span>
                <span>{t("rc3_lexicon_alias")}</span>
                <span>{t("rc3_lexicon_ipa")}</span>
                <span />
              </div>
              <ul className="space-y-1">
                {terms.map((term, i) => (
                  <li
                    key={`${term.term}-${i}`}
                    data-testid={`lexicon-term-${i}`}
                    className={cn(
                      "grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)] items-center gap-2 rounded-xl px-3 py-2.5 transition-colors duration-200 hover:bg-white/[0.03]",
                      columns
                    )}
                  >
                    <Input
                      aria-label={t("rc3_lexicon_term")}
                      placeholder={t("rc3_lexicon_term")}
                      className="h-9 rounded-lg px-3 text-small"
                      value={term.term}
                      disabled={locked}
                      onChange={(e) => update(i, { term: e.target.value })}
                    />
                    <NativeSelect
                      size="sm"
                      aria-label={t("rc3_voice_trait_language")}
                      wrapperClassName="w-full"
                      value={term.lang}
                      disabled={locked}
                      onChange={(e) => update(i, { lang: e.target.value })}
                    >
                      {LANGUAGES.map((lang) => (
                        <option key={lang} value={lang}>
                          {/* Step 3 raw-ID follow-up (I4): the language by name; the value is unchanged. */}
                          {step3LanguageName(t, lang)}
                        </option>
                      ))}
                    </NativeSelect>
                    <Input
                      aria-label={t("rc3_lexicon_alias")}
                      placeholder={t("rc3_lexicon_alias")}
                      data-testid={`lexicon-alias-${i}`}
                      className="h-9 rounded-lg px-3 text-small"
                      value={term.alias ?? ""}
                      disabled={locked}
                      onChange={(e) => update(i, { alias: e.target.value || null })}
                    />
                    <Input
                      aria-label={t("rc3_lexicon_ipa")}
                      placeholder={t("rc3_lexicon_ipa")}
                      className="h-9 rounded-lg px-3 font-mono text-small"
                      value={term.ipa ?? ""}
                      disabled={locked}
                      onChange={(e) => update(i, { ipa: e.target.value || null })}
                    />
                    <IconButton
                      label={t("rc3_lexicon_remove")}
                      size="icon-sm"
                      data-testid={`lexicon-remove-${i}`}
                      className="col-span-2 justify-self-end hover:text-status-failed sm:col-span-1"
                      disabled={locked}
                      onClick={() => {
                        setTerms(terms.filter((_, j) => j !== i));
                        setDirty(true);
                      }}
                    >
                      <Trash2 aria-hidden />
                    </IconButton>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <Button
            variant="ghost"
            size="sm"
            className="-ml-2 text-brand-strong"
            data-testid="lexicon-add"
            disabled={locked}
            onClick={() => {
              setTerms([...terms, { term: "", lang: "ko", alias: null, ipa: null, source: "pd" }]);
              setDirty(true);
            }}
          >
            {t("rc3_lexicon_add")}
          </Button>
        </div>

        {error && (
          <p role="alert" className="text-small text-status-failed">
            {error}
          </p>
        )}

        <FormActions status={dirty ? <UnsavedNote>{t("studio_form_unsaved")}</UnsavedNote> : null}>
          <Button
            size="sm"
            data-testid="lexicon-save"
            disabled={locked || !dirty}
            loading={busy === "lexiconTerms"}
            onClick={() => void run("lexiconTerms", { terms })}
          >
            {t("rc3_lexicon_save")}
          </Button>
        </FormActions>
      </Disclosure>
    </div>
  );
}
