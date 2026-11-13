"use client";

import { useEffect, useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { TTS_VOICES } from "@/utils/voiceAssignment";
import {
  callVoiceBible,
  isRc3VoiceDesignEnabled,
  isRc3VoiceLanguageEnabled,
  VoiceBibleError,
  type VoiceBibleAction,
  type VoiceBibleBody,
} from "@/lib/rc3/rc3VoiceBible";
import { subscribeToRc3VoiceBible, type Rc3VoiceProfile } from "../../services/firestore/rc3VoiceBible";

/** The traits the PD writes; they drive Voice Design and, later, the QA rubric. */
const TRAIT_FIELDS: { key: string; label: TranslationKey }[] = [
  { key: "genderPresentation", label: "rc3_voice_trait_gender" },
  { key: "vocalAge", label: "rc3_voice_trait_age" },
  { key: "pitch", label: "rc3_voice_trait_pitch" },
  { key: "timbre", label: "rc3_voice_trait_timbre" },
  { key: "pace", label: "rc3_voice_trait_pace" },
  { key: "accent", label: "rc3_voice_trait_accent" },
  { key: "style", label: "rc3_voice_trait_style" },
];
const LANGUAGES = ["ko", "en", "ja", "zh"] as const;
/** Audio V2: how far a line's delivery may move the voice (stability robust 1.0 / natural 0.5 / creative 0.0). */
const EXPRESSIVENESS = [
  { value: "robust", label: "rc3_voice_expressiveness_robust" },
  { value: "natural", label: "rc3_voice_expressiveness_natural" },
  { value: "creative", label: "rc3_voice_expressiveness_creative" },
] as const satisfies readonly { value: string; label: TranslationKey }[];
type Expressiveness = (typeof EXPRESSIVENESS)[number]["value"];

type Run = (busyKey: string, action: VoiceBibleAction, body: Omit<VoiceBibleBody, "projectId">) => Promise<void>;

/**
 * Audio V1 (intent rc3-voices-have-no-identity): one versioned voice profile per character, for
 * the whole series. Replaces the batch 11 cast panel when the Voice Bible gate is on. The PD seeds
 * drafts for every character, picks or designs a voice, describes it, and approves it.
 */
export function VoiceBiblePanel({
  projectId,
  seriesId,
  approver,
}: {
  projectId: string;
  seriesId: string | null;
  approver: { id: string; name: string } | null;
}) {
  const { t } = useLanguage();
  const [profiles, setProfiles] = useState<Rc3VoiceProfile[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    setProfiles([]);
    return subscribeToRc3VoiceBible(projectId, seriesId, setProfiles);
  }, [projectId, seriesId]);

  const explain = (err: unknown): string => {
    if (err instanceof VoiceBibleError && err.code === "shared_voice") return t("rc3_voice_bible_shared_voice");
    if (err instanceof VoiceBibleError && err.code === "description_length") return t("rc3_voice_bible_describe_more");
    return interpolate(t("rc3_voice_bible_failed"), { error: err instanceof Error ? err.message : String(err) });
  };

  const run: Run = async (busyKey, action, body) => {
    setBusy(busyKey);
    setError(null);
    setNotice(null);
    try {
      const out = await callVoiceBible<{ created?: string[] }>(action, { projectId, ...body });
      if (action === "seed") {
        setNotice(interpolate(t("rc3_voice_bible_seeded"), { count: out.created?.length ?? 0 }));
      }
    } catch (err) {
      console.error(`Voice Bible ${action} failed:`, err);
      setError(explain(err));
    } finally {
      setBusy(null);
    }
  };

  const approved = profiles.filter((p) => p.status === "approved").length;

  return (
    <details open className="rounded-lg border border-gray-200 p-4 dark:border-gray-700" data-testid="voice-bible">
      <summary className="cursor-pointer text-sm font-bold text-gray-700 dark:text-gray-300">
        {t(seriesId ? "rc3_voice_bible_title_series" : "rc3_voice_bible_title")}
      </summary>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
        <button
          type="button"
          data-testid="voice-bible-seed"
          className="rounded border border-gray-300 px-2 py-1 disabled:opacity-50 dark:border-gray-600"
          disabled={!approver || busy !== null}
          onClick={() => void run("seed", "seed", {})}
        >
          {t("rc3_voice_bible_seed")}
        </button>
        <span className="text-xs text-gray-500 dark:text-gray-400" data-testid="voice-bible-counts">
          {interpolate(t("rc3_voice_bible_counts"), { approved, total: profiles.length })}
        </span>
      </div>
      {notice && <p className="mt-1 text-xs text-green-700 dark:text-green-400">{notice}</p>}
      {profiles.length === 0 ? (
        <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">{t("rc3_voice_bible_empty")}</p>
      ) : (
        <ul className="mt-2 space-y-2 text-sm">
          {profiles.map((profile) => (
            <ProfileRow key={profile.docId} profile={profile} locked={!approver || busy !== null} run={run} />
          ))}
        </ul>
      )}
      <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">{t("rc3_voice_bible_note")}</p>
      {error && (
        <p role="alert" className="mt-1 text-xs text-red-600 dark:text-red-400">
          {error}
        </p>
      )}
    </details>
  );
}

