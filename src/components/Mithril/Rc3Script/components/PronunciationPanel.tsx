"use client";

import { useEffect, useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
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

  return (
    <details className="rounded-lg border border-gray-200 p-4 dark:border-gray-700" data-testid="pronunciation">
      <summary className="cursor-pointer text-sm font-bold text-gray-700 dark:text-gray-300">
        {t(seriesId ? "rc3_lexicon_title_series" : "rc3_lexicon_title")}
      </summary>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
        <button
          type="button"
          data-testid="lexicon-seed"
          className="rounded border border-gray-300 px-2 py-1 disabled:opacity-50 dark:border-gray-600"
          disabled={locked || dirty}
          onClick={() => void run("lexiconSeed")}
        >
          {t("rc3_lexicon_seed")}
        </button>
        <button
          type="button"
          data-testid="lexicon-save"
          className="rounded bg-blue-600 px-2 py-1 text-white disabled:opacity-50"
          disabled={locked || !dirty}
          onClick={() => void run("lexiconTerms", { terms })}
        >
          {t("rc3_lexicon_save")}
        </button>
        <button
          type="button"
          data-testid="lexicon-sync"
          className="rounded border border-gray-300 px-2 py-1 disabled:opacity-50 dark:border-gray-600"
          disabled={locked || dirty || version === 0}
          onClick={() => void run("lexiconSync")}
        >
          {t("rc3_lexicon_sync")}
        </button>
        <span className="text-xs text-gray-500 dark:text-gray-400" data-testid="lexicon-status">
          {status}
        </span>
      </div>
      {terms.length === 0 ? (
        <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">{t("rc3_lexicon_empty")}</p>
      ) : (
        <table className="mt-2 w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-gray-500 dark:text-gray-400">
              <th className="pr-2">{t("rc3_lexicon_term")}</th>
              <th className="pr-2">{t("rc3_voice_trait_language")}</th>
              <th className="pr-2">{t("rc3_lexicon_alias")}</th>
              <th className="pr-2">{t("rc3_lexicon_ipa")}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {terms.map((term, i) => (
              <tr key={`${term.term}-${i}`} data-testid={`lexicon-term-${i}`}>
                <td className="pr-2">
                  <input
                    aria-label={t("rc3_lexicon_term")}
                    className="w-full rounded border border-gray-300 bg-white px-1 py-0.5 dark:border-gray-600 dark:bg-gray-900"
                    value={term.term}
                    disabled={locked}
                    onChange={(e) => update(i, { term: e.target.value })}
                  />
                </td>
                <td className="pr-2">
                  <select
                    aria-label={t("rc3_voice_trait_language")}
                    className="rounded border border-gray-300 bg-white px-1 py-0.5 dark:border-gray-600 dark:bg-gray-900"
                    value={term.lang}
                    disabled={locked}
                    onChange={(e) => update(i, { lang: e.target.value })}
                  >
                    {LANGUAGES.map((lang) => (
                      <option key={lang} value={lang}>
                        {lang}
                      </option>
                    ))}
                  </select>
                </td>
                <td className="pr-2">
                  <input
                    aria-label={t("rc3_lexicon_alias")}
                    data-testid={`lexicon-alias-${i}`}
                    className="w-full rounded border border-gray-300 bg-white px-1 py-0.5 dark:border-gray-600 dark:bg-gray-900"
                    value={term.alias ?? ""}
                    disabled={locked}
                    onChange={(e) => update(i, { alias: e.target.value || null })}
                  />
                </td>
                <td className="pr-2">
                  <input
                    aria-label={t("rc3_lexicon_ipa")}
                    className="w-full rounded border border-gray-300 bg-white px-1 py-0.5 font-mono dark:border-gray-600 dark:bg-gray-900"
                    value={term.ipa ?? ""}
                    disabled={locked}
                    onChange={(e) => update(i, { ipa: e.target.value || null })}
                  />
                </td>
                <td>
                  <button
                    type="button"
                    aria-label={t("rc3_lexicon_remove")}
                    data-testid={`lexicon-remove-${i}`}
                    className="text-xs text-gray-500 hover:text-red-600 disabled:opacity-50"
                    disabled={locked}
                    onClick={() => {
                      setTerms(terms.filter((_, j) => j !== i));
                      setDirty(true);
                    }}
                  >
                    ×
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <button
        type="button"
        data-testid="lexicon-add"
        className="mt-2 text-xs text-blue-600 disabled:opacity-50 dark:text-blue-400"
        disabled={locked}
        onClick={() => {
          setTerms([...terms, { term: "", lang: "ko", alias: null, ipa: null, source: "pd" }]);
          setDirty(true);
        }}
      >
        {t("rc3_lexicon_add")}
      </button>
      <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">{t("rc3_lexicon_note")}</p>
      {error && (
        <p role="alert" className="mt-1 text-xs text-red-600 dark:text-red-400">
          {error}
        </p>
      )}
    </details>
  );
}
