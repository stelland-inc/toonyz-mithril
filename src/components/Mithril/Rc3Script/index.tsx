"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Check, History, Play, Save, ScrollText, Settings2, SlidersHorizontal } from "lucide-react";
import { Button, Checkbox, Field, Input, NativeSelect, Textarea, cn } from "@/ui";
import {
  Disclosure,
  Panel,
  StatusDot,
  WorkspaceTitle,
  WorkspaceToolbar,
} from "@/features/studio/Workspace";
import { useMithril } from "../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { useMithrilAuth } from "../auth/MithrilAuthContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import { approvalLabels, docVersions } from "./utils/revision";
import { getStorySplits, subscribeToStorySource } from "../services/firestore";
import { isRc3ScriptApproved, isRc3ScriptApprovedEarlier, markRc3ScriptApproved, subscribeToRc3Runs } from "../services/firestore/rc3Runs";
import type { ReadState } from "../services/firestore/liveList";
import { loadStoryParts } from "../loaders/storyParts";
import type { Rc3Run } from "../services/firestore/types";
import { useRc3Glossary } from "./hooks/useRc3Glossary";
import { useRc3ScriptOrchestrator } from "./hooks/useRc3ScriptOrchestrator";
import { RunDetail } from "./components/RunDetail";
import { ReadStateBox } from "./components/ReadStateBox";
import { Rc3StopJob } from "./components/Rc3StopJob";
import { saidNotNow } from "@/lib/credits/refusal";
import {
  applySavedBrief,
  applySetupToForm,
  briefStyle,
  buildBrief,
  clampTargetDuration,
  DEFAULT_BRIEF_FORM,
  durationSecondsFromSetting,
  formFromRunBrief,
  isRc3VoiceoverEnabled,
  readSavedBrief,
  runBriefPurpose,
  savedBriefDiffers,
  savedBriefOf,
  startingPurpose,
  submitRefusalKey,
  type BriefEdits,
  type Rc3BriefForm,
  type Rc3Purpose,
  RC3_MAX_TARGET_DURATION_SEC,
} from "./utils/brief";
import { runOutdatedReason, runSourceMatch } from "./utils/sourceVersion";
import { getProjectStylePrompt } from "../Studio/styleConfig";
import { projectOutputLanguage } from "@/lib/rc3/outputLanguage";
import { WORK_GENRES, toWorkGenreId } from "../config/workGenres";
import { getStageIdByKey } from "../config/projectTypes";
import { isRc3Enabled } from "@/lib/rc3/rc3Enabled";
import { formatRc3RunTag, rc3RunTags } from "./utils/runLabel";
import { isWritingRun, runDisplay } from "./utils/runDisplay";
import { briefOfRun, briefVersions, nextBriefLog, readBriefLog } from "./utils/briefHistory";
import { ScriptSettings } from "./components/ScriptSettings";
import { StoryQuestions } from "./components/StoryQuestions";
import { answerQuestion, openQuestions, type StoryQuestion } from "./utils/storyQuestions";
import { fetchDurationAdvice, type DurationAdviceView } from "./utils/durationAdvice";
import { useAutosave } from "../IdConverter/useAutosave";
import { SaveStatus } from "../IdConverter/StorySetupParts";
import { formatModelName } from "./utils/modelName";
import { useRc3ScriptModels } from "./hooks/useRc3ScriptModels";
import type { Rc3SavedBrief } from "../services/firestore/types";

type ProviderChoice = "" | "gemini" | "anthropic";

/** #1104: "v1 approved, edited since (now v3)", or the plain sentence when the log can't back the numbers. */
function approvedEarlierHint(run: Rc3Run, t: (key: TranslationKey) => string): string {
  const { approved, current } = approvalLabels(
    docVersions(run.views?.scriptDigest, run.edits),
    run.approval?.scriptDigest,
    run.approval?.approvedAt,
    false
  );
  return approved !== null && current !== null
    ? interpolate(t("rc3_version_list_approved_earlier"), { approved, current })
    : t("rc3_version_list_approved_earlier_plain");
}

/**
 * RC3 Script (#980): admin-only `visibility: 'tool'` stage. Runs RC3 prompts 01 (story
 * understanding) and 02 (adaptation script) on one source part, shows the checked result as
 * synopsis + screenplay, and lets the PD approve the script. Additive: nothing here reads or
 * writes Story Adaptation data.
 */