function ProfileRow({ profile, locked, run }: { profile: Rc3VoiceProfile; locked: boolean; run: Run }) {
  const { t } = useLanguage();
  const key = profile.characterKey;
  const gender = profile.traits?.genderPresentation;
  const voices = TTS_VOICES.filter((v) => !gender || !v.gender || v.gender === gender);
  const voiceId = profile.voice?.providerVoiceId ?? "";
  const known = voices.some((v) => v.id === voiceId);
  const isApproved = profile.status === "approved";
  const [traits, setTraits] = useState<Record<string, string>>(profile.traits ?? {});
  const [primary, setPrimary] = useState<string>(profile.languages?.primary ?? "ko");
  const [expressiveness, setExpressiveness] = useState<Expressiveness>(
    (EXPRESSIVENESS.find((e) => e.value === profile.voice?.expressiveness)?.value ?? "natural") as Expressiveness
  );
  const [previewText, setPreviewText] = useState("");
  const design = isRc3VoiceDesignEnabled();
  // Audio V3: a voice and reference samples per language.
  const languages = isRc3VoiceLanguageEnabled();
  const mainLanguage = profile.languages?.primary ?? "ko";
  const otherLanguages = Array.from(
    new Set([
      ...(mainLanguage === "en" ? ["ko"] : ["en"]),
      ...(profile.languages?.secondary ?? []),
      ...Object.keys(profile.languageVoices ?? {}),
    ])
  ).filter((lang) => lang !== mainLanguage);
  const [sampleLang, setSampleLang] = useState<string>(mainLanguage);
  const [sampleText, setSampleText] = useState("");

  return (
    <li className="rounded border border-gray-100 p-2 dark:border-gray-800" data-testid={`voice-profile-${key}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="min-w-[8rem] font-medium text-gray-800 dark:text-gray-200">{profile.displayName}</span>
        <span
          className={
            isApproved
              ? "rounded bg-green-100 px-1.5 text-xs text-green-800 dark:bg-green-900/40 dark:text-green-300"
              : "rounded bg-amber-100 px-1.5 text-xs text-amber-800 dark:bg-amber-900/40 dark:text-amber-300"
          }
          data-testid={`voice-status-${key}`}
        >
          {interpolate(t(isApproved ? "rc3_voice_bible_approved" : "rc3_voice_bible_draft"), {
            version: profile.version,
          })}
        </span>
        <select
          aria-label={profile.displayName}
          data-testid={`voice-select-${key}`}
          className="rounded border border-gray-300 bg-white px-2 py-1 text-sm dark:border-gray-600 dark:bg-gray-900"
          value={voiceId}
          disabled={locked}
          onChange={(e) => void run(profile.docId, "voice", { docId: profile.docId, voiceId: e.target.value })}
        >
          {!known && (
            <option value={voiceId}>
              {profile.voice?.origin === "designed" ? t("rc3_voice_bible_designed_voice") : voiceId || "-"}
            </option>
          )}
          {voices.map((v) => (
            <option key={v.id} value={v.id}>
              {v.name}
            </option>
          ))}
        </select>
        {isApproved ? (
          profile.approvedBy && (
            <span className="text-xs text-gray-500 dark:text-gray-400">
              {interpolate(t("rc3_voice_bible_approved_by"), { name: profile.approvedBy })}
            </span>
          )
        ) : (
          <button
            type="button"
            data-testid={`voice-approve-${key}`}
            className="rounded bg-blue-600 px-2 py-1 text-xs text-white disabled:opacity-50"
            disabled={locked || !voiceId}
            onClick={() => void run(profile.docId, "approve", { docId: profile.docId })}
          >
            {t("rc3_voice_bible_approve")}
          </button>
        )}
      </div>

      <details className="mt-1">
        <summary className="cursor-pointer text-xs text-gray-600 dark:text-gray-400">
          {t("rc3_voice_bible_details")}
        </summary>
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          {TRAIT_FIELDS.map((field) => (
            <label key={field.key} className="flex flex-col text-xs text-gray-600 dark:text-gray-400">
              {t(field.label)}
              <input
                data-testid={`voice-trait-${key}-${field.key}`}
                className="mt-0.5 rounded border border-gray-300 bg-white px-2 py-1 text-sm dark:border-gray-600 dark:bg-gray-900"
                value={traits[field.key] ?? ""}
                disabled={locked}
                onChange={(e) => setTraits({ ...traits, [field.key]: e.target.value })}
              />
            </label>
          ))}
          <label className="flex flex-col text-xs text-gray-600 dark:text-gray-400">
            {t("rc3_voice_trait_language")}
            <select
              data-testid={`voice-language-${key}`}
              className="mt-0.5 rounded border border-gray-300 bg-white px-2 py-1 text-sm dark:border-gray-600 dark:bg-gray-900"
              value={primary}
              disabled={locked}
              onChange={(e) => setPrimary(e.target.value)}
            >
              {LANGUAGES.map((lang) => (
                <option key={lang} value={lang}>
                  {lang}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col text-xs text-gray-600 dark:text-gray-400">
            {t("rc3_voice_expressiveness")}
            <select
              data-testid={`voice-expressiveness-${key}`}
              className="mt-0.5 rounded border border-gray-300 bg-white px-2 py-1 text-sm dark:border-gray-600 dark:bg-gray-900"
              value={expressiveness}
              disabled={locked}
              onChange={(e) => setExpressiveness(e.target.value as Expressiveness)}
            >
              {EXPRESSIVENESS.map((option) => (
                <option key={option.value} value={option.value}>
                  {t(option.label)}
                </option>
              ))}
            </select>
          </label>
        </div>
        <label className="mt-2 flex flex-col text-xs text-gray-600 dark:text-gray-400">
          {t("rc3_voice_trait_description")}
          <textarea
            data-testid={`voice-trait-${key}-description`}
            className="mt-0.5 rounded border border-gray-300 bg-white px-2 py-1 text-sm dark:border-gray-600 dark:bg-gray-900"
            rows={2}
            value={traits.description ?? ""}
            disabled={locked}
            onChange={(e) => setTraits({ ...traits, description: e.target.value })}
          />
        </label>
        <button
          type="button"
          data-testid={`voice-traits-save-${key}`}
          className="mt-2 rounded border border-gray-300 px-2 py-1 text-xs disabled:opacity-50 dark:border-gray-600"
          disabled={locked}
          onClick={() =>
            void run(profile.docId, "traits", {
              docId: profile.docId,
              traits,
              languages: { primary, secondary: profile.languages?.secondary ?? [] },
              expressiveness,
            })
          }
        >
          {t("rc3_voice_bible_save_traits")}
        </button>

        {(profile.references ?? []).length > 0 && (
          <div className="mt-2">
            <p className="text-xs font-medium text-gray-600 dark:text-gray-400">{t("rc3_voice_bible_references")}</p>
            {(profile.references ?? []).map((ref, i) => (
              <div key={ref.assetKey ?? i} className="mt-1 flex items-center gap-2 text-xs">
                {ref.url && <audio controls preload="none" src={ref.url} className="h-8" />}
                <span className="text-gray-500 dark:text-gray-400">
                  {[ref.lang, ref.delivery].filter(Boolean).join(" · ")}
                </span>
                {languages && ref.assetKey && !ref.approvedBy && (
                  <button
                    type="button"
                    data-testid={`voice-reference-approve-${ref.assetKey}`}
                    className="rounded border border-gray-300 px-1.5 py-0.5 disabled:opacity-50 dark:border-gray-600"
                    disabled={locked}
                    onClick={() =>
                      void run(profile.docId, "referenceApprove", { docId: profile.docId, assetKey: ref.assetKey ?? "" })
                    }
                  >
                    {t("rc3_voice_bible_approve")}
                  </button>
                )}
              </div>
            ))}
          </div>
        )}

        {languages && (
          <div className="mt-2 space-y-1" data-testid={`voice-languages-${key}`}>
            {otherLanguages.map((lang) => {
              const own = profile.languageVoices?.[lang]?.voiceId ?? "";
              return (
                <label key={lang} className="flex items-center gap-2 text-xs text-gray-600 dark:text-gray-400">
                  {interpolate(t("rc3_voice_bible_language_voice"), { lang })}
                  <select
                    data-testid={`voice-language-voice-${key}-${lang}`}
                    className="rounded border border-gray-300 bg-white px-2 py-1 text-sm dark:border-gray-600 dark:bg-gray-900"
                    value={own || voiceId}
                    disabled={locked || !voiceId}
                    onChange={(e) =>
                      void run(profile.docId, "voice", { docId: profile.docId, voiceId: e.target.value, lang })
                    }
                  >
                    <option value={voiceId}>{t("rc3_voice_bible_main_voice")}</option>
                    {own && !voices.some((v) => v.id === own) && <option value={own}>{own}</option>}
                    {voices
                      .filter((v) => v.id !== voiceId)
                      .map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.name}
                        </option>
                      ))}
                  </select>
                </label>
              );
            })}
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <select
                aria-label={t("rc3_voice_trait_language")}
                data-testid={`voice-sample-lang-${key}`}
                className="rounded border border-gray-300 bg-white px-2 py-1 text-sm dark:border-gray-600 dark:bg-gray-900"
                value={sampleLang}
                disabled={locked}
                onChange={(e) => setSampleLang(e.target.value)}
              >
                {[mainLanguage, ...otherLanguages].map((lang) => (
                  <option key={lang} value={lang}>
                    {lang}
                  </option>
                ))}
              </select>
              <input
                data-testid={`voice-sample-text-${key}`}
                className="min-w-[12rem] flex-1 rounded border border-gray-300 bg-white px-2 py-1 text-sm dark:border-gray-600 dark:bg-gray-900"
                placeholder={t("rc3_voice_bible_sample_text")}
                value={sampleText}
                disabled={locked}
                onChange={(e) => setSampleText(e.target.value)}
              />
              <button
                type="button"
                data-testid={`voice-sample-make-${key}`}
                className="rounded border border-gray-300 px-2 py-1 disabled:opacity-50 dark:border-gray-600"
                disabled={locked || !voiceId || sampleText.trim().length < 10}
                onClick={() =>
                  void run(profile.docId, "reference", { docId: profile.docId, lang: sampleLang, text: sampleText })
                }
              >
                {t("rc3_voice_bible_sample_make")}
              </button>
            </div>
          </div>
        )}

        {design && (
          <div className="mt-2" data-testid={`voice-design-${key}`}>
            <p className="text-xs font-medium text-gray-600 dark:text-gray-400">{t("rc3_voice_bible_design")}</p>
            <textarea
              data-testid={`voice-design-text-${key}`}
              className="mt-0.5 w-full rounded border border-gray-300 bg-white px-2 py-1 text-sm dark:border-gray-600 dark:bg-gray-900"
              rows={2}
              placeholder={t("rc3_voice_bible_design_text")}
              value={previewText}
              disabled={locked}
              onChange={(e) => setPreviewText(e.target.value)}
            />
            <button
              type="button"
              data-testid={`voice-design-run-${key}`}
              className="mt-1 rounded border border-gray-300 px-2 py-1 text-xs disabled:opacity-50 dark:border-gray-600"
              disabled={locked}
              onClick={() => void run(profile.docId, "design", { docId: profile.docId, previewText })}
            >
              {t("rc3_voice_bible_design_run")}
            </button>
            {(profile.designPreviews ?? []).map((preview, i) => (
              <div key={preview.generatedVoiceId} className="mt-1 flex items-center gap-2 text-xs">
                <span className="text-gray-500 dark:text-gray-400">{i + 1}</span>
                <audio controls preload="none" src={preview.url} className="h-8" />
                <button
                  type="button"
                  data-testid={`voice-design-pick-${preview.generatedVoiceId}`}
                  className="rounded bg-blue-600 px-2 py-1 text-white disabled:opacity-50"
                  disabled={locked}
                  onClick={() =>
                    void run(profile.docId, "pick", { docId: profile.docId, generatedVoiceId: preview.generatedVoiceId })
                  }
                >
                  {t("rc3_voice_bible_design_pick")}
                </button>
              </div>
            ))}
          </div>
        )}

        {(profile.history ?? []).length > 0 && (
          <ol className="mt-2 space-y-0.5 text-xs text-gray-500 dark:text-gray-400" data-testid={`voice-history-${key}`}>
            {[...(profile.history ?? [])].reverse().map((entry) => (
              <li key={entry.version}>
                {interpolate(t("rc3_voice_bible_history_entry"), {
                  version: entry.version,
                  origin: entry.origin ?? "-",
                  change: entry.change ?? "-",
                  by: entry.by ?? "-",
                })}
              </li>
            ))}
          </ol>
        )}
      </details>
    </li>
  );
}
