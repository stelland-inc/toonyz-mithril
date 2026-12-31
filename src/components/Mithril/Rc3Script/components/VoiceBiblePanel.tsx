"use client";

import { useEffect, useState } from "react";
import { AudioLines, Check, History, Mic, SlidersHorizontal, Sparkles, Wand2 } from "lucide-react";
import { Button, Field, Input, NativeSelect, Textarea } from "@/ui";
import { Disclosure, FieldGroup, FormActions, StatusPill, UnsavedNote } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { TTS_VOICES, retiredVoiceName } from "@/utils/voiceAssignment";
import {
  callVoiceBible,
  isRc3VoiceDesignEnabled,
  isRc3VoiceLanguageEnabled,
  VoiceBibleError,
  type VoiceBibleAction,
  type VoiceBibleBody,
} from "@/lib/rc3/rc3VoiceBible";
import { subscribeToRc3VoiceBible, type Rc3VoiceProfile } from "../../services/firestore/rc3VoiceBible";
import { VOICE_GROUP_KEYS, groupVoiceProfiles, mayNotFitAge, stageKey, usesRetiredVoice, type VoiceGroup } from "@/lib/rc3/voiceStages";
import { step3LanguageName } from "../utils/step3Names";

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

export type Run = (busyKey: string, action: VoiceBibleAction, body: Omit<VoiceBibleBody, "projectId">) => Promise<void>;

/**
 * The Voice Bible's actions with their busy, error and notice state. VC: the series panel and each
 * character card's voice (CharacterVoice) run their own.
 */