export default function Rc3Script({ nested = true }: { nested?: boolean } = {}) {
  const {
    storySplitter,
    isStageSkipped,
    rc3Selection,
    setRc3Selection,
    pipelineSettings,
    pipelineSettingsLoaded,
    setPipelineSettings,
    setCurrentStage,
    storySourceState,
    storySetupStatus,
    projectType,
  } = useMithril();
  const { currentProjectId, currentProject } = useProject();
  const projectStyle = getProjectStylePrompt(currentProject);
  const outputLanguage = projectOutputLanguage(currentProject);
  const glossary = useRc3Glossary(currentProjectId);
  const { user } = useMithrilAuth();
  // #991: the kill-switch gates every load and subscription, not just the render.
  const rc3Allowed = isRc3Enabled();
  const { t } = useLanguage();

  const [splitParts, setSplitParts] = useState<string[]>([]);
  // Starts from the part picked earlier in this project, so coming back to the step keeps it.
  const [partIndex, setPartIndex] = useState(rc3Selection.partIndex ?? 0);
  const [form, setForm] = useState<Rc3BriefForm>(DEFAULT_BRIEF_FORM);
  // A cleared Length field is held here and never becomes 1 second: the brief keeps its last length, the field says
  // a length is needed, and Write script waits until one is typed.
  const [lengthDraft, setLengthDraft] = useState<string | null>(null);
  // Story setup's video length and extra requests start the brief, so the choice made there is the
  // one the script is written for (they used to be ignored here: the brief always began at 60 s).
  // Audit F7: they keep following Story setup whenever it changes (it used to be once per visit, so a change made
  // just before Next could be missed), until the producer edits that field here; then the producer's value wins.
  const [briefFromSetup, setBriefFromSetup] = useState(false);
  const briefEditsRef = useRef<BriefEdits>({ length: false, conditions: false });
  // Narration changed here: the part's last run no longer fills them in (audit RC3-29).
  const briefOtherEditedRef = useRef(false);
  const setupDuration = pipelineSettings?.targetDuration;
  const setupInstruction = pipelineSettings?.customInstruction;
  useEffect(() => {
    if (!pipelineSettingsLoaded) return;
    const settings = { targetDuration: setupDuration, customInstruction: setupInstruction };
    // A functional update, so the purpose set below for the project type in the same commit is kept.
    setForm((current) => applySetupToForm(current, settings, briefEditsRef.current));
    setBriefFromSetup(!briefEditsRef.current.length && durationSecondsFromSetting(setupDuration) !== null);
  }, [pipelineSettingsLoaded, setupDuration, setupInstruction]);
  // Audit RC3-02: a trailer project writes a trailer. The project type loads after the page does, so the purpose
  // follows it until the user picks one.
  // Audit N1: the purpose is worked out from the project and the part's last run together (`startingPurpose`), each
  // time either arrives, so a trailer project stays a trailer whatever its earlier runs recorded, and in whichever order
  // the two load. The page no longer shows the purpose (owner request, Nov 2026): it is always this one.
  const [lastRunPurpose, setLastRunPurpose] = useState<Rc3Purpose | null>(null);
  useEffect(() => {
    const purpose = startingPurpose(projectType, lastRunPurpose);
    setForm((current) => (current.purpose === purpose ? current : { ...current, purpose }));
  }, [projectType, lastRunPurpose]);
  // [적용] (owner request, Nov 2026): the settings the producer applied for this project. Once saved they start the
  // brief and win over Story setup's length and requests (F7) and the part's last run (RC3-29), as an edit here does.
  // Followed live, so an apply in another tab reaches this page too.
  const savedBrief = useMemo(() => readSavedBrief(pipelineSettings?.rc3Brief), [pipelineSettings?.rc3Brief]);
  const savedBriefKey = savedBrief ? JSON.stringify(savedBrief) : null;
  useEffect(() => {
    if (!pipelineSettingsLoaded || !savedBrief) return;
    briefEditsRef.current = { length: true, conditions: true };
    briefOtherEditedRef.current = true;
    setBriefFromSetup(false);
    setForm((current) => applySavedBrief(current, savedBrief));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed on the saved values, not the object's identity
  }, [pipelineSettingsLoaded, savedBriefKey]);
  // What [적용] compares against: the applied settings, or before any apply the settings as they were when the producer
  // first changed one. The button shows only while the form differs from it.
  const [editBaseline, setEditBaseline] = useState<Rc3SavedBrief | null>(null);
  const appliedBrief = savedBrief ? savedBriefOf(applySavedBrief(form, savedBrief)) : editBaseline;
  const briefDirty = appliedBrief !== null && savedBriefDiffers(savedBriefOf(form), appliedBrief);
  const editBrief = (patch: Partial<Rc3BriefForm>) => {
    if (!savedBrief) setEditBaseline((baseline) => baseline ?? savedBriefOf(form));
    setForm({ ...form, ...patch });
  };
  const [applying, setApplying] = useState(false);
  const [applyError, setApplyError] = useState(false);
  // The Script step saves these settings by itself, a moment after each change and when the step is left, and keeps
  // every earlier version (owner, 18 Dec 2026). The old tool page keeps its Apply button.
  const briefLog = useMemo(() => readBriefLog(pipelineSettings?.rc3BriefLog), [pipelineSettings?.rc3BriefLog]);
  const runsRef = useRef<Rc3Run[]>([]);
  const briefAutosave = useAutosave(
    savedBriefOf(form),
    async (brief) => {
      // The fields followed Story setup or the part's last run: nothing the producer chose here, so nothing to save.
      if (appliedBrief === null || !savedBriefDiffers(brief, appliedBrief)) return;
      await setPipelineSettings({
        rc3Brief: brief,
        rc3BriefLog: nextBriefLog(briefLog, brief, {
          at: new Date().toISOString(),
          by: user?.displayName || user?.email || "",
          previous: appliedBrief,
          used: (b) => runsRef.current.some((run) => { const was = briefOfRun(run.brief); return !!was && !savedBriefDiffers(was, b); }),
        }),
      });
      setEditBaseline(null);
    },
    { enabled: !nested && rc3Allowed && pipelineSettingsLoaded && !!currentProjectId }
  );
  const restoreBrief = (brief: Partial<Rc3SavedBrief>) => {
    briefEditsRef.current = { length: true, conditions: true };
    briefOtherEditedRef.current = true;
    setLengthDraft(null);
    setBriefFromSetup(false);
    editBrief(brief);
  };
  const [settingsOpen, setSettingsOpen] = useState<boolean | null>(null);
  const handleApply = async () => {
    setApplying(true);
    setApplyError(false);
    try {
      await setPipelineSettings({ rc3Brief: savedBriefOf(form) });
      setEditBaseline(null);
    } catch (err) {
      console.error("Failed to apply the script settings:", err);
      setApplyError(true);
    } finally {
      setApplying(false);
    }
  };

  const genreId = toWorkGenreId(pipelineSettings?.genreHint);
  const genre = WORK_GENRES.find((g) => g.id === genreId);
  const genreText = pipelineSettingsLoaded ? t(genre ? genre.labelKey : "rc3_script_genre_none") : "";
  const goToStorySetup = () => {
    const stage = getStageIdByKey(projectType, "id-converter");
    if (stage !== undefined) setCurrentStage(stage);
  };

  const [provider, setProvider] = useState<ProviderChoice>("");
  const models = useRc3ScriptModels(rc3Allowed);
  const modelLabel = (choice: Exclude<ProviderChoice, "">, fallback: string) => {
    const model = models?.choices[choice];
    return model ? formatModelName(model) : fallback;
  };
  const [runs, setRuns] = useState<Rc3Run[]>([]);
  // Whether `runs` is the answer: before it, an empty list is not "no script", and writing one could pay twice.
  const [runsState, setRunsState] = useState<ReadState>("loading");
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  // Same source as Story Adaptation: the Story Splitter parts, or the chapter when the
  // splitter is skipped.
  // Audit F4: the applied story's revision is read live, so when another story is applied while this page is open
  // the parts are read again; the studio's split may still be the one from before.
  const storyRevision = storySetupStatus?.sourceRevision ?? null;
  const loadedRevisionRef = useRef<string | null | undefined>(undefined);
  // UX follow-up to the final E2E (21 Nov): "Apply changes" removes the old chapter and split, and the analysis rebuilds
  // them later under the same version. The page follows both docs, so it shows the new story when it is ready instead
  // of staying empty until a reload. The server still refuses a submit whose text is not the current story's (F4).
  const [sourceTick, setSourceTick] = useState(0);
  useEffect(() => {
    if (!rc3Allowed || !currentProjectId) return;
    return subscribeToStorySource(currentProjectId, () => setSourceTick((tick) => tick + 1));
  }, [rc3Allowed, currentProjectId]);
  const loadedTickRef = useRef(0);
  useEffect(() => {
    if (!rc3Allowed) return;
    const storyChanged = loadedRevisionRef.current !== undefined && loadedRevisionRef.current !== storyRevision;
    loadedRevisionRef.current = storyRevision;
    const sourceMoved = loadedTickRef.current !== sourceTick;
    loadedTickRef.current = sourceTick;
    let cancelled = false;
    const loadParts = async () => {
      if (isStageSkipped(2)) {
        // #1035: with the Story Splitter skipped, the parts the IdConverter wrote (one per Single Chapter file),
        // else the whole chapter as one part.
        const parts = await loadStoryParts(currentProjectId, true);
        if (!cancelled) setSplitParts(parts);
        return;
      }
      let parts = storySplitter.result?.parts;
      if ((storyChanged || sourceMoved) && currentProjectId) {
        try {
          const fresh = await getStorySplits(currentProjectId);
          // A split removed for a new story means no parts yet, never the studio's older ones.
          parts = fresh?.parts ?? [];
        } catch (err) {
          console.error("Failed to reload the story parts:", err);
          parts = [];
        }
      }
      if (!cancelled) setSplitParts(parts && parts.length > 0 ? parts.map((part) => part.text) : []);
    };
    loadParts();
    return () => {
      cancelled = true;
    };
  }, [rc3Allowed, storySplitter.result, isStageSkipped, currentProjectId, storyRevision, sourceTick]);
  // A new story is being prepared in Story setup: say so, rather than "no story text yet".
  const storyPreparing = !!storySetupStatus?.step && storySetupStatus.step !== "completed";

  // Another project: its selection starts empty, so the part starts at the first one too.
  const projectRef = useRef(currentProjectId);
  useEffect(() => {
    if (projectRef.current === currentProjectId) return;
    projectRef.current = currentProjectId;
    setPartIndex(0);
    setSelectedRunId(null);
    setEditBaseline(null);
    setLengthDraft(null);
  }, [currentProjectId]);

  useEffect(() => {
    // Another project: never the last one's scripts while its own load.
    setRuns([]);
    setRunsState("loading");
    if (!rc3Allowed || !currentProjectId) return;
    return subscribeToRc3Runs(
      currentProjectId,
      (read, answered) => {
        setRuns(read);
        if (answered !== false) setRunsState("ready");
      },
      () => setRunsState("error")
    );
  }, [rc3Allowed, currentProjectId]);

  // #1100 D11: a job that failed or was stopped is said by its run's own panel, so the page reads no job updates; the
  // hook still submits and stops jobs.
  const { submitJob, cancelJob } = useRc3ScriptOrchestrator({
    projectId: currentProjectId,
    enabled: rc3Allowed,
  });

  // Numbered against every run so labels match the stepper pickers; listed for the picked part
  // only. A run with no part on its doc (none are written that way today) shows under every part.
  runsRef.current = runs;
  const runTags = useMemo(() => rc3RunTags(runs), [runs]);
  const partRuns = useMemo(
    () =>
      runs.filter((run) => {
        const runPart = run.source?.partIndex ?? null;
        return runPart === null || runPart === partIndex;
      }),
    [runs, partIndex]
  );
  // Audit RC3-29: the part's newest run with a brief gives back its style and narration choice, and its purpose where
  // the project does not fix one (audit N1), once per part and only if the producer has not changed those fields here.
  // Length and requests stay Story setup's (F7).
  const restoredPartRef = useRef<number | null>(null);
  useEffect(() => {
    if (restoredPartRef.current === partIndex) return;
    const last = partRuns.find((run) => run.brief && typeof run.brief === "object");
    if (!last) return; // no runs yet, or not loaded yet: looked at again when they arrive
    restoredPartRef.current = partIndex;
    // A run with no readable purpose leaves the purpose as it is, as before. The purpose is no longer on the page, so
    // edits or applied settings never stop it.
    const purpose = runBriefPurpose(last.brief);
    if (purpose) setLastRunPurpose(purpose);
    if (briefOtherEditedRef.current) return;
    setForm((current) => formFromRunBrief(current, last.brief));
  }, [partIndex, partRuns]);

  const versions = useMemo(
    () =>
      nested
        ? []
        : briefVersions(briefLog, runs.map((run) => ({ id: run.id, brief: run.brief, createdAt: run.createdAt?.toDate?.().toISOString() }))),
    [nested, briefLog, runs]
  );
  const selectedRun = partRuns.find((run) => run.id === selectedRunId) ?? partRuns[0] ?? null;
  // The part's draft being written now: the server refuses a second one, so the page offers none. A Stop the server
  // took frees the part at once, as it does there.
  const [stoppedRunId, setStoppedRunId] = useState<string | null>(null);
  const writingRun = partRuns.find((run) => run.id !== stoppedRunId && isWritingRun(run, Date.now())) ?? null;
  const stoppableRun = writingRun ?? (selectedRun?.status === "running" ? selectedRun : null);
  const selectedRunMatch = selectedRun ? runSourceMatch(selectedRun, storySourceState) : null;
  const selectedRunOutdated = selectedRunMatch === "outdated";
  // UX follow-up (21 Nov): a glossary-only change is named as such, not "an earlier story".
  const selectedRunReason = selectedRun ? runOutdatedReason(selectedRun, storySourceState) : null;
  const glossaryOnly = selectedRunReason === "glossary_changed";

  // #1030 R8: "Shorten the line" on the video step names a run and a beat. Show that run (and
  // its part) once the runs are loaded; its beat editor opens the beat and clears the focus.
  const focusBeat = rc3Selection.focusBeat;
  useEffect(() => {
    if (!focusBeat) return;
    const target = runs.find((run) => run.id === focusBeat.runId);
    if (!target) return;
    const part = target.source?.partIndex;
    if (typeof part === "number" && part !== partIndex) setPartIndex(part);
    if (selectedRunId !== target.id) setSelectedRunId(target.id);
  }, [focusBeat, runs, partIndex, selectedRunId]);
  const clearFocusBeat = useCallback(() => setRc3Selection({ focusBeat: null }), [setRc3Selection]);

  // A new part is a new choice: later steps drop their picks and default to this part's newest
  // approved run (#991 D6 + part default).
  const handlePartChange = (next: number) => {
    setPartIndex(next);
    setSelectedRunId(null);
    setRc3Selection({ partIndex: next, runId: null, directionId: null, storyboardId: null });
  };
  // A part kept from an earlier visit that the story no longer has (it was split again into fewer parts): start at
  // the first part, as a new choice.
  useEffect(() => {
    if (splitParts.length > 0 && partIndex >= splitParts.length) {
      setPartIndex(0);
      setSelectedRunId(null);
      setRc3Selection({ partIndex: 0, runId: null, directionId: null, storyboardId: null });
    }
  }, [splitParts.length, partIndex, setRc3Selection]);
  // Running or approving on a part also tells later steps which part is in use, for a user who
  // never touched the dropdown.
  const rememberPart = () => {
    if (rc3Selection.partIndex !== partIndex) setRc3Selection({ partIndex });
  };
  const sourceText = splitParts[partIndex] ?? "";
  const lengthMissing = lengthDraft !== null;
  const canRun = runsState === "ready" && !submitting && !writingRun && sourceText.trim().length > 0 && !lengthMissing;

  // Asked before anything is paid for (19 Dec 2026): a story told in thoughts with narration off, and a length the story
  // does not fit in. Shown at once before the part's first script; after it, only when another one is asked for.
  const writtenRunId =
    partRuns.find((run) => run.status === "ready" && run.script && runSourceMatch(run, storySourceState) === "current")?.id ?? null;
  const [advice, setAdvice] = useState<{ runId: string; view: DurationAdviceView } | null>(null);
  useEffect(() => {
    if (!currentProjectId || !writtenRunId) return;
    let live = true;
    // A failed read leaves the story's own lines to count from.
    fetchDurationAdvice({ projectId: currentProjectId, runId: writtenRunId })
      .then((view) => live && setAdvice({ runId: writtenRunId, view }))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [currentProjectId, writtenRunId]);
  const questions = useMemo(
    () =>
      openQuestions({
        text: sourceText,
        form,
        narrationAvailable: isRc3VoiceoverEnabled(),
        advice: advice && advice.runId === writtenRunId ? advice.view : null,
      }),
    [sourceText, form, advice, writtenRunId]
  );
  // The part whose script was asked for while a question was open.
  const [askedPart, setAskedPart] = useState<number | null>(null);
  const questionsRef = useRef<HTMLDivElement>(null);
  const asked = askedPart === partIndex;
  useEffect(() => {
    if (asked) questionsRef.current?.scrollIntoView?.({ block: "center", behavior: "smooth" });
  }, [asked]);
  const answerStory = (question: StoryQuestion, accept: boolean) => {
    const next = answerQuestion(form, sourceText, question, accept);
    if (question.kind === "length") briefEditsRef.current.length = true;
    else briefOtherEditedRef.current = true;
    const changed = savedBriefDiffers(savedBriefOf(form), savedBriefOf(next));
    editBrief(next);
    // A changed setting saves by itself on the Script step; an answer that changes none is saved here.
    if (!nested && changed) return;
    setPipelineSettings({ rc3Brief: savedBriefOf(next) }).catch((err) => console.error("Failed to save the answer:", err));
  };
  const questionsPanel =
    questions.length > 0 && !lengthMissing && (asked || (runsState === "ready" && partRuns.length === 0)) ? (
      <StoryQuestions ref={questionsRef} questions={questions} onAnswer={answerStory} asked={asked} />
    ) : null;

  const handleRun = async () => {
    if (questions.length > 0) {
      setAskedPart(partIndex);
      questionsRef.current?.scrollIntoView?.({ block: "center", behavior: "smooth" });
      return;
    }
    setAskedPart(null);
    setSubmitting(true);
    setSubmitError(null);
    rememberPart();
    const response = await submitJob({
      text: sourceText,
      partIndex,
      brief: buildBrief(form, {
        genre: toWorkGenreId(pipelineSettings?.genreHint),
        artStyle: pipelineSettings?.rc3ArtStyle,
        projectStyle,
        language: outputLanguage,
        story: sourceText,
      }),
      llmProvider: provider === "" ? undefined : provider,
      sourceRevision: storySetupStatus?.sourceRevision ?? null,
      // Step 3 M1 H-1: the conversion the applied story names now (`idConverter/data.batchJobId`), a reference the server
      // checks. It is read at the click, not when the parts were loaded, and a client can write that field (blocker B).
      conversionJobId: storySetupStatus?.batchJobId ?? null,
    });
    setSubmitting(false);
    if (!response.success) {
      // Started elsewhere at the same moment: show that draft. Already on screen, the sentence below says it.
      if (response.runningJobId && response.runningJobId !== selectedRun?.id) {
        setSelectedRunId(response.runningJobId);
        return;
      }
      // Audit N3: a new story still being prepared, or a length beyond what a script may ask for (an older project's
      // saved length), is said in the producer's language.
      const refusal = submitRefusalKey(response.code);
      setSubmitError(refusal ? t(refusal) : saidNotNow(response.error) ? null : response.error ?? "");
      return;
    }
    if (response.jobId) setSelectedRunId(response.jobId);
  };

  const handleApprove = async (run: Rc3Run, reason?: string) => {
    if (!currentProjectId || !user || !run.views) return;
    rememberPart();
    const approver = { id: user.id, name: user.displayName || user.email };
    if (reason) await markRc3ScriptApproved(currentProjectId, run.id, run.views.scriptDigest, approver, reason);
    else await markRc3ScriptApproved(currentProjectId, run.id, run.views.scriptDigest, approver);
  };

  if (!isRc3Enabled()) {
    return (
      <div className="p-6 text-sm text-ink-muted">{t("rc3_script_disabled")}</div>
    );
  }

  // Step 2 UX: the pieces of the page, laid out as a bounded workspace for the RC3 Script step (`nested` false) and as
  // before for the tool page (`nested`, used by the old workflow's projects).
  const toolbar = (
    <WorkspaceToolbar
      actions={
        <>
          {submitError && <span className="text-small text-status-failed">{submitError}</span>}
          {writingRun && writingRun.id !== selectedRun?.id && (
            <Button variant="ghost" size="sm" onClick={() => setSelectedRunId(writingRun.id)} data-testid="rc3-script-view-progress">
              {t("rc3_script_view_progress")}
            </Button>
          )}
          {stoppableRun && (
            <Rc3StopJob
              jobId={stoppableRun.jobId}
              status={stoppableRun.status}
              label={t("rc3_script_cancel")}
              onStop={async (jobId) => {
                setSubmitError(null);
                const result = await cancelJob(jobId);
                if (result.success) setStoppedRunId(stoppableRun.id);
                return result;
              }}
              testId="rc3-script-stop"
            />
          )}
          {nested && applyError && <span className="text-small text-status-failed">{t("rc3_script_apply_failed")}</span>}
          {nested && briefDirty && (
            // Saves the changed settings for the project without writing a script (no credits).
            <Button variant="secondary" size="sm" onClick={handleApply} loading={applying} disabled={lengthMissing} data-testid="rc3-brief-apply">
              {!applying && <Save aria-hidden />}
              {t("rc3_script_apply")}
            </Button>
          )}
          {/* The stage's main action, built from the settings panel below; pinned with the toolbar. */}
          <Button
            variant={partRuns.length === 0 ? "primary" : "secondary"}
            size="sm"
            data-fix-id="script-run"
            onClick={handleRun}
            disabled={!canRun}
            loading={submitting || !!writingRun}
          >
            {!submitting && !writingRun && <Play aria-hidden />}
            {submitting || writingRun ? t("rc3_script_running") : t("rc3_script_run")}
          </Button>
        </>
      }
    >
      <WorkspaceTitle icon={ScrollText} title={t("rc3_script_title")} />
      <label className="flex flex-wrap items-center gap-2.5 text-small">
        <span className="font-medium text-ink-muted">{t("rc3_script_source")}</span>
        <NativeSelect
          size="sm"
          wrapperClassName="min-w-[9rem]"
          className="font-medium tabular-nums"
          value={partIndex}
          onChange={(event) => handlePartChange(Number(event.target.value))}
          disabled={splitParts.length === 0}
        >
          {splitParts.map((_, index) => (
            <option key={index} value={index}>
              {interpolate(t("rc3_script_source_part"), { n: index + 1 })}
            </option>
          ))}
        </NativeSelect>
      </label>
    </WorkspaceToolbar>
  );
  const setupSeconds = durationSecondsFromSetting(setupDuration) ?? form.targetDurationSec;
  const setupLengthDiffers = !nested && !!savedBrief && setupSeconds !== form.targetDurationSec;
  const lengthAndStyle = (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-1">
          <Field
            label={t("rc3_script_target_duration")}
            hint={
                setupLengthDiffers ? (
                  // Changed here, so Story setup no longer moves it; its own length stays one click away.
                  <button
                    type="button"
                    onClick={() => restoreBrief({ targetDurationSec: setupSeconds })}
                    className="font-medium text-brand-strong underline-offset-4 outline-none hover:underline focus-visible:underline"
                  >
                    {interpolate(t("rc3_settings_use_setup_length"), { n: setupSeconds })}
                  </button>
                ) : briefFromSetup ? (
                  t("rc3_brief_from_setup")
                ) : undefined
              }
            error={lengthMissing ? t("rc3_script_length_required") : undefined}
          >
            <Input
              type="number"
              min={1}
              max={RC3_MAX_TARGET_DURATION_SEC}
              className="h-10 px-3.5 text-small tabular-nums"
              value={lengthDraft ?? form.targetDurationSec}
              onChange={(event) => {
                const raw = event.target.value;
                const seconds = Number(raw);
                if (raw.trim() === "" || !Number.isFinite(seconds) || seconds <= 0) {
                  // Cleared or not a length: keep the brief's length and say so, never write 1 second.
                  setLengthDraft(raw);
                  return;
                }
                setLengthDraft(null);
                briefEditsRef.current.length = true; // audit F7: from now on the producer's length wins
                setBriefFromSetup(false);
                // Stream B: at most 180 s, the longest the final cut's music can be (the server refuses longer).
                editBrief({ targetDurationSec: clampTargetDuration(seconds) });
              }}
              data-testid="rc3-script-length"
            />
          </Field>

          {/* #1156: the genre is Story setup's; shown here, changed there. */}
          <div className="space-y-1.5">
            <span className="block text-small font-medium text-ink-muted">{t("rc3_script_genre")}</span>
            <div className="flex min-h-10 flex-wrap items-center justify-between gap-2">
              <span className="text-small text-ink" data-testid="rc3-script-genre">
                {genreText}
              </span>
              <Button variant="secondary" size="sm" onClick={goToStorySetup}>
                {t("rc3_script_genre_change")}
              </Button>
            </div>
          </div>
        </div>
  );
  const notesField = (
        <Field label={t("rc3_script_conditions")} hint={t("rc3_script_conditions_hint")}>
          <Textarea
            autoGrow
            rows={4}
            maxRows={14}
            className="px-3.5 py-2.5 text-small"
            value={form.productionConditions}
            onChange={(event) => {
              briefEditsRef.current.conditions = true; // audit F7: from now on the producer's requests win
              editBrief({ productionConditions: event.target.value });
            }}
          />
        </Field>
  );
  const narrationField =
isRc3VoiceoverEnabled() ? (
          // Audio V6: narration is optional per run.
          <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-line bg-white/[0.02] px-3.5 py-3 transition-colors duration-200 hover:border-line-strong">
            <Checkbox
              data-testid="rc3-allow-voiceover"
              wrapperClassName="mt-0.5"
              checked={Boolean(form.allowVoiceover)}
              onChange={(event) => {
                briefOtherEditedRef.current = true;
                editBrief({ allowVoiceover: event.target.checked });
              }}
            />
            <span className="min-w-0">
              <span className="block text-small font-medium text-ink">{t("rc3_script_allow_voiceover")}</span>
              <span className="block text-[12px] leading-snug text-ink-subtle">{t("rc3_script_allow_voiceover_hint")}</span>
            </span>
          </label>
        ) : null;
  const moreSettings = (
        <Disclosure title={t("rc3_ws_more_settings")} icon={Settings2} variant="inline">
          <div className="space-y-4">
            <Field label={t("rc3_script_provider")}>
              <NativeSelect
                className="h-10 text-small"
                value={provider}
                onChange={(event) => setProvider(event.target.value as ProviderChoice)}
              >
                <option value="">
                  {models?.default
                    ? interpolate(t("rc3_script_provider_default_model"), { model: formatModelName(models.default.model) })
                    : t("rc3_script_provider_default")}
                </option>
                <option value="gemini">{modelLabel("gemini", "Gemini")}</option>
                <option value="anthropic">{modelLabel("anthropic", "Claude")}</option>
              </NativeSelect>
            </Field>
          </div>
        </Disclosure>
  );
  const noSource =
    splitParts.length === 0 ? (
          <p className="rounded-xl border border-status-draft/30 bg-status-draft/10 px-3.5 py-2.5 text-small text-status-draft">
            {t(storyPreparing ? "rc3_script_source_preparing" : "rc3_script_no_source")}
          </p>
        ) : null;
  const settingsPanel = () => (
    <Panel title={t("rc3_ws_brief")} icon={SlidersHorizontal}>
      <div className="space-y-5">
        {lengthAndStyle}
        {notesField}
        {narrationField}
        {/* Rarely changed: the AI that writes. */}
        {moreSettings}
        {noSource}
      </div>
    </Panel>
  );
  const versionsPanel = () =>
    partRuns.length > 0 ? (
      <Panel
        title={t("rc3_script_runs")}
        icon={History}
        aside={<span className="font-label text-[11px] text-ink-subtle">{partRuns.length}</span>}
        flush
      >
        <ul className="divide-y divide-line">
          {partRuns.map((run) => {
            const active = run.id === selectedRun?.id;
            // #1100: never red; an unfinished run a later ready run replaced is muted, in its place (spec D7).
            const display = runDisplay(run, partRuns);
            const muted = display.superseded;
            return (
              <li key={run.id}>
                <button
                  type="button"
                  aria-pressed={active}
                  onClick={() => setSelectedRunId(run.id)}
                  data-superseded={muted ? "true" : undefined}
                  title={muted ? t("rc3_script_run_superseded_hint") : undefined}
                  className={cn(
                    "relative flex w-full items-center gap-3 px-5 py-3 text-left outline-none transition-colors focus-visible:bg-white/[0.06]",
                    active ? "bg-brand/10" : "hover:bg-white/[0.04]"
                  )}
                >
                  {active && <span aria-hidden className="absolute inset-y-2 left-0 w-0.5 rounded-full bg-brand-strong" />}
                  <StatusDot
                    tone={display.tone}
                    className={muted ? "bg-transparent ring-1 ring-inset ring-ink-subtle" : undefined}
                  />
                  <span className={cn("font-mono text-xs", active ? "text-ink" : muted ? "text-ink-subtle" : "text-ink-muted")}>
                    {formatRc3RunTag(runTags[run.id], (n) => interpolate(t("rc3_script_source_part"), { n }))}
                  </span>
                  {run.sourceAnalyzer && (
                    // RLM PoC: what happened on this run, not the setting; a failed analyzer leaves a script without facts.
                    <span
                      className={cn(
                        "shrink-0 rounded-full border px-2 py-0.5 text-[11px] font-medium",
                        run.sourceAnalyzer.status === "OK"
                          ? "border-line text-ink-muted"
                          : "border-status-draft/30 bg-status-draft/10 text-status-draft"
                      )}
                    >
                      {interpolate(
                        t(run.sourceAnalyzer.status === "OK" ? "rc3_script_analyzer_facts" : "rc3_script_analyzer_failed"),
                        { name: run.sourceAnalyzer.analyzer.toUpperCase(), n: run.sourceAnalyzer.facts.length }
                      )}
                    </span>
                  )}
                  {runSourceMatch(run, storySourceState) === "outdated" && (
                    <span className="ml-auto rounded-full border border-status-draft/30 bg-status-draft/10 px-2 py-0.5 text-[11px] font-medium text-status-draft">
                      {t(
                        runOutdatedReason(run, storySourceState) === "glossary_changed"
                          ? "rc3_script_outdated_glossary_badge"
                          : "rc3_script_outdated_badge"
                      )}
                    </span>
                  )}
                  {runSourceMatch(run, storySourceState) === "unknown" && (
                    // Audit RC3-03: never shown as verified when nothing can tell which story it came from.
                    <span
                      className="ml-auto rounded-full border border-line px-2 py-0.5 text-[11px] font-medium text-ink-subtle"
                      title={t("rc3_script_source_unknown_hint")}
                    >
                      {t("rc3_script_source_unknown_badge")}
                    </span>
                  )}
                  {isRc3ScriptApproved(run) && (
                    <Check
                      aria-hidden
                      className={cn("size-4 text-status-completed", runSourceMatch(run, storySourceState) === "current" && "ml-auto")}
                    />
                  )}
                  {isRc3ScriptApprovedEarlier(run) && (
                    // #1104: an approval that stopped counting; muted so it never reads as approved.
                    <span
                      title={approvedEarlierHint(run, t)}
                      className={cn("inline-flex", runSourceMatch(run, storySourceState) === "current" && "ml-auto")}
                    >
                      <Check
                        role="img"
                        aria-label={approvedEarlierHint(run, t)}
                        data-testid={`run-approved-earlier-${run.id}`}
                        className="size-4 text-ink-subtle"
                      />
                    </span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      </Panel>
    ) : null;
  const outdatedNotice =
    selectedRun && selectedRunOutdated ? (
      <div role="status" className="rounded-2xl border border-status-draft/35 bg-status-draft/10 px-4 py-3">
        <p className="text-small font-semibold text-status-draft">
          {t(glossaryOnly ? "rc3_script_outdated_glossary_title" : "rc3_script_outdated_title")}
        </p>
        <p className="mt-0.5 text-small text-ink-muted">
          {t(glossaryOnly ? "rc3_script_outdated_glossary_body" : "rc3_script_outdated_body")}
        </p>
      </div>
    ) : null;
  const readNotice = <ReadStateBox state={runsState} loadingKey="rc3_script_loading" />;
  const emptyState = runsState !== "ready" ? readNotice : (
    <div className="flex min-h-[18rem] flex-col items-center justify-center gap-3 rounded-3xl border border-dashed border-line-strong bg-white/[0.015] px-6 py-12 text-center">
      <span aria-hidden className="flex size-12 items-center justify-center rounded-2xl bg-brand/15 text-brand-strong [&_svg]:size-5">
        <ScrollText />
      </span>
      <p className="max-w-sm text-sm text-ink-muted">{t("rc3_script_no_runs")}</p>
    </div>
  );

  if (!nested) {
    return (
      // The script is the page; its settings are one line above it, its review beside it. The page scrolls, no card does.
      <div className="mx-auto w-full space-y-5" data-testid="rc3-script-workspace">
        {toolbar}
        <div className="space-y-3">
          <ScriptSettings
            brief={savedBriefOf(form)}
            genre={genreText}
            versions={versions}
            runLabel={(id) => formatRc3RunTag(runTags[id], (n) => interpolate(t("rc3_script_source_part"), { n }))}
            narration={isRc3VoiceoverEnabled()}
            // Before the first script the settings are the work; after it, the script is.
            open={settingsOpen ?? (runsState === "ready" && partRuns.length === 0)}
            onOpenChange={setSettingsOpen}
            onRestore={restoreBrief}
            error={lengthMissing ? t("rc3_script_length_required") : undefined}
            status={
              // Following Story setup saves nothing here, so it says nothing.
              savedBrief || briefDirty ? (
                <SaveStatus state={briefAutosave.state} pending={briefAutosave.pending && briefDirty} onRetry={() => void briefAutosave.retry()} />
              ) : undefined
            }
            fields={
              <div className="grid gap-x-8 gap-y-5 lg:grid-cols-[minmax(0,20rem)_minmax(0,1fr)]">
                <div className="space-y-5">
                  {lengthAndStyle}
                  {narrationField}
                </div>
                <div className="space-y-5">
                  {notesField}
                  {moreSettings}
                </div>
              </div>
            }
          />
          {questionsPanel}
          {noSource}
        </div>
        {selectedRun && runsState === "error" && readNotice}
        {selectedRun ? (
          <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-5 [grid-template-areas:'center'_'right'] lg:grid-cols-[minmax(0,1fr)_21rem] lg:[grid-template-areas:'center_right']">
          <RunDetail
            key={selectedRun.id}
            run={selectedRun}
            partRuns={partRuns}
            onApprove={handleApprove}
            projectId={currentProjectId}
            glossary={glossary}
            nested={nested}
            approver={user ? { id: user.id, name: user.displayName || user.email } : null}
            sourceMatch={selectedRunMatch ?? undefined}
            sourceText={selectedRunMatch === "current" ? sourceText : null}
            outdatedReason={selectedRunReason ?? undefined}
            layout="workspace"
            banner={outdatedNotice}
            drafts={versionsPanel()}
            focusBeatId={focusBeat?.runId === selectedRun.id ? focusBeat.beatId : null}
            onFocusDone={clearFocusBeat}
            onRunAgain={handleRun}
            runAgainDisabled={!canRun}
          />
          </div>
        ) : (
          emptyState
        )}
      </div>
    );
  }

  return (
    <div className="mx-auto w-full max-w-[88rem] space-y-5">
      {toolbar}

      <div className="grid items-start gap-5 xl:grid-cols-[19rem_minmax(0,1fr)]">
        <div className="space-y-5">
          {/* The brief the next run is built from */}
          {settingsPanel()}

          {/* Runs of this part, newest first */}
          {versionsPanel()}
        </div>

        <div className="min-w-0 space-y-4">
          {questionsPanel}
          {outdatedNotice}
          {selectedRun && runsState === "error" && readNotice}
          {selectedRun ? (
            <RunDetail
              key={selectedRun.id}
              run={selectedRun}
              partRuns={partRuns}
              onApprove={handleApprove}
              projectId={currentProjectId}
              glossary={glossary}
              nested={nested}
              approver={user ? { id: user.id, name: user.displayName || user.email } : null}
              sourceMatch={selectedRunMatch ?? undefined}
              sourceText={selectedRunMatch === "current" ? sourceText : null}
              outdatedReason={selectedRunReason ?? undefined}
              focusBeatId={focusBeat?.runId === selectedRun.id ? focusBeat.beatId : null}
              onFocusDone={clearFocusBeat}
              // #1093 D6: a blocked run's panel offers the toolbar's run action here too.
              onRunAgain={handleRun}
              runAgainDisabled={!canRun}
            />
          ) : (
            emptyState
          )}
        </div>
      </div>
    </div>
  );
}