export function useVoiceBibleActions(projectId: string) {
  const { t } = useLanguage();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const explain = (err: unknown): string => {
    if (err instanceof VoiceBibleError && err.code === "shared_voice") return t("rc3_voice_bible_shared_voice");
    if (err instanceof VoiceBibleError && err.code === "description_length") return t("rc3_voice_bible_describe_more");
    if (err instanceof VoiceBibleError && err.code === "retired_voice") return t("rc3_voice_retired_note");
    if (err instanceof VoiceBibleError && err.code === "child_needs_designed_voice") return t("rc3_voice_bible_child_voice");
    if (err instanceof VoiceBibleError && err.code === "design_blocked") return t("rc3_voice_bible_design_blocked");
    if (err instanceof VoiceBibleError && err.code === "voice_limit") return t("rc3_voice_bible_voice_limit");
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

  return { run, busy, error, notice };
}

/**
 * Audio V1 (intent rc3-voices-have-no-identity): one versioned voice profile per character, for
 * the whole series. Replaces the batch 11 cast panel when the Voice Bible gate is on. The PD seeds
 * drafts for every character, picks or designs a voice, describes it, and approves it.
 *
 * VC (P-3): in the Character step this is the "Series voices" section. It takes the step's
 * `profiles` (no second listener) and leaves out the `hidden` ones, which their character cards show;
 * the counts still cover the whole series.
 */
export function VoiceBiblePanel({
  projectId,
  seriesId,
  approver,
  profiles: given,
  hidden,
  runId = null,
}: {
  projectId: string;
  seriesId: string | null;
  approver: { id: string; name: string } | null;
  profiles?: Rc3VoiceProfile[];
  hidden?: ReadonlySet<string>;
  /** CD-103: the run shown; the seed then also drafts the speakers its script adds to the glossary. */
  runId?: string | null;
}) {
  const { t } = useLanguage();
  const [own, setOwn] = useState<Rc3VoiceProfile[]>([]);
  const { run, busy, error, notice } = useVoiceBibleActions(projectId);

  useEffect(() => {
    if (given) return;
    setOwn([]);
    return subscribeToRc3VoiceBible(projectId, seriesId, setOwn);
  }, [projectId, seriesId, given]);

  const profiles = given ?? own;
  const onCards = hidden ? profiles.filter((p) => hidden.has(p.docId)).length : 0;
  const approved = profiles.filter((p) => p.status === "approved").length;

  return (
    <div data-testid="voice-bible">
      <Disclosure
        defaultOpen
        title={t(seriesId ? "rc3_voice_bible_title_series" : "rc3_voice_bible_title")}
        icon={AudioLines}
        aside={
          <StatusPill
            tone={profiles.length > 0 && approved === profiles.length ? "ready" : "neutral"}
            testId="voice-bible-counts"
          >
            {interpolate(t("rc3_voice_bible_counts"), { approved, total: profiles.length })}
          </StatusPill>
        }
        bodyClassName="space-y-5 p-5"
      >
        <div className="flex flex-wrap items-center gap-3">
          <Button
            variant="secondary"
            size="sm"
            data-testid="voice-bible-seed"
            disabled={!approver || busy !== null}
            loading={busy === "seed"}
            onClick={() => void run("seed", "seed", runId ? { runId } : {})}
          >
            {busy !== "seed" && <Sparkles aria-hidden />}
            {t("rc3_voice_bible_seed")}
          </Button>
          {notice && <p className="text-small text-status-completed">{notice}</p>}
        </div>
        <p className="text-[12px] leading-snug text-ink-subtle">{t("rc3_voice_bible_note")}</p>
        {onCards > 0 && (
          <p className="text-[12px] leading-snug text-ink-muted" data-testid="voice-bible-on-cards">
            {t("rc3_voice_cards_note")}
          </p>
        )}
        {profiles.length === 0 ? (
          <p className="rounded-xl border border-dashed border-line-strong px-3.5 py-3 text-small text-ink-muted">
            {t("rc3_voice_bible_empty")}
          </p>
        ) : (
          onCards < profiles.length && (
            <VoiceBibleList profiles={profiles} hidden={hidden} locked={!approver || busy !== null} run={run} />
          )
        )}
        {error && (
          <p role="alert" className="text-small text-status-failed">
            {error}
          </p>
        )}
      </Disclosure>
    </div>
  );
}

/**
 * The profiles, one entry per character: a single profile as before, or a card per age (VS-1).
 * VC P-3: `hidden` rows (shown on their character cards) are left out; a staged character keeps its
 * card here while any of its rows is not hidden, so its "Age unknown" row stays labelled.
 */
export function VoiceBibleList({
  profiles,
  locked,
  run,
  hidden,
}: {
  profiles: Rc3VoiceProfile[];
  locked: boolean;
  run: Run;
  hidden?: ReadonlySet<string>;
}) {
  const shown = (p: Rc3VoiceProfile) => !hidden?.has(p.docId);
  return (
    <ul className="space-y-3">
      {groupVoiceProfiles(profiles).map((group) => {
        if (group.stages.length === 0 && group.unstaged) {
          return shown(group.unstaged) ? (
            <ProfileRow
              key={group.unstaged.docId}
              profile={group.unstaged}
              locked={locked}
              run={run}
              ageMark={mayNotFitAge(group.unstaged)}
            />
          ) : null;
        }
        const rows = [...group.stages, ...(group.unstaged ? [group.unstaged] : [])];
        return rows.some(shown) ? (
          <StagedCharacter key={group.base} group={group} locked={locked} run={run} hidden={hidden} />
        ) : null;
      })}
    </ul>
  );
}

/**
 * VS-1: a character with a voice per life stage. One card, a row per stage (youngest first), each
 * with its own status, voice, approval and details; the variants of unknown age last (VS-4).
 */
function StagedCharacter({
  group,
  locked,
  run,
  hidden,
}: {
  group: VoiceGroup;
  locked: boolean;
  run: Run;
  hidden?: ReadonlySet<string>;
}) {
  const { t } = useLanguage();
  const rows = [...group.stages, ...(group.unstaged ? [group.unstaged] : [])];
  const approved = rows.filter((p) => p.status === "approved").length;
  const stages = group.stages.filter((p) => !hidden?.has(p.docId));
  const unstaged = group.unstaged && !hidden?.has(group.unstaged.docId) ? group.unstaged : null;
  return (
    <li className="space-y-3 rounded-2xl border border-line bg-white/[0.02] p-4" data-testid={`voice-character-${group.base}`}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <span className="flex min-w-[8rem] flex-1 items-center gap-2.5">
          <span aria-hidden className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-brand/15 text-brand-strong [&_svg]:size-4">
            <Mic />
          </span>
          <span className="truncate text-small font-semibold text-ink">{group.name}</span>
        </span>
        <StatusPill tone={approved === rows.length ? "ready" : "neutral"} testId={`voice-character-counts-${group.base}`}>
          {interpolate(t("rc3_voice_bible_counts"), { approved, total: rows.length })}
        </StatusPill>
      </div>
      <p className="text-[12px] leading-snug text-ink-subtle">{t("rc3_voice_stage_note")}</p>
      <ul className="space-y-3">
        {stages.map((profile) => (
          <ProfileRow
            key={profile.docId}
            profile={profile}
            locked={locked}
            run={run}
            stageLabel={t(stageKey(profile.stage))}
            ageMark={mayNotFitAge(profile)}
          />
        ))}
        {unstaged && (
          <ProfileRow
            key={unstaged.docId}
            profile={unstaged}
            locked={locked}
            run={run}
            stageLabel={t("rc3_voice_stage_unknown")}
            unknownIds={group.unknownIds}
          />
        )}
      </ul>
    </li>
  );
}

/** Form-control sizes for the dense traits form. */
const inputDense = "h-10 px-3.5 text-small";
const selectDense = "h-10 text-small";

export function ProfileRow({
  profile,
  locked,
  run,
  stageLabel,
  ageMark = false,
  unknownIds,
  name,
}: {
  profile: Rc3VoiceProfile;
  locked: boolean;
  run: Run;
  /** VS-1: inside a staged character's card, the row is named by its age, not the character. */
  stageLabel?: string;
  /**
   * Step 3 raw-ID follow-up (I1): on a character card, the card's own name from the page, in place of the stored
   * `displayName` (which can be a raw ID). Absent (the series section): `displayName`, as before.
   */
  name?: string;
  /** VS-9: a young stage still on its seeded pool voice. */
  ageMark?: boolean;
  /** VS-4: the variant ids this unknown-age row still speaks for (folded technical detail). */
  unknownIds?: string[];
}) {
  const { t } = useLanguage();
  const key = profile.characterKey;
  // CD-103 fix pass (CD103R-Low-7): a draft with no name is "an unnamed person", never its script ID.
  const shownName = name ?? (profile.displayName || t("rc3_s3rec_unnamed"));
  const rowName = stageLabel ?? shownName;
  const gender = profile.traits?.genderPresentation;
  const voices = TTS_VOICES.filter((v) => !gender || !v.gender || v.gender === gender);
  const voiceId = profile.voice?.providerVoiceId ?? "";
  const known = voices.some((v) => v.id === voiceId);
  const retired = usesRetiredVoice(profile);
  /** A voice not in the list: an old one by its name, any other by a word. */
  const unlisted = (id: string) => {
    const name = retiredVoiceName(id);
    return name ? interpolate(t("rc3_voice_retired_option"), { name }) : t("rc3_voice_unlisted");
  };
  const isApproved = profile.status === "approved";
  const savedExpressiveness = (EXPRESSIVENESS.find((e) => e.value === profile.voice?.expressiveness)?.value ??
    "natural") as Expressiveness;
  const [traits, setTraits] = useState<Record<string, string>>(profile.traits ?? {});
  const [primary, setPrimary] = useState<string>(profile.languages?.primary ?? "ko");
  const [expressiveness, setExpressiveness] = useState<Expressiveness>(savedExpressiveness);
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

  // What the traits form holds that the saved profile does not (an emptied field counts as unset).
  const savedTraits = profile.traits ?? {};
  const traitsDirty =
    Array.from(new Set([...Object.keys(traits), ...Object.keys(savedTraits)])).some(
      (field) => (traits[field] ?? "") !== (savedTraits[field] ?? "")
    ) ||
    primary !== mainLanguage ||
    expressiveness !== savedExpressiveness;

  return (
    <li className="space-y-3 rounded-2xl border border-line bg-white/[0.02] p-4" data-testid={`voice-profile-${key}`}>
      {/* The voice itself: picked here, approved here. */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <span className="flex min-w-[8rem] flex-1 items-center gap-2.5">
          <span aria-hidden className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-brand/15 text-brand-strong [&_svg]:size-4">
            <Mic />
          </span>
          <span className="truncate text-small font-semibold text-ink" data-testid={`voice-row-name-${key}`}>
            {rowName}
          </span>
        </span>
        <StatusPill tone={isApproved ? "ready" : "blocked"} testId={`voice-status-${key}`}>
          {interpolate(t(isApproved ? "rc3_voice_bible_approved" : "rc3_voice_bible_draft"), {
            version: profile.version,
          })}
        </StatusPill>
        <NativeSelect
          size="sm"
          aria-label={stageLabel ? `${shownName} · ${stageLabel}` : shownName}
          data-testid={`voice-select-${key}`}
          wrapperClassName="w-full sm:w-52"
          value={voiceId}
          disabled={locked}
          onChange={(e) => void run(profile.docId, "voice", { docId: profile.docId, voiceId: e.target.value })}
        >
          {!known && (
            <option value={voiceId}>
              {/* Step 3 raw-ID follow-up (I2): a voice not in the list by a word, never its ID; its value is unchanged. */}
              {profile.voice?.origin === "designed" ? t("rc3_voice_bible_designed_voice") : voiceId ? unlisted(voiceId) : "-"}
            </option>
          )}
          {voices.map((v) => (
            <option key={v.id} value={v.id}>
              {v.name}{v.group ? ` · ${t(VOICE_GROUP_KEYS[v.group])}` : ""}
            </option>
          ))}
        </NativeSelect>
        {isApproved ? (
          profile.approvedBy && (
            <span className="text-[12px] text-ink-subtle">
              {interpolate(t("rc3_voice_bible_approved_by"), { name: profile.approvedBy })}
            </span>
          )
        ) : (
          <Button
            variant="secondary"
            size="sm"
            data-testid={`voice-approve-${key}`}
            disabled={locked || !voiceId || retired}
            onClick={() => void run(profile.docId, "approve", { docId: profile.docId })}
          >
            <Check aria-hidden />
            {t("rc3_voice_bible_approve")}
          </Button>
        )}
      </div>

      {retired && (
        <p className="text-[12px] leading-snug text-status-draft" data-testid={`voice-retired-${key}`}>
          {t("rc3_voice_retired_note")}
        </p>
      )}
      {ageMark && (
        <p className="text-[12px] leading-snug text-status-draft" data-testid={`voice-age-mark-${key}`}>
          {t("rc3_voice_stage_fit")}
        </p>
      )}
      {(profile.mayBeSameAs?.length ?? 0) > 0 && (
        // CD-103 second fix pass: a draft for a person only the script names, who may be someone the story already has.
        <p className="text-[12px] leading-snug text-status-draft" data-testid={`voice-same-as-${key}`}>
          {interpolate(t("rc3_voice_same_as"), { names: (profile.mayBeSameAs ?? []).join(", ") })}
        </p>
      )}
      {unknownIds && unknownIds.length > 0 && (
        // VS-4: which variants still speak with this voice; ids are technical, so they fold.
        <Disclosure variant="inline" title={t("rc3_state_review_details")} bodyClassName="p-3">
          <p className="font-label text-[12px] text-ink-muted" data-testid={`voice-unknown-ids-${key}`}>
            {unknownIds.join(" · ")}
          </p>
        </Disclosure>
      )}

      <Disclosure variant="inline" title={t("rc3_voice_bible_details")} icon={SlidersHorizontal} bodyClassName="space-y-6 p-4">
        {/* The traits: their own form, saved with the bar at its end. */}
        <div className="space-y-4">
          <div className="grid gap-4 md:grid-cols-2">
            {TRAIT_FIELDS.map((field) => (
              <Field key={field.key} label={t(field.label)}>
                <Input
                  data-testid={`voice-trait-${key}-${field.key}`}
                  className={inputDense}
                  value={traits[field.key] ?? ""}
                  disabled={locked}
                  onChange={(e) => setTraits({ ...traits, [field.key]: e.target.value })}
                />
              </Field>
            ))}
            <Field label={t("rc3_voice_trait_language")}>
              <NativeSelect
                data-testid={`voice-language-${key}`}
                wrapperClassName="w-full"
                className={selectDense}
                value={primary}
                disabled={locked}
                onChange={(e) => setPrimary(e.target.value)}
              >
                {LANGUAGES.map((lang) => (
                  <option key={lang} value={lang}>
                    {step3LanguageName(t, lang)}
                  </option>
                ))}
              </NativeSelect>
            </Field>
            <Field label={t("rc3_voice_expressiveness")}>
              <NativeSelect
                data-testid={`voice-expressiveness-${key}`}
                wrapperClassName="w-full"
                className={selectDense}
                value={expressiveness}
                disabled={locked}
                onChange={(e) => setExpressiveness(e.target.value as Expressiveness)}
              >
                {EXPRESSIVENESS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {t(option.label)}
                  </option>
                ))}
              </NativeSelect>
            </Field>
            <Field label={t("rc3_voice_trait_description")} className="md:col-span-2">
              <Textarea
                autoGrow
                maxRows={8}
                data-testid={`voice-trait-${key}-description`}
                className="px-3.5 py-2.5 text-small"
                rows={2}
                value={traits.description ?? ""}
                disabled={locked}
                onChange={(e) => setTraits({ ...traits, description: e.target.value })}
              />
            </Field>
          </div>
          <FormActions status={traitsDirty ? <UnsavedNote>{t("studio_form_unsaved")}</UnsavedNote> : null}>
            <Button
              size="sm"
              data-testid={`voice-traits-save-${key}`}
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
            </Button>
          </FormActions>
        </div>

        {(profile.references ?? []).length > 0 && (
          <FieldGroup title={t("rc3_voice_bible_references")}>
            <ul className="-mx-2 space-y-1">
              {(profile.references ?? []).map((ref, i) => (
                <li
                  key={ref.assetKey ?? i}
                  className="flex flex-wrap items-center gap-3 rounded-xl px-3 py-2.5 transition-colors duration-200 hover:bg-white/[0.03]"
                >
                  {ref.url && <audio controls preload="none" src={ref.url} className="h-8 max-w-full" />}
                  {/* Step 3 raw-ID follow-up (I4): the language by name; the only delivery, "neutral", is not shown. */}
                  <span className="text-[12px] text-ink-muted">
                    {[ref.lang ? step3LanguageName(t, ref.lang) : "", ref.delivery === "neutral" ? "" : ref.delivery]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                  {languages && ref.assetKey && !ref.approvedBy && (
                    <Button
                      variant="secondary"
                      size="sm"
                      className="ml-auto"
                      data-testid={`voice-reference-approve-${ref.assetKey}`}
                      disabled={locked}
                      onClick={() =>
                        void run(profile.docId, "referenceApprove", { docId: profile.docId, assetKey: ref.assetKey ?? "" })
                      }
                    >
                      <Check aria-hidden />
                      {t("rc3_voice_bible_approve")}
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          </FieldGroup>
        )}

        {languages && (
          <div className="space-y-4" data-testid={`voice-languages-${key}`}>
            {otherLanguages.length > 0 && (
              <div className="grid gap-4 md:grid-cols-2">
                {otherLanguages.map((lang) => {
                  const own = profile.languageVoices?.[lang]?.voiceId ?? "";
                  return (
                    <Field key={lang} label={interpolate(t("rc3_voice_bible_language_voice"), { lang: step3LanguageName(t, lang) })}>
                      <NativeSelect
                        data-testid={`voice-language-voice-${key}-${lang}`}
                        wrapperClassName="w-full"
                        className={selectDense}
                        value={own || voiceId}
                        disabled={locked || !voiceId}
                        onChange={(e) =>
                          void run(profile.docId, "voice", { docId: profile.docId, voiceId: e.target.value, lang })
                        }
                      >
                        <option value={voiceId}>{t("rc3_voice_bible_main_voice")}</option>
                        {own && !voices.some((v) => v.id === own) && <option value={own}>{unlisted(own)}</option>}
                        {voices
                          .filter((v) => v.id !== voiceId)
                          .map((v) => (
                            <option key={v.id} value={v.id}>
                              {v.name}{v.group ? ` · ${t(VOICE_GROUP_KEYS[v.group])}` : ""}
                            </option>
                          ))}
                      </NativeSelect>
                    </Field>
                  );
                })}
              </div>
            )}
            {/* One reference line: its own small form, the button beside it. */}
            <div className="flex flex-wrap items-center gap-2">
              <NativeSelect
                size="sm"
                aria-label={t("rc3_voice_trait_language")}
                data-testid={`voice-sample-lang-${key}`}
                value={sampleLang}
                disabled={locked}
                onChange={(e) => setSampleLang(e.target.value)}
              >
                {[mainLanguage, ...otherLanguages].map((lang) => (
                  <option key={lang} value={lang}>
                    {step3LanguageName(t, lang)}
                  </option>
                ))}
              </NativeSelect>
              <Input
                data-testid={`voice-sample-text-${key}`}
                wrapperClassName="min-w-[12rem] flex-1"
                className="h-9 rounded-lg px-3 text-small"
                placeholder={t("rc3_voice_bible_sample_text")}
                value={sampleText}
                disabled={locked}
                onChange={(e) => setSampleText(e.target.value)}
              />
              <Button
                variant="secondary"
                size="sm"
                data-testid={`voice-sample-make-${key}`}
                disabled={locked || !voiceId || sampleText.trim().length < 10}
                onClick={() =>
                  void run(profile.docId, "reference", { docId: profile.docId, lang: sampleLang, text: sampleText })
                }
              >
                <AudioLines aria-hidden />
                {t("rc3_voice_bible_sample_make")}
              </Button>
            </div>
          </div>
        )}

        {design && (
          <div data-testid={`voice-design-${key}`}>
            <FieldGroup title={t("rc3_voice_bible_design")}>
              <div className="space-y-2">
                <Textarea
                  autoGrow
                  maxRows={8}
                  aria-label={t("rc3_voice_bible_design")}
                  data-testid={`voice-design-text-${key}`}
                  className="px-3.5 py-2.5 text-small"
                  rows={2}
                  placeholder={t("rc3_voice_bible_design_text")}
                  value={previewText}
                  disabled={locked}
                  onChange={(e) => setPreviewText(e.target.value)}
                />
                <Button
                  variant="secondary"
                  size="sm"
                  data-testid={`voice-design-run-${key}`}
                  disabled={locked}
                  onClick={() => void run(profile.docId, "design", { docId: profile.docId, previewText })}
                >
                  <Wand2 aria-hidden />
                  {t("rc3_voice_bible_design_run")}
                </Button>
              </div>
              {(profile.designPreviews ?? []).length > 0 && (
                <ul className="-mx-2 space-y-1">
                  {(profile.designPreviews ?? []).map((preview, i) => (
                    <li
                      key={preview.generatedVoiceId}
                      className="flex flex-wrap items-center gap-3 rounded-xl px-3 py-2.5 transition-colors duration-200 hover:bg-white/[0.03]"
                    >
                      <span className="flex size-6 items-center justify-center rounded-full bg-white/[0.05] font-label text-[11px] tabular-nums text-ink-muted">
                        {i + 1}
                      </span>
                      <audio controls preload="none" src={preview.url} className="h-8 max-w-full" />
                      <Button
                        variant="secondary"
                        size="sm"
                        className="ml-auto"
                        data-testid={`voice-design-pick-${preview.generatedVoiceId}`}
                        disabled={locked}
                        onClick={() =>
                          void run(profile.docId, "pick", { docId: profile.docId, generatedVoiceId: preview.generatedVoiceId })
                        }
                      >
                        <Check aria-hidden />
                        {t("rc3_voice_bible_design_pick")}
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
            </FieldGroup>
          </div>
        )}

        {(profile.history ?? []).length > 0 && (
          <ol className="space-y-1.5 border-t border-line pt-4 text-[12px] text-ink-subtle" data-testid={`voice-history-${key}`}>
            {[...(profile.history ?? [])].reverse().map((entry) => (
              <li key={entry.version} className="flex items-start gap-2">
                <History aria-hidden className="mt-0.5 size-3.5 shrink-0" />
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
      </Disclosure>
    </li>
  );
}
