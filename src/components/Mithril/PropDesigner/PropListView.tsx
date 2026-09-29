"use client";

import React, { useState, useRef, useCallback, useEffect, useMemo } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { Prop, getEasyModeCharacterPrompt, getObjectDesignSheetPrompt, getCharacterDesignSheetPrompt, isIdentitySheetPrompt } from "./types";
import { usePropImageOrchestrator, PropJobStatus, PropUpdate } from "./usePropImageOrchestrator";
import { updatePropDesignSheetImage, updatePropDesignSheetPrompt } from "../services/firestore";
import { containsHangul, isPredominantlyKorean } from "@/lib/promptTranslate";
import { useTranslateOnSave } from "../hooks/useTranslateOnSave";
import { usePromptReadingTranslation } from "../hooks/usePromptReadingTranslation";
import TranslationBadge from "../shared/TranslationBadge";
import PromptReadingBadge from "../shared/PromptReadingBadge";
import TemplateImageModal from "./TemplateImageModal";
import { Button } from "@/components/shadcnUI/Button";
import { Card } from "@/components/shadcnUI/Card";
import { Input } from "@/components/shadcnUI/Input";
import { Textarea } from "@/components/shadcnUI/Textarea";
import type { CustomMannequinTemplate } from "../services/firestore/mannequinTemplates";
import { getSuggestedTemplates } from "./characterTemplates";
import type { MasterCharacterDocument } from "../services/firestore/types";
import { extractCanonicalIdToken } from "../services/firestore/characterMasters";

// Status badge component for job statuses
function JobStatusBadge({ status }: { status: PropJobStatus | null }) {
  const { t } = useLanguage();

  if (!status) return null;

  const statusConfig: Record<
    PropJobStatus,
    { bg: string; text: string; label: string; animate?: boolean }
  > = {
    pending: { bg: "bg-yellow-900/50", text: "text-yellow-400", label: t("propdesigner_status_queued") },
    preparing: { bg: "bg-blue-900/50", text: "text-blue-400", label: t("propdesigner_status_preparing"), animate: true },
    generating: { bg: "bg-purple-900/50", text: "text-purple-400", label: t("propdesigner_status_generating"), animate: true },
    uploading: { bg: "bg-cyan-900/50", text: "text-cyan-400", label: t("propdesigner_status_uploading"), animate: true },
    completed: { bg: "bg-green-900/50", text: "text-green-400", label: t("propdesigner_status_done") },
    failed: { bg: "bg-red-900/50", text: "text-red-400", label: t("propdesigner_status_failed") },
    cancelled: { bg: "bg-gray-900/50", text: "text-gray-400", label: t("propdesigner_status_cancelled") },
    retrying: { bg: "bg-orange-900/50", text: "text-orange-400", label: t("propdesigner_status_retrying"), animate: true },
  };

  const config = statusConfig[status];
  return (
    <span
      className={`text-[8px] px-1.5 py-0.5 rounded border ${config.bg} ${config.text} border-current/30 uppercase font-bold ${
        config.animate ? "animate-pulse" : ""
      }`}
    >
      {config.label}
    </span>
  );
}

// Match a variant to its base character via the ID convention: characters share
// a "C_" prefix and a variant ID embeds the base name (e.g. base "C_HANYEOREUM",
// variant "C_HANYEOREUM_ORIGINAL_YOUNG"). Compare the base-core (name minus the
// "C_" prefix) with a trailing "_" boundary so "C_HAN" never grabs "C_HANYEOREUM",
// and pick the longest-matching base so a variant binds to the most specific one
// when names nest (C_DARK vs C_DARK_KNIGHT).
const stripCharPrefix = (name: string) => name.toUpperCase().replace(/^C_/, "");

function matchBaseCharacter(variant: Prop, baseCharacters: Prop[]): Prop | undefined {
  const vCore = stripCharPrefix(variant.name);
  const variantDetails = variant.variantDetails?.toLowerCase() || "";
  let best: Prop | undefined;
  let bestLen = -1;
  for (const base of baseCharacters) {
    const bCore = stripCharPrefix(base.name);
    const idMatch = vCore === bCore || vCore.startsWith(bCore + "_");
    // Secondary fallback for variants that don't embed the base ID in their name.
    const nameMatch = variantDetails.includes(base.name.toLowerCase());
    if ((idMatch || nameMatch) && bCore.length > bestLen) {
      best = base;
      bestLen = bCore.length;
    }
  }
  return best;
}

/**
 * The canonical sheet to send as a labelled IDENTITY ANCHOR for this character.
 * Sent in its own bucket so the model is told it is the canonical appearance,
 * instead of it riding in the prop reference stack where the backend labels
 * every image "reproduce the subject faithfully".
 *
 * Base characters never reach this — they adopt the series sheet directly
 * (#837) instead of anchoring to it. This is the variant half (#838), and
 * precedence matters:
 *
 * 1. **This variant's own promoted sheet wins** (#842). It is the same character
 *    at the same age, already declared canonical for the series, so nothing is
 *    more specific. Reached only on a forced regeneration: without `force` the
 *    variant would have adopted this sheet outright and never generated.
 * 2. **Local base next.** A base character present in this project shares this
 *    episode's style pass, so it beats the series-wide base sheet.
 * 3. **Series base sheet is the fallback** — the case that matters when a variant
 *    appears without its base character in the same project (e.g. episode 2).
 *    Without this, that yields `undefined` and the variant generates with no
 *    identity anchor at all.
 * 4. `undefined` when none is available.
 *
 * A character's own previous *local* sheet is still deliberately not used:
 * regeneration is most often how a bad sheet gets fixed, and anchoring to it
 * would lock the defect in. A promoted sheet is a different thing — series canon
 * placed by an explicit human click (#443 invariant), frequently generated in
 * another project entirely — so carrying it forward is the point, not a defect
 * loop. To replace a bad promoted sheet, clear it on the master rather than
 * force-regenerating against it.
 */
export function resolveIdentityAnchor(
  prop: Prop,
  allProps: Prop[],
  seriesSheetUrl?: string,
  variantSheetUrl?: string
): string | undefined {
  if (prop.category !== "character" || !prop.isVariant) return undefined;
  if (variantSheetUrl) return variantSheetUrl;
  const baseCharacters = allProps.filter(
    (p) => !p.isVariant && p.category === "character" && p.designSheetImageUrl
  );
  const localAnchor = matchBaseCharacter(prop, baseCharacters)?.designSheetImageUrl;
  return localAnchor || seriesSheetUrl || undefined;
}

/**
 * This variant's own promoted sheet from the series master, or undefined —
 * for a base character, a prop with no master link, or a name with no derivable
 * canonical ID token. Exact-token match only (#842): a near miss falls through
 * to the base-sheet anchor, never to another variant's face.
 */
export function resolveOwnVariantSheet(
  prop: Prop,
  masterCharacters?: MasterCharacterDocument[]
): string | undefined {
  if (!prop.isVariant || !prop.masterCharacterId) return undefined;
  const token = extractCanonicalIdToken(prop.name);
  if (!token) return undefined;
  const master = masterCharacters?.find((m) => m.id === prop.masterCharacterId);
  return master?.variantIdentitySheets?.[token]?.ref || undefined;
}

/**
 * The design-sheet prompt box, with the #803/#804 translation layers wired the
 * same way BgSheetGenerator's `EditableField` wires them.
 *
 * Two directions, and keeping them apart is the whole point:
 *
 * - **KO -> EN on blur (#803).** Whatever the director leaves in the box is
 *   translated before it becomes the canonical prompt, because that string is
 *   submitted to the image provider verbatim. Korean sitting in it is a leak,
 *   not a display bug.
 * - **EN -> KO for reading (#804).** When `reading` is supplied the box shows a
 *   machine rendering of the canonical English prompt. Edits are held in a
 *   local draft and only committed through `onCommitKo`, so the canonical value
 *   is never overwritten with the rendering itself.
 */
function PromptField({
  value,
  className,
  onChange,
  onCommitEn,
  reading,
}: {
  /** The canonical (English) prompt. What gets submitted. */
  value: string;
  className: string;
  onChange: (next: string) => void;
  /** Blur commit for the English-facing box — may still contain Korean. */
  onCommitEn: (text: string) => void;
  reading?: {
    text: string;
    isLoading: boolean;
    onCommitKo: (koText: string) => void;
    registerNode: (el: HTMLElement | null) => void;
  };
}) {
  // Korean draft. `isDirty` keeps a late-arriving rendering from overwriting
  // what the director has already started typing.
  const [koDraft, setKoDraft] = useState<string | null>(null);
  const [isDirty, setIsDirty] = useState(false);

  // Depend on the rendering itself, not the `reading` object — the caller
  // rebuilds that literal every render, which would re-run this on each pass.
  const isReadingActive = !!reading;
  const readingText = reading?.text;
  useEffect(() => {
    if (!isReadingActive || isDirty) return;
    setKoDraft(readingText ?? null);
  }, [isReadingActive, isDirty, readingText]);

  const displayValue = reading ? koDraft ?? reading.text : value;

  const handleChange = (next: string) => {
    if (!reading) {
      onChange(next);
      return;
    }
    setKoDraft(next);
    setIsDirty(true);
  };

  const handleBlur = () => {
    if (!reading) {
      onCommitEn(value);
      return;
    }
    // An untouched draft is still the machine rendering — committing it would
    // round-trip KO->EN and rewrite the prompt with a paraphrase of the English
    // it came from.
    if (!isDirty || koDraft === null) return;
    setIsDirty(false);
    reading.onCommitKo(koDraft);
  };

  return (
    <div ref={reading?.registerNode}>
      <Textarea
        value={displayValue}
        onChange={(e) => handleChange(e.target.value)}
        onBlur={handleBlur}
        disabled={!!reading?.isLoading}
        className={`${className} disabled:opacity-60`}
        rows={3}
      />
    </div>
  );
}

interface PropListViewProps {
  props: Prop[];
  genre: string;
  styleKeyword: string;
  projectId?: string; // Required for async orchestrator
  customApiKey?: string; // Optional custom API key
  onGenerateImage: (
    propId: string,
    prompt: string,
    referenceImages?: string[]
  ) => Promise<void>;
  onSetReferenceImages: (propId: string, images: string[]) => void;
  onUpdateProp: (propId: string, updates: Partial<Prop>) => void;
  onSaveName: (propId: string, newName: string) => Promise<void>;
  title?: string;
  accentColor?: "purple" | "cyan";
  // IP→영상 only: hides the "Template Reference" (mannequin picker) feature — that
  // flow's characters are made from a free-text prompt, not a storyboard-detected
  // sheet, so picking a template reference has no natural entry point / isn't a
  // request users made for this type.
  isIpToVideo?: boolean;
  sessionId?: string; // Session identifier
  isEasyMode?: boolean; // Controlled from parent (shared with DetectionPanel)
  onToggleEasyMode?: (enabled: boolean) => void;
  suggestedStartingImages?: Record<string, string[]>; // propId → suggested template paths
  customTemplates?: CustomMannequinTemplate[];
  onAddToTemplates?: (prop: Prop) => void;
  onDeleteCustomTemplate?: (id: string) => void;
  onDeleteProp?: (propId: string) => void;
  masterCharacters?: MasterCharacterDocument[]; // Series-scoped character masters (#443), for linking
  onLinkMasterCharacter?: (propId: string, masterCharacterId: string) => void;
  // Promote the current design sheet to the series master (#837 base, #842 variant own token).
  onPromoteToSeriesMaster?: (propId: string) => void;
  isPromoting?: Record<string, boolean>;
  // Resolve+adopt a series identity sheet instead of generating. Returns true
  // when adopted (generation should be skipped).
  onTryResolveSeriesIdentitySheet?: (propId: string) => Promise<boolean>;
  // IP→영상 only: when provided, replaces the (now-removed) standalone
  // "create from prompt" card with a header button that opens an inline draft
  // card at the top of this list — the list itself becomes the creation UI.
  onCreateFromPrompt?: (prompt: string) => Promise<void>;
  isCreatingFromPrompt?: boolean;
  createDraftLabel?: string;
  createDraftPlaceholder?: string;
}

/**
 * True when the prompt on this prop was written by the director rather than
 * seeded from a template (#803): either it is a translation of Korean they
 * typed (`designSheetPromptSourceKo` is set), or it is Korean itself — the
 * result of "Keep Korean", or of a translation call that failed and left the
 * Korean in place.
 *
 * Load-bearing for the #547 identity-sheet rebuild below. That rebuild fires
 * whenever a character prompt does not carry the identity marker, and an
 * LLM round-trip of the sheet prose will not reproduce that exact phrase — so
 * without this guard every Korean edit would be silently thrown away and
 * replaced with a freshly built English sheet.
 *
 * `isPredominantlyKorean`, not `containsHangul`: a template-built sheet prompt
 * interpolates the Korean character description and genre label into English
 * prose, so `containsHangul` is true for essentially every prompt in a
 * Korean-authored project and would suppress the rebuild everywhere.
 */
function isDirectorAuthoredPrompt(prop: Prop): boolean {
  return (
    Boolean(prop.designSheetPromptSourceKo) ||
    isPredominantlyKorean(prop.designSheetPrompt || "")
  );
}

// Compute the prompt to seed the editable box with. Character sheets must always be
// the #547 identity sheet: when the stored prompt isn't one (empty, a raw master seed
// on a linked character, or a legacy 3-view prompt), build it from the description
// (which for a linked character IS the master appearance seed). Objects keep the
// existing description-append behavior.
function computeSeededPrompt(prop: Prop, genre: string, styleKeyword: string): string {
  // The rebuild is a repair for machine-seeded prompts only — never run it over
  // hand-written direction.
  if (isDirectorAuthoredPrompt(prop)) return prop.designSheetPrompt;
  if (prop.category === "character") {
    return isIdentitySheetPrompt(prop.designSheetPrompt)
      ? prop.designSheetPrompt
      : getCharacterDesignSheetPrompt(
          { name: prop.name, description: prop.description, csvDescription: prop.csvDescription },
          genre,
          styleKeyword
        );
  }
  return prop.designSheetPrompt.includes(prop.description)
    ? prop.designSheetPrompt
    : `${prop.designSheetPrompt}${prop.description ? ` ${prop.description}` : ""}`;
}

export default function PropListView({
  props,
  genre,
  styleKeyword,
  projectId,
  customApiKey,
  onGenerateImage,
  onSetReferenceImages,
  onUpdateProp,
  onSaveName,
  title,
  accentColor = "cyan",
  isIpToVideo = false,
  sessionId,
  isEasyMode: isEasyModeProp,
  onToggleEasyMode,
  suggestedStartingImages,
  customTemplates,
  onAddToTemplates,
  onDeleteCustomTemplate,
  onDeleteProp,
  masterCharacters,
  onLinkMasterCharacter,
  onPromoteToSeriesMaster,
  isPromoting,
  onTryResolveSeriesIdentitySheet,
  onCreateFromPrompt,
  isCreatingFromPrompt = false,
  createDraftLabel,
  createDraftPlaceholder,
}: PropListViewProps) {
  const { t } = useLanguage();
  const resolvedTitle = title ?? t("propdesigner_title");
  const [isDraftOpen, setIsDraftOpen] = useState(false);
  const [draftPrompt, setDraftPrompt] = useState("");

  // Sort props: Protagonist first, then other defaults, then variants
  const sortedProps = useMemo(() => {
    const rolePriority = (p: Prop): number => {
      if (!p.isVariant && p.role?.toLowerCase().includes("protagonist")) return 0;
      if (!p.isVariant) return 1;
      return 2;
    };
    return [...props].sort((a, b) => rolePriority(a) - rolePriority(b));
  }, [props]);

  // Map each variant to its matched base character (for display + auto-link)
  const variantBaseMap = useMemo(() => {
    const baseCharacters = props.filter(p => !p.isVariant && p.category === 'character');
    const map = new Map<string, Prop>();
    props.forEach(variant => {
      if (!variant.isVariant || variant.category !== 'character') return;
      const base = matchBaseCharacter(variant, baseCharacters);
      if (base) map.set(variant.id, base);
    });
    return map;
  }, [props]);

  // Easy Mode state — controlled by parent if isEasyModeProp is provided.
  // Forced off for IP→영상: with Template Reference removed there, every
  // isEasyMode-gated behavior below (card click-to-select, the "template
  // applied" badge, the prompt box's alternate styling) would otherwise still
  // fire despite having nothing left to actually do — this is a single choke
  // point so none of those sites need their own isIpToVideo check.
  const [isEasyModeLocal, setIsEasyModeLocal] = useState(true);
  const isEasyMode = isIpToVideo ? false : (isEasyModeProp !== undefined ? isEasyModeProp : isEasyModeLocal);

  // Active prop for mannequin template panel
  const [activePropId, setActivePropId] = useState<string | null>(null);
  const [isTemplateModalOpen, setIsTemplateModalOpen] = useState(false);
  const activeProp = useMemo(
    () => props.find((p) => p.id === activePropId),
    [props, activePropId],
  );
  const [dismissedAutoReferences, setDismissedAutoReferences] = useState<Record<string, string[]>>({});

  // Per-prop toggle for the Advanced Settings section (Character Master, Starting Ref, Save Template)
  const [advancedOpenIds, setAdvancedOpenIds] = useState<Set<string>>(new Set());
  const toggleAdvancedOpen = (propId: string) => {
    setAdvancedOpenIds((prev) => {
      const next = new Set(prev);
      if (next.has(propId)) next.delete(propId);
      else next.add(propId);
      return next;
    });
  };

  // Per-prop selected template paths (for mannequin panel)
  // Pre-populate with top 2 suggestions; user can adjust via TemplateImageModal
  const [startingImages, setStartingImages] = useState<Record<string, string[]>>(() => {
    if (!suggestedStartingImages) return {};
    const initial: Record<string, string[]> = {};
    for (const [propId, paths] of Object.entries(suggestedStartingImages)) {
      initial[propId] = paths.slice(0, 2);
    }
    return initial;
  });

  // When suggestions change (e.g. new props detected), seed any prop not yet touched
  useEffect(() => {
    if (!suggestedStartingImages) return;
    setStartingImages((prev) => {
      const next = { ...prev };
      for (const [propId, paths] of Object.entries(suggestedStartingImages)) {
        if (!next[propId] || next[propId].length === 0) {
          next[propId] = paths.slice(0, 2);
        }
      }
      return next;
    });
  }, [suggestedStartingImages]);

  // Declared before the job-update handler below, which reads it on every
  // completion to check the prop still exists.
  const propsRef = useRef(props);
  useEffect(() => {
    propsRef.current = props;
  }, [props]);

  // Auto-apply each base character's design sheet to their name-matched variants
  useEffect(() => {
    const baseCharacters = props.filter(
      p => !p.isVariant && p.category === 'character' && p.designSheetImageUrl
    );
    if (baseCharacters.length === 0) return;

    props.forEach(variant => {
      if (!variant.isVariant || variant.category !== 'character') return;

      // Bind to the single matched base — no per-render accumulation of every
      // character's sheet into the stack.
      const base = matchBaseCharacter(variant, baseCharacters);
      if (!base) return;

      const baseUrl = base.designSheetImageUrl!;
      if (variant.referenceImages?.includes(baseUrl)) return;
      if (dismissedAutoReferences[variant.id]?.includes(baseUrl)) return;

      onSetReferenceImages(variant.id, [baseUrl, ...(variant.referenceImages || [])]);
    });
  }, [props, onSetReferenceImages, dismissedAutoReferences]);

  // Job statuses from orchestrator (real-time updates)
  const [jobStatuses, setJobStatuses] = useState<Record<string, PropJobStatus>>({});
  const [jobIds, setJobIds] = useState<Record<string, string>>({});
  // Error message for the most recent failed job per prop — surfaced as a tooltip on
  // the failed badge, since "생성 실패" alone doesn't say whether it's a content
  // policy block (won't succeed on retry) or a transient provider error (will).
  const [jobErrors, setJobErrors] = useState<Record<string, string>>({});
  
  // Batch generation state
  const [isBatchGenerating, setIsBatchGenerating] = useState(false);
  const [batchProgress, setBatchProgress] = useState<{ completed: number; total: number } | null>(null);

  // Exact prompt submitted per prop, so the completion handler persists the prompt
  // that actually produced the image — not a possibly-stale value read from `props`
  // (which caused the identity prompt to revert to a legacy one after refresh, #547).
  const submittedPromptsRef = useRef<Record<string, string>>({});

  // Async orchestrator hook
  const orchestrator = usePropImageOrchestrator({
    projectId: projectId || "",
    customApiKey,
    onPropUpdate: useCallback((update: PropUpdate) => {
      // Update job status from real-time Firestore updates
      setJobStatuses((prev) => ({ ...prev, [update.propId]: update.status }));
      if (update.status === "failed" && update.error) {
        setJobErrors((prev) => ({ ...prev, [update.propId]: update.error! }));
      } else if (update.status !== "failed") {
        setJobErrors((prev) => {
          if (!(update.propId in prev)) return prev;
          const next = { ...prev };
          delete next[update.propId];
          return next;
        });
      }

      // Always forward style fields when present
      const styleFields: Partial<Prop> = {};
      if (update.styleScore !== undefined) styleFields.styleScore = update.styleScore;
      if (update.stylePass !== undefined) styleFields.stylePass = update.stylePass;
      if (update.styleDrift !== undefined) styleFields.styleDrift = update.styleDrift;
      if (update.styleReason !== undefined) styleFields.styleReason = update.styleReason;
      if (update.styleAttempt !== undefined) styleFields.styleAttempt = update.styleAttempt;
      if (update.styleAnchorsUsed !== undefined) styleFields.styleAnchorsUsed = update.styleAnchorsUsed;
      if (update.styleAttempts !== undefined) styleFields.styleAttempts = update.styleAttempts;
      if (update.runId !== undefined) styleFields.runId = update.runId;
      if (Object.keys(styleFields).length > 0) {
        onUpdateProp(update.propId, styleFields);
      }

      // If completed, update the prop with the new image URL — but only while the
      // prop still exists.
      //
      // `usePropImageOrchestrator` carries none of the standard orchestrator
      // guards (no initialSnapshotRef, no processedJobIdsRef), so Firestore's
      // immediate initial snapshot replays the latest job of every prop on every
      // mount, completed ones included. The job document outlives the prop —
      // nothing deletes it — so for a prop the director deleted after generating
      // it, the replayed completion ran `updatePropDesignSheetImage`, whose
      // `setDoc(..., { merge: true })` *creates* a missing document. The deleted
      // prop came back on the next stage load as a nameless ghost holding only
      // the four fields that write touches, `pushedToAssets: true` among them, so
      // it reappeared in the asset sidebar with no name and no master link.
      //
      // Read through the ref, not the `props` closure, which is stale here for
      // exactly the reason the prompt below is also read from a ref.
      const propStillExists = propsRef.current.some((p) => p.id === update.propId);
      if (update.status === "completed" && update.imageUrl && propStillExists) {
        onUpdateProp(update.propId, {
          designSheetImageUrl: update.imageUrl,
          ...(update.headlessImageUrl ? { headlessSheetImageUrl: update.headlessImageUrl } : {}),
          isGenerating: false,
          pushedToAssets: true,
          identitySheetSource: "local"
        });
        // Persist image URL + the prompt that produced it on EVERY completion so it
        // survives page refresh. Use the exact submitted prompt (from the ref) rather
        // than reading `props`, which can be stale at completion time and would write
        // back a legacy prompt, making the identity sheet revert on reload (#547).
        if (projectId) {
          const existingProp = props.find(p => p.id === update.propId);
          const promptToPersist = submittedPromptsRef.current[update.propId] ?? existingProp?.designSheetPrompt ?? "";
          console.log("[SHEETDBG] persist", {
            propId: update.propId,
            fromRef: submittedPromptsRef.current[update.propId] ? "ref" : "props-fallback",
            refHead: (submittedPromptsRef.current[update.propId] ?? "(none)").slice(0, 120),
            propsHead: (existingProp?.designSheetPrompt ?? "(none)").slice(0, 120),
            persistedIsIdentity: isIdentitySheetPrompt(promptToPersist),
          });
          updatePropDesignSheetImage(projectId, update.propId, update.imageUrl, promptToPersist).catch(console.error);
        }
      }
      
      // If failed, mark as not generating
      if (update.status === "failed" || update.status === "cancelled") {
        onUpdateProp(update.propId, { isGenerating: false });
      }
      
      // Update batch progress if batch generating
      if (isBatchGenerating) {
        const completedCount = Object.values(jobStatuses).filter(
          (s) => s === "completed" || s === "failed" || s === "cancelled"
        ).length;
        setBatchProgress((prev) => prev ? { ...prev, completed: completedCount } : null);
        
        // Check if batch is complete
        if (completedCount >= (batchProgress?.total || 0)) {
          setIsBatchGenerating(false);
          setBatchProgress(null);
        }
      }
    }, [onUpdateProp, isBatchGenerating, batchProgress, jobStatuses, props, projectId]),
  });

  // Editable prompts per prop (keyed by prop id)
  const [editablePrompts, setEditablePrompts] = useState<Record<string, string>>(() => {
    const initial: Record<string, string> = {};
    sortedProps.forEach((prop) => {
      initial[prop.id] = computeSeededPrompt(prop, genre, styleKeyword);
    });
    return initial;
  });

  // Tracks the master link per prop so we can detect a link/unlink and force the
  // editable prompt to re-seed from the (now rebuilt) designSheetPrompt — the
  // sync effect below otherwise never overwrites an existing editable value.
  const prevMasterByPropRef = useRef<Record<string, string | undefined>>({});

  useEffect(() => {
    setEditablePrompts((prev) => {
      const next = { ...prev };
      let changed = false;
      const currentIds = new Set(sortedProps.map((prop) => prop.id));

      sortedProps.forEach((prop) => {
        const seededPrompt = computeSeededPrompt(prop, genre, styleKeyword);

        // A changed master link means the master handler just replaced the
        // description and rebuilt designSheetPrompt — re-seed the editable box so
        // generation sends the current prompt, not a stale pre-link one.
        const masterChanged = prevMasterByPropRef.current[prop.id] !== prop.masterCharacterId;
        prevMasterByPropRef.current[prop.id] = prop.masterCharacterId;

        if (next[prop.id] === undefined || masterChanged) {
          if (next[prop.id] !== seededPrompt) {
            next[prop.id] = seededPrompt;
            changed = true;
          }
        }
      });

      Object.keys(next).forEach((propId) => {
        if (currentIds.has(propId)) return;
        delete next[propId];
        delete prevMasterByPropRef.current[propId];
        changed = true;
      });

      return changed ? next : prev;
    });
  }, [sortedProps, genre, styleKeyword]);

  // Track which prop is currently generating
  const [activeLoadingId, setActiveLoadingId] = useState<string | null>(null);

  // Inline editing state for prop name
  const [editingPropId, setEditingPropId] = useState<string | null>(null);
  const [editDraftName, setEditDraftName] = useState("");

  const startEditProp = useCallback((prop: Prop) => {
    setEditingPropId(prop.id);
    setEditDraftName(prop.name);
  }, []);

  const cancelEditProp = useCallback(() => {
    setEditingPropId(null);
  }, []);

  const saveEditProp = useCallback(async (propId: string) => {
    const newName = editDraftName.trim();
    if (!newName) return;
    setEditingPropId(null);
    await onSaveName(propId, newName);
  }, [editDraftName, onSaveName]);

  // File input refs for each prop
  const fileInputRefs = useRef<Record<string, HTMLInputElement | null>>({});
  // Cache for resolved reference images (URL/path -> data URL)
  const referenceImageCacheRef = useRef<Map<string, string>>(new Map());

  const blobToDataUrl = useCallback((blob: Blob) => {
    return new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as string);
      reader.onerror = () => reject(reader.error);
      reader.readAsDataURL(blob);
    });
  }, []);

  const resolveReferenceImages = useCallback(async (images: string[]) => {
    const isUrlLike = (value: string) =>
      value.startsWith("http://") ||
      value.startsWith("https://") ||
      value.startsWith("/") ||
      value.startsWith("blob:");

    const resolved = await Promise.all(
      images.map(async (img) => {
        if (!img) return null;
        if (img.startsWith("data:image/")) return img;
        if (!isUrlLike(img)) return img;

        const cached = referenceImageCacheRef.current.get(img);
        if (cached) return cached;

        try {
          const response = await fetch(img);
          if (!response.ok) {
            console.warn("[PropListView] Failed to fetch reference image:", img, response.status);
            return null;
          }
          const blob = await response.blob();
          const dataUrl = await blobToDataUrl(blob);
          referenceImageCacheRef.current.set(img, dataUrl);
          return dataUrl;
        } catch (error) {
          console.warn("[PropListView] Failed to resolve reference image:", img, error);
          return null;
        }
      })
    );

    return resolved.filter((img): img is string => Boolean(img));
  }, [blobToDataUrl]);

  // Handle Easy Mode toggle
  const toggleEasyMode = useCallback(
    (enabled: boolean) => {
      setIsEasyModeLocal(enabled);
      onToggleEasyMode?.(enabled);
      if (enabled) {
        // Apply Easy Mode Template
        const newPrompts: Record<string, string> = {};
        sortedProps.forEach((prop) => {
          if (prop.masterCharacterId) {
            // Linked to a character master: keep its description-only prompt as-is —
            // Easy Mode's structured template isn't populated from master data and
            // would contradict the master-seeded description.
            console.log("[PromptDebug] EasyMode toggle: SKIP (linked to master)", {
              propId: prop.id,
              propName: prop.name,
              masterCharacterId: prop.masterCharacterId,
              keptPrompt: editablePrompts[prop.id] ?? prop.designSheetPrompt ?? "",
              description: prop.description ?? "",
            });
            return;
          }
          if (isDirectorAuthoredPrompt(prop)) {
            // Same reasoning as the master-link skip above: a prompt the
            // director wrote in Korean is not a template to be regenerated.
            return;
          }
          if (prop.category === "character") {
            newPrompts[prop.id] = getEasyModeCharacterPrompt(prop, genre);
            console.log("[PromptDebug] EasyMode toggle: BUILD (not linked)", {
              propId: prop.id,
              propName: prop.name,
              description: prop.description ?? "",
              easyModePrompt: newPrompts[prop.id],
            });
          } else {
            newPrompts[prop.id] = getObjectDesignSheetPrompt(prop, genre, styleKeyword);
          }
        });
        setEditablePrompts(newPrompts);

        // Seed starting images from suggestions (only for chars without existing selection)
        setStartingImages((prev) => {
          const next = { ...prev };
          sortedProps.forEach((prop) => {
            if (prop.category === "character" && !next[prop.id]?.length) {
              next[prop.id] = suggestedStartingImages?.[prop.id] ||
                getSuggestedTemplates(prop);
            }
          });
          return next;
        });

        // Set first character as active in the template panel
        const firstChar = sortedProps.find((p) => p.category === "character");
        if (firstChar) setActivePropId(firstChar.id);
      } else {
        // Revert to default prompts
        const defaultPrompts: Record<string, string> = {};
        sortedProps.forEach((prop) => {
          if (isDirectorAuthoredPrompt(prop)) {
            defaultPrompts[prop.id] = prop.designSheetPrompt;
            return;
          }
          const desc = prop.description ? ` ${prop.description}` : "";
          defaultPrompts[prop.id] = prop.designSheetPrompt.includes(prop.description)
            ? prop.designSheetPrompt
            : `${prop.designSheetPrompt}${desc}`;
        });
        setEditablePrompts(defaultPrompts);
      }
    },
    [sortedProps, genre, styleKeyword, onToggleEasyMode]
  );

  // Handle prompt change
  const handlePromptChange = useCallback((propId: string, value: string) => {
    setEditablePrompts((prev) => ({ ...prev, [propId]: value }));
  }, []);

  // === Prompt translation (#803 write side, #804 read side) ===

  const { save: translatePromptOnSave } = useTranslateOnSave();
  // One instance for the whole list, not one per card — the observer and the
  // request batching are shared.
  const promptReading = usePromptReadingTranslation(projectId ?? null);

  // A committed edit has to be readable by `handleGenerate` before React has
  // flushed the state that carries it, so both the prompts and the props are
  // mirrored into refs.
  const editablePromptsRef = useRef(editablePrompts);
  useEffect(() => {
    editablePromptsRef.current = editablePrompts;
  }, [editablePrompts]);

  // In-flight KO->EN commits, keyed by prop id. Generation awaits the entry for
  // the prop it is about to submit.
  const pendingPromptCommitsRef = useRef<Map<string, Promise<void>>>(new Map());

  /**
   * Apply a settled prompt edit. `prompt` is canonical (what reaches the
   * provider); `sourceKo` is the Korean it was translated from, or null to
   * clear a source left by an earlier translated edit.
   */
  const applyPromptEdit = useCallback(
    (propId: string, prompt: string, sourceKo: string | null) => {
      editablePromptsRef.current = { ...editablePromptsRef.current, [propId]: prompt };
      setEditablePrompts((prev) => ({ ...prev, [propId]: prompt }));
      onUpdateProp(propId, {
        designSheetPrompt: prompt,
        designSheetPromptSourceKo: sourceKo ?? "",
      });
      // Persist immediately rather than waiting for the stage's snapshot save:
      // a prompt edit on a prop with no generated sheet yet has no other route
      // to Firestore, and would be lost on reload.
      if (projectId) {
        updatePropDesignSheetPrompt(projectId, propId, prompt, sourceKo).catch((error) =>
          console.error("[PropDesigner] Failed to persist prompt edit:", error)
        );
      }
    },
    [onUpdateProp, projectId]
  );

  /**
   * Commit a prompt edit, translating Korean to English first. Returns the
   * canonical prompt so a caller that generates in the same gesture need not
   * re-read state.
   */
  const commitPromptEdit = useCallback(
    async (propId: string, text: string): Promise<string> => {
      const existingKo = propsRef.current.find((p) => p.id === propId)?.designSheetPromptSourceKo;
      const isKorean = containsHangul(text);
      // Nothing settled: an unchanged English box on a prop that carries no
      // Korean source to clear. Blur fires on every focus-out, so without this
      // an ordinary tab-through would write to Firestore.
      if (!isKorean && text === editablePromptsRef.current[propId] && !existingKo) {
        return text;
      }

      const commit = (async () => {
        let finalValue = text;
        let sourceKo: string | null = null;
        // The hook short-circuits non-Korean input, but checking here keeps an
        // ordinary English edit fully synchronous.
        if (isKorean && projectId) {
          const result = await translatePromptOnSave(text, "image", projectId);
          finalValue = result.finalValue;
          sourceKo = result.sourceKo;
        }
        applyPromptEdit(propId, finalValue, sourceKo);
        return finalValue;
      })();

      const settled = commit.then(() => {}).catch(() => {}).finally(() => {
        if (pendingPromptCommitsRef.current.get(propId) === settled) {
          pendingPromptCommitsRef.current.delete(propId);
        }
      });
      pendingPromptCommitsRef.current.set(propId, settled);

      return commit;
    },
    [projectId, translatePromptOnSave, applyPromptEdit]
  );

  /**
   * "Keep Korean" (#803): writes the Korean source back as the canonical prompt
   * and clears the stored source. The Korean then goes to the provider as-is —
   * that is the director's explicit override. `isDirectorAuthoredPrompt` still
   * recognises it (via the Hangul check), so the identity-sheet rebuild leaves
   * it alone.
   */
  const keepKoreanPrompt = useCallback(
    (propId: string) => {
      const koreanValue = propsRef.current.find((p) => p.id === propId)?.designSheetPromptSourceKo;
      if (!koreanValue) return;
      applyPromptEdit(propId, koreanValue, null);
    },
    [applyPromptEdit]
  );

  // Handle file upload for reference images
  const handleFileUpload = useCallback(
    (propId: string, e: React.ChangeEvent<HTMLInputElement>) => {
      const files = e.target.files;
      if (!files || files.length === 0) return;

      const prop = props.find((p) => p.id === propId);
      const currentRefs = [...(prop?.referenceImages || [])];

      const promises = Array.from(files).map((file: File) => {
        return new Promise<string>((resolve) => {
          const reader = new FileReader();
          reader.onload = (event) => resolve(event.target?.result as string);
          reader.readAsDataURL(file);
        });
      });

      Promise.all(promises).then((base64s) => {
        onSetReferenceImages(propId, [...currentRefs, ...base64s]);
      });

      if (e.target) e.target.value = "";
    },
    [props, onSetReferenceImages]
  );

  // Remove a reference image
  const removeReference = useCallback(
    (propId: string, refIdx: number) => {
      const prop = props.find((p) => p.id === propId);
      const removedRef = prop?.referenceImages?.[refIdx];
      const currentRefs = (prop?.referenceImages || []).filter((_, idx) => idx !== refIdx);
      if (removedRef) {
        setDismissedAutoReferences((prev) => ({
          ...prev,
          [propId]: [...new Set([...(prev[propId] || []), removedRef])],
        }));
      }
      onSetReferenceImages(propId, currentRefs);
    },
    [props, onSetReferenceImages]
  );

  // Handle generate button click - uses async orchestrator when projectId is available
  const handleGenerate = useCallback(
    async (propId: string, options: { force?: boolean } = {}) => {
      // A character linked to a series master with an already-promoted
      // identity sheet — its own, if a variant (#842) — adopts that sheet
      // instead of generating, unless `force` is set (explicit "regenerate
      // anyway"), #837.
      if (!options.force && onTryResolveSeriesIdentitySheet) {
        const resolved = await onTryResolveSeriesIdentitySheet(propId);
        if (resolved) return;
      }

      // A Korean edit for this prop may still be round-tripping. Awaiting it is
      // what keeps the pre-edit prompt — or the Korean itself — from reaching
      // the provider.
      await pendingPromptCommitsRef.current.get(propId);

      // Read through the refs: the commit above wrote the translated prompt
      // there before React flushed the state this callback closed over.
      const currentProps = propsRef.current;
      const prop = currentProps.find((p) => p.id === propId);
      if (!prop) return;

      const promptFromBox = editablePromptsRef.current[propId];
      const promptFromProp = prop.designSheetPrompt;
      let prompt = promptFromBox || promptFromProp || "";
      const wasIdentityBeforeUpgrade = isIdentitySheetPrompt(prompt);
      const seriesSheetUrl = prop.masterCharacterId
        ? masterCharacters?.find((m) => m.id === prop.masterCharacterId)?.identitySheetRef || undefined
        : undefined;
      const identityAnchorUrl = resolveIdentityAnchor(
        prop,
        currentProps,
        seriesSheetUrl,
        resolveOwnVariantSheet(prop, masterCharacters)
      );
      // Safety net: any character prompt that isn't already an identity sheet — a
      // legacy 3-view prompt, or a raw master-appearance seed on a linked character —
      // is upgraded to the #547 identity sheet at generate time, so existing/linked
      // characters don't need to be re-detected or re-linked.
      // Never rebuild over hand-written direction — an LLM round-trip of the
      // sheet prose does not reproduce the identity marker, so a translated
      // Korean prompt looks "legacy" to `isIdentitySheetPrompt` and would be
      // discarded here. `prompt` is checked too, in case a translation failed
      // and left Korean in the box without setting a source.
      const directorAuthored = isDirectorAuthoredPrompt(prop) || containsHangul(prompt);
      if (prop.category === "character" && !isIdentitySheetPrompt(prompt) && !directorAuthored) {
        prompt = getCharacterDesignSheetPrompt(
          { name: prop.name, description: prop.description, csvDescription: prop.csvDescription },
          genre,
          styleKeyword,
          Boolean(identityAnchorUrl)
        );
        // Reflect the upgraded prompt in the editable box so it doesn't show the
        // legacy text this session, and so a manual edit starts from the identity one.
        editablePromptsRef.current = { ...editablePromptsRef.current, [propId]: prompt };
        setEditablePrompts((prev) => ({ ...prev, [propId]: prompt }));
      }

      console.log("[SHEETDBG] generate", {
        propId,
        name: prop.name,
        category: prop.category,
        isVariant: prop.isVariant,
        masterCharacterId: prop.masterCharacterId || "(none)",
        boxPrompt: (promptFromBox ?? "(undefined)").slice(0, 120),
        propPrompt: (promptFromProp ?? "(undefined)").slice(0, 120),
        wasIdentityBeforeUpgrade,
        didUpgrade: prop.category === "character" && !wasIdentityBeforeUpgrade,
        finalPromptHead: prompt.slice(0, 120),
        finalIsIdentity: isIdentitySheetPrompt(prompt),
      });

      // Record the exact prompt we're about to submit so the completion handler
      // persists it verbatim (survives refresh regardless of `props` timing).
      submittedPromptsRef.current[propId] = prompt;


      // Merge starting images (mannequin templates) with manual reference images.
      // The rofan mannequins are multi-view reference sheets (front/back/face/hands),
      // used in Easy Mode to anchor the character's style, proportions, and outfit.
      // NOTE: their 4-view layout can pull the output away from the #547 identity
      // sheet's 7+6 turnaround — Easy Mode (mannequin) vs Advanced (prompt-only) is a
      // clean A/B for whether the reference helps or fights the layout.
      const isCharacterProp = prop.category === "character";
      const startingRefs = (isEasyMode && isCharacterProp) ? (startingImages[propId] || []) : [];
      // The identity anchor is pulled OUT of the generic reference stack and sent in
      // its own bucket — in the stack the backend labels it "reproduce the subject
      // faithfully", which says nothing about it being the canonical identity.
      // User uploads lead the remaining stack so they land at init[0] — the
      // composition anchor. The mannequin template is a generic pose scaffold and
      // goes last, so it can't dominate appearance and turn distinct characters into
      // look-alikes.
      const ownRefs = (prop.referenceImages || []).filter((r) => r !== identityAnchorUrl);
      const mergedRefs = [...ownRefs, ...startingRefs];
      const resolvedRefs = mergedRefs.length > 0 ? await resolveReferenceImages(mergedRefs) : [];
      // An http(s) anchor is handed to the submit route verbatim — it already
      // passes URLs straight through (`prop-design/orchestrator/submit/route.ts:132`),
      // so converting it here buys nothing and costs everything: the fetch is
      // cross-origin against CloudFront, which serves no `Access-Control-Allow-Origin`,
      // so `resolveReferenceImages` caught the CORS failure, returned null, and the
      // anchor was silently dropped from every generation.
      const resolvedIdentity = identityAnchorUrl
        ? identityAnchorUrl.startsWith("http")
          ? [identityAnchorUrl]
          : await resolveReferenceImages([identityAnchorUrl])
        : [];
      console.log("[SHEETDBG] refs", {
        propId,
        isEasyMode,
        mannequinRefs: startingRefs.length,
        manualRefs: ownRefs.length,
        identityAnchors: resolvedIdentity.length,
        totalResolved: resolvedRefs.length,
      });

      // Use async orchestrator if projectId is available
      if (projectId && orchestrator) {
        try {
          // Clear old job status and ID to ensure clean state
          setJobStatuses((prev) => {
            const updated = { ...prev };
            delete updated[propId];
            return updated;
          });
          setJobIds((prev) => {
            const updated = { ...prev };
            delete updated[propId];
            return updated;
          });

          // Mark as generating and persist the exact prompt we're submitting, so a
          // reload/regenerate re-seeds the identity-sheet prompt instead of a stale
          // pre-existing one (#547). Without this the good prompt only lived in the
          // editable box and was lost on reload/mode-switch.
          onUpdateProp(propId, { isGenerating: true, designSheetPrompt: prompt });
          setJobStatuses((prev) => ({ ...prev, [propId]: "pending" as PropJobStatus }));

          const result = await orchestrator.submitJob({
            propId,
            propName: prop.name,
            category: prop.category,
            prompt,
            genre,
            styleKeyword,
            referenceImages: resolvedRefs.length > 0 ? resolvedRefs : undefined,
            identityAnchorImages: resolvedIdentity.length > 0 ? resolvedIdentity : undefined,
            aspectRatio: "16:9",
          });

          if (result.success && result.jobId) {
            setJobIds((prev) => ({ ...prev, [propId]: result.jobId! }));
          } else {
            // Submission failed
            setJobStatuses((prev) => ({ ...prev, [propId]: "failed" as PropJobStatus }));
            onUpdateProp(propId, { isGenerating: false });
            console.error("Failed to submit prop design job:", result.error);
          }
        } catch (error) {
          console.error("Error submitting prop design job:", error);
          setJobStatuses((prev) => ({ ...prev, [propId]: "failed" as PropJobStatus }));
          onUpdateProp(propId, { isGenerating: false });
        }
      } else {
        // Fallback to sync generation (legacy)
        setActiveLoadingId(propId);
        try {
          await onGenerateImage(
            propId,
            prompt,
            resolvedRefs.length > 0 ? resolvedRefs : prop.referenceImages
          );
        } finally {
          setActiveLoadingId(null);
        }
      }
    },
    [
      // `props` and `editablePrompts` are deliberately absent: both are read
      // through refs so a just-committed translation is visible here, and
      // keeping them as deps would only churn this callback's identity.
      onGenerateImage,
      projectId,
      orchestrator,
      genre,
      styleKeyword,
      onUpdateProp,
      isEasyMode,
      startingImages,
      resolveReferenceImages,
      onTryResolveSeriesIdentitySheet,
      masterCharacters,
    ]
  );

  // Handle batch generation for all props without images
  const handleBatchGenerate = useCallback(async () => {
    if (!projectId || !orchestrator) {
      console.error("Batch generation requires projectId");
      return;
    }

    // Any Korean edit still round-tripping must settle before prompts are read,
    // or the batch submits pre-edit text (or the Korean itself) to the provider.
    await Promise.all(Array.from(pendingPromptCommitsRef.current.values()));

    // Filter props that don't have images yet
    const propsWithoutImages = propsRef.current.filter((p) => !p.designSheetImageUrl && !p.designSheetImageBase64);

    // Characters linked to a series master with a promoted identity sheet —
    // own token, for a variant (#842) — adopt that sheet and drop out of the
    // batch, otherwise a fresh episode re-rolls a new face for every
    // character the series has already fixed (#837). Runs before the batch is
    // built, so no job is submitted for them.
    const adoptedPropIds = new Set<string>();
    if (onTryResolveSeriesIdentitySheet) {
      const adoptions = await Promise.all(
        propsWithoutImages.map(async (p) => ({
          propId: p.id,
          adopted: await onTryResolveSeriesIdentitySheet(p.id),
        }))
      );
      adoptions.forEach(({ propId, adopted }) => {
        if (adopted) adoptedPropIds.add(propId);
      });
    }

    const propsToGenerate = propsWithoutImages.filter((p) => !adoptedPropIds.has(p.id));

    if (propsToGenerate.length === 0) {
      return;
    }

    setIsBatchGenerating(true);
    setBatchProgress({ completed: 0, total: propsToGenerate.length });

    // Mark all as pending
    const initialStatuses: Record<string, PropJobStatus> = {};
    propsToGenerate.forEach((p) => {
      initialStatuses[p.id] = "pending";
      onUpdateProp(p.id, { isGenerating: true });
    });
    setJobStatuses((prev) => ({ ...prev, ...initialStatuses }));

    try {
      const jobs = await Promise.all(
        propsToGenerate.map(async (prop) => {
          const isCharacterProp = prop.category === "character";
          const startingRefs = (isEasyMode && isCharacterProp) ? (startingImages[prop.id] || []) : [];
          // Identity anchor goes in its own bucket; own refs first (init[0]
          // composition anchor), mannequin pose scaffold last.
          const seriesSheetUrl = prop.masterCharacterId
            ? masterCharacters?.find((m) => m.id === prop.masterCharacterId)?.identitySheetRef || undefined
            : undefined;
          const identityAnchorUrl = resolveIdentityAnchor(
            prop,
            propsRef.current,
            seriesSheetUrl,
            resolveOwnVariantSheet(prop, masterCharacters)
          );
          const ownRefs = (prop.referenceImages || []).filter((r) => r !== identityAnchorUrl);
          const mergedRefs = [...ownRefs, ...startingRefs];
          const resolvedRefs = mergedRefs.length > 0 ? await resolveReferenceImages(mergedRefs) : [];
          // Same CORS-avoiding passthrough as the single-generate path above.
          const resolvedIdentity = identityAnchorUrl
            ? identityAnchorUrl.startsWith("http")
              ? [identityAnchorUrl]
              : await resolveReferenceImages([identityAnchorUrl])
            : [];
          return {
            propId: prop.id,
            propName: prop.name,
            category: prop.category as 'character' | 'object',
            prompt: editablePromptsRef.current[prop.id] || prop.designSheetPrompt || "",
            genre,
            styleKeyword,
            referenceImages: resolvedRefs.length > 0 ? resolvedRefs : undefined,
            identityAnchorImages: resolvedIdentity.length > 0 ? resolvedIdentity : undefined,
            aspectRatio: "16:9" as const,
          };
        })
      );

      const result = await orchestrator.submitBatch({ jobs });

      if (result.success && result.jobs) {
        const newJobIds: Record<string, string> = {};
        result.jobs.forEach((job) => {
          newJobIds[job.propId] = job.jobId;
        });
        setJobIds((prev) => ({ ...prev, ...newJobIds }));
      } else {
        console.error("Batch submission failed:", result.error);
        // Reset statuses
        propsToGenerate.forEach((p) => {
          onUpdateProp(p.id, { isGenerating: false });
        });
        setIsBatchGenerating(false);
        setBatchProgress(null);
      }
    } catch (error) {
      console.error("Error in batch generation:", error);
      propsToGenerate.forEach((p) => {
        onUpdateProp(p.id, { isGenerating: false });
      });
      setIsBatchGenerating(false);
      setBatchProgress(null);
    }
  }, [
    // `props` / `editablePrompts` read through refs — see `handleGenerate`.
    projectId,
    orchestrator,
    genre,
    styleKeyword,
    onUpdateProp,
    isEasyMode,
    startingImages,
    resolveReferenceImages,
    onTryResolveSeriesIdentitySheet,
    masterCharacters,
  ]);

  // Handle retry for failed jobs
  const handleRetry = useCallback(
    async (propId: string) => {
      const jobId = jobIds[propId];
      if (!jobId || !orchestrator) {
        // If no job ID, just regenerate
        await handleGenerate(propId);
        return;
      }

      // Clear failed status and regenerate
      setJobStatuses((prev) => ({ ...prev, [propId]: "pending" as PropJobStatus }));
      await handleGenerate(propId);
    },
    [jobIds, orchestrator, handleGenerate]
  );

  // Handle cancel for in-progress jobs
  const handleCancel = useCallback(
    async (propId: string) => {
      const jobId = jobIds[propId];
      if (!jobId || !orchestrator) return;

      try {
        const result = await orchestrator.cancelJob({ jobId });
        if (result.success) {
          setJobStatuses((prev) => ({ ...prev, [propId]: "cancelled" as PropJobStatus }));
          onUpdateProp(propId, { isGenerating: false });
        }
      } catch (error) {
        console.error("Error cancelling job:", error);
      }
    },
    [jobIds, orchestrator, onUpdateProp]
  );

  // Download generated image (handles cross-origin S3 URLs via proxy)
  const downloadImage = useCallback(async (url: string, name: string) => {
    try {
      // Use image-proxy for cross-origin S3/CloudFront URLs to avoid CORS issues
      const proxyUrl = `/api/image-proxy?url=${encodeURIComponent(url)}`;
      const response = await fetch(proxyUrl);
      
      if (!response.ok) {
        throw new Error(`Proxy failed: ${response.status}`);
      }
      
      const data = await response.json();
      
      // Convert base64 to blob
      const base64Data = data.base64;
      const contentType = data.contentType || 'image/png';
      const byteCharacters = atob(base64Data);
      const byteNumbers = new Array(byteCharacters.length);
      for (let i = 0; i < byteCharacters.length; i++) {
        byteNumbers[i] = byteCharacters.charCodeAt(i);
      }
      const byteArray = new Uint8Array(byteNumbers);
      const blob = new Blob([byteArray], { type: contentType });
      
      const blobUrl = URL.createObjectURL(blob);

      const link = document.createElement("a");
      link.href = blobUrl;
      const safeName = name.replace(/[^a-zA-Z0-9\s_]/g, "").replace(/\s+/g, "_");
      // Use correct extension based on content type
      const extension = contentType.includes('jpeg') ? 'jpg' : 'png';
      link.download = `${safeName}.${extension}`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);

      // Clean up blob URL
      URL.revokeObjectURL(blobUrl);
    } catch (error) {
      console.error("Failed to download image:", error);
      // Fallback: open in new tab
      window.open(url, "_blank");
    }
  }, []);

  // Which sheet variant each prop is showing. Absent = the head-cropped variant when one exists,
  // so the second pass is visible without hunting for it; this tracks the opt-OUT back to the
  // original. The original is never deleted — the toggle always has somewhere to go back to.
  const [showOriginal, setShowOriginal] = useState<Record<string, boolean>>({});

  // Get image URL for a prop
  const getImageUrl = (prop: Prop) => {
    if (prop.headlessSheetImageUrl && !showOriginal[prop.id]) {
      return prop.headlessSheetImageUrl;
    }
    return (
      prop.designSheetImageUrl ||
      (prop.designSheetImageBase64
        ? `data:image/png;base64,${prop.designSheetImageBase64}`
        : null)
    );
  };

  // IP→영상 needs the header (and its "새 캐릭터/아이템 생성" button, added below) to
  // stay visible even with zero props yet — otherwise a brand-new project would have
  // no way to create its first one now that the standalone prompt card is gone.
  if (props.length === 0 && !isIpToVideo) {
    return null;
  }

  // IP→영상 point colors (user-supplied pastel palettes — pink/rose for
  // character-section accents, cyan/blue for item-section accents). Flat
  // pastels read as washed-out on these dark gray-800 cards, but a fully
  // saturated version felt too intense — user asked for a middle ground:
  // still soft/light, just enough saturation to read clearly on dark bg.
  // Storyboard-based project types keep the original brand blue (#619CD1).
  const ipAccent = accentColor === "purple"
    ? { solid: "bg-[#F2807D] hover:bg-[#E06663] disabled:bg-[#F2807D]/30", text: "text-[#F2807D]", ring: "focus-visible:ring-[#F2807D] focus-visible:border-[#F2807D]", border: "border-[#F2807D]/60 border-l-2 border-l-[#F2807D]" }
    : { solid: "bg-[#5FD1D3] hover:bg-[#3FB8BA] disabled:bg-[#5FD1D3]/30", text: "text-[#5FD1D3]", ring: "focus-visible:ring-[#5FD1D3] focus-visible:border-[#5FD1D3]", border: "border-[#5FD1D3]/60 border-l-2 border-l-[#5FD1D3]" };

  return (
    <div className="w-full">
      <div className="flex gap-3 w-full items-start">
      <Card className="bg-gray-800 border-gray-700 rounded-xl shadow-lg flex-1 flex flex-col overflow-hidden min-w-0">
        {/* Section Header */}
        <div className="p-4 border-b border-gray-700 flex justify-between items-center bg-gray-800/50">
          <div>
            <h2 className={`text-xl font-bold ${isIpToVideo ? ipAccent.text : accentColor === "purple" ? "text-[#619CD1]" : "text-cyan-400"}`}>
              {resolvedTitle}
            </h2>
            <p className="text-[10px] text-gray-400 mt-0.5 uppercase tracking-wider">
              {accentColor === "purple" ? t("propdesigner_subtitle_character") : t("propdesigner_subtitle_prop")}
            </p>
          </div>
          <div className="flex items-center gap-4">
            {/* Easy Mode Toggle — hidden for IP→영상: with Template Reference removed
                there (see the isIpToVideo prop doc comment), this toggle no longer
                gates any actual behavior for that type, only a stale "template
                applied" label further down. Hiding it here, not just disabling its
                effects, avoids showing a switch that visibly does nothing. */}
            {!isIpToVideo && (
            <div className="flex items-center gap-2 bg-gray-900/50 px-3 py-1.5 rounded-full border border-gray-700">
              <span
                className={`text-[10px] font-bold uppercase tracking-wider transition-colors ${
                  isEasyMode ? "text-[#619CD1]" : "text-gray-500"
                }`}
              >
                {t("propdesigner_easy_mode")}
              </span>
              <Button
                variant="ghost"
                onClick={() => toggleEasyMode(!isEasyMode)}
                className={`relative w-8 h-4 h-auto p-0 rounded-full ${
                  isEasyMode ? "bg-[#619CD1] hover:bg-[#619CD1]" : "bg-gray-600 hover:bg-gray-600"
                }`}
              >
                <span
                  className={`absolute top-0.5 left-0.5 w-3 h-3 bg-white rounded-full transition-transform duration-200 ${
                    isEasyMode ? "translate-x-4" : "translate-x-0"
                  }`}
                />
              </Button>
            </div>
            )}

            {/* New Character/Item from Prompt (IP→영상 전용) */}
            {onCreateFromPrompt && (
              <Button
                onClick={() => setIsDraftOpen(true)}
                disabled={isDraftOpen}
                className={`h-auto rounded-full px-3 py-1.5 text-[10px] font-bold flex items-center gap-1.5 disabled:opacity-50 ${ipAccent.solid}`}
              >
                <svg
                  xmlns="http://www.w3.org/2000/svg"
                  fill="none"
                  viewBox="0 0 24 24"
                  strokeWidth={2.5}
                  stroke="currentColor"
                  className="w-3.5 h-3.5"
                >
                  <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
                </svg>
                <span>{createDraftLabel || t("propdesigner_ip_new_character")}</span>
              </Button>
            )}

            {/* Batch Generate Button */}
            {projectId && (
              <Button
                onClick={handleBatchGenerate}
                disabled={isBatchGenerating || props.every((p) => p.designSheetImageUrl || p.designSheetImageBase64)}
                className={`h-auto rounded-full px-3 py-1.5 text-[10px] font-bold flex items-center gap-1.5 disabled:opacity-50 ${isIpToVideo ? ipAccent.solid : "bg-[#619CD1] hover:bg-[#4A84BA] disabled:bg-[#619CD1]/30"}`}
                title={t("propdesigner_generate_all_missing")}
              >
                {isBatchGenerating ? (
                  <>
                    <svg
                      className="animate-spin h-3.5 w-3.5"
                      xmlns="http://www.w3.org/2000/svg"
                      fill="none"
                      viewBox="0 0 24 24"
                    >
                      <circle
                        className="opacity-25"
                        cx="12"
                        cy="12"
                        r="10"
                        stroke="currentColor"
                        strokeWidth="4"
                      />
                      <path
                        className="opacity-75"
                        fill="currentColor"
                        d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"
                      />
                    </svg>
                    <span>
                      {batchProgress
                        ? `${batchProgress.completed}/${batchProgress.total}`
                        : t("propdesigner_processing")}
                    </span>
                  </>
                ) : (
                  <>
                    <svg
                      xmlns="http://www.w3.org/2000/svg"
                      fill="none"
                      viewBox="0 0 24 24"
                      strokeWidth={2}
                      stroke="currentColor"
                      className="w-3.5 h-3.5"
                    >
                      <path
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        d="M3.75 6A2.25 2.25 0 0 1 6 3.75h2.25A2.25 2.25 0 0 1 10.5 6v2.25a2.25 2.25 0 0 1-2.25 2.25H6a2.25 2.25 0 0 1-2.25-2.25V6ZM3.75 15.75A2.25 2.25 0 0 1 6 13.5h2.25a2.25 2.25 0 0 1 2.25 2.25V18a2.25 2.25 0 0 1-2.25 2.25H6A2.25 2.25 0 0 1 3.75 18v-2.25ZM13.5 6a2.25 2.25 0 0 1 2.25-2.25H18A2.25 2.25 0 0 1 20.25 6v2.25A2.25 2.25 0 0 1 18 10.5h-2.25a2.25 2.25 0 0 1-2.25-2.25V6ZM13.5 15.75a2.25 2.25 0 0 1 2.25-2.25H18a2.25 2.25 0 0 1 2.25 2.25V18A2.25 2.25 0 0 1 18 20.25h-2.25A2.25 2.25 0 0 1 13.5 18v-2.25Z"
                      />
                    </svg>
                    <span>{t("propdesigner_generate_all")}</span>
                  </>
                )}
              </Button>
            )}

          </div>
        </div>

        {/* Content */}
        <div className="p-4 space-y-4 bg-gray-900/20">
        {isDraftOpen && (
          <div className={`bg-gray-800 border rounded-lg p-3 flex flex-col md:flex-row gap-4 shadow-sm items-start ${ipAccent.border}`}>
            {/* Left Column: empty placeholder — no image until the character/item is actually created */}
            <div className="w-full md:w-2/5 shrink-0">
              <div className="relative w-full aspect-[16/9] bg-black/60 rounded border border-gray-900 flex items-center justify-center overflow-hidden shadow-inner">
                <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1} stroke="currentColor" className="w-10 h-10 text-gray-700">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M2.25 15.75l5.159-5.159a2.25 2.25 0 0 1 3.182 0l5.159 5.159m-1.5-1.5l1.409-1.409a2.25 2.25 0 0 1 3.182 0l2.909 2.909M3 4.5h18v15H3v-15Z" />
                </svg>
              </div>
            </div>

            {/* Right Column: prompt input */}
            <div className="flex-1 min-w-0 w-full flex flex-col gap-2">
              <Textarea
                autoFocus
                value={draftPrompt}
                onChange={(e) => setDraftPrompt(e.target.value)}
                placeholder={createDraftPlaceholder}
                disabled={isCreatingFromPrompt}
                className={`w-full min-h-[80px] !text-sm bg-gray-900/60 border-gray-700 rounded-xl ${ipAccent.ring}`}
              />
              <div className="flex items-center gap-2 justify-end">
                <Button
                  onClick={() => { setIsDraftOpen(false); setDraftPrompt(""); }}
                  disabled={isCreatingFromPrompt}
                  variant="ghost"
                  className="h-auto min-h-[44px] px-4 py-2 text-xs font-bold text-gray-400 hover:text-gray-200 hover:bg-gray-700/50 rounded-full disabled:opacity-50"
                >
                  {t("propdesigner_cancel")}
                </Button>
                <Button
                  onClick={async () => {
                    const trimmed = draftPrompt.trim();
                    if (!trimmed || !onCreateFromPrompt) return;
                    await onCreateFromPrompt(trimmed);
                    setIsDraftOpen(false);
                    setDraftPrompt("");
                  }}
                  disabled={isCreatingFromPrompt || !draftPrompt.trim()}
                  className={`h-auto min-h-[44px] px-6 py-2 rounded-full text-xs font-bold flex items-center gap-1.5 disabled:opacity-50 ${ipAccent.solid}`}
                >
                  {isCreatingFromPrompt ? (
                    <>
                      <svg className="animate-spin h-3.5 w-3.5" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                        <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                        <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                      </svg>
                      <span>{t("propdesigner_processing")}</span>
                    </>
                  ) : (
                    <span>{t("propdesigner_generate")}</span>
                  )}
                </Button>
              </div>
            </div>
          </div>
        )}
        {sortedProps.map((prop) => {
          const isItemLoading = activeLoadingId === prop.id;
          const imageUrl = getImageUrl(prop);
          const isCharacter = prop.category === "character";
          const jobStatus = jobStatuses[prop.id] || null;
          const isAsyncLoading = jobStatus && !["completed", "failed", "cancelled"].includes(jobStatus);
          const isAnyLoading = isItemLoading || isAsyncLoading || prop.isGenerating;
          // The canonical prompt, and its Korean rendering for display.
          // `promptValue` is what generation submits; `promptDisplay` never is.
          const promptValue = editablePrompts[prop.id] || "";
          // After "Keep Korean" — or a failed translation — the canonical prompt
          // is itself Korean. Sending that through the EN->KO reading layer would
          // pay for a round trip that can only paraphrase it, so show it as-is.
          // A built sheet prompt is English prose with a Korean description
          // interpolated into it and does NOT count here — it still needs the
          // rendering, which is what `containsHangul` got wrong.
          const promptIsKorean = isPredominantlyKorean(promptValue);
          const promptDisplay = promptIsKorean
            ? { text: promptValue, isTranslated: false, isLoading: false }
            : promptReading.getDisplay(promptValue, prop.designSheetPromptSourceKo);

          return (
            <div
              key={prop.id}
              onClick={() => { if (isEasyMode && isCharacter) setActivePropId(prop.id); }}
              className={`bg-gray-800 border rounded-lg p-3 flex flex-col md:flex-row gap-4 shadow-sm items-start transition-colors ${
                isEasyMode && isCharacter && activePropId === prop.id
                  ? "border-[#619CD1]/60 border-l-2 border-l-[#619CD1]"
                  : "border-gray-700"
              } ${isEasyMode && isCharacter ? "cursor-pointer" : ""}`}
            >
              {/* Left Column: Generated design sheet, with the generate action on it */}
              <div className="w-full md:w-2/5 shrink-0">
                <div className="relative w-full aspect-[16/9] bg-black/60 rounded border border-gray-900 flex items-center justify-center overflow-hidden shadow-inner">
                  {isAnyLoading ? (
                    <div className="flex flex-col items-center gap-2 text-gray-500">
                      <svg className="animate-spin h-10 w-10" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                        <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                        <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                      </svg>
                      <span className="text-sm capitalize">
                        {jobStatus === "preparing" ? t("propdesigner_preparing") :
                         jobStatus === "generating" ? t("propdesigner_generating") :
                         jobStatus === "uploading" ? t("propdesigner_uploading") :
                         jobStatus === "retrying" ? t("propdesigner_retrying") :
                         t("propdesigner_processing")}
                      </span>
                    </div>
                  ) : jobStatus === "failed" ? (
                    <div
                      className="text-center text-red-500 flex flex-col items-center px-3"
                      title={jobErrors[prop.id]}
                    >
                      <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor" className="w-10 h-10 mb-1 opacity-50">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126ZM12 15.75h.007v.008H12v-.008Z" />
                      </svg>
                      <p className="text-[10px] font-bold uppercase">{t("propdesigner_generation_failed")}</p>
                      {jobErrors[prop.id] && (
                        <p className="mt-1 text-[9px] text-red-400/80 leading-snug line-clamp-2">
                          {jobErrors[prop.id]}
                        </p>
                      )}
                    </div>
                  ) : imageUrl ? (
                    <img src={imageUrl} alt={prop.name} className="w-full h-full object-contain block" />
                  ) : null}

                  {/* Series/local badge (#837 base, #842 variant own-token adoption) — any prop linked to a master */}
                  {prop.masterCharacterId && prop.designSheetImageUrl && (
                    <span
                      className={`absolute top-2 left-2 px-2 py-0.5 text-[10px] font-medium rounded ${
                        prop.identitySheetSource === "series"
                          ? "bg-[#619CD1]/90 text-white"
                          : "bg-gray-600/90 text-white"
                      }`}
                    >
                      {prop.identitySheetSource === "series"
                        ? t("charsheet_badge_series")
                        : t("charsheet_badge_local")}
                    </span>
                  )}

                  {/* Which sheet variant is on screen. Only rendered when the head-crop pass
                      actually produced one, so ordinary sheets are unchanged. */}
                  {prop.headlessSheetImageUrl && imageUrl && (
                    <Button
                      onClick={(e) => {
                        e.stopPropagation();
                        setShowOriginal((prev) => ({ ...prev, [prop.id]: !prev[prop.id] }));
                      }}
                      className="h-auto absolute top-2 right-2 px-2 py-1 bg-black/70 hover:bg-black/90 text-gray-200 text-[10px] font-bold rounded flex items-center gap-1"
                      title="Switch between the head-cropped sheet and the original"
                    >
                      <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={2} stroke="currentColor" className="w-3 h-3">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 12c0-1.232-.046-2.453-.138-3.662a4.006 4.006 0 0 0-3.7-3.7 48.678 48.678 0 0 0-7.324 0 4.006 4.006 0 0 0-3.7 3.7c-.017.22-.032.441-.046.662M19.5 12l3-3m-3 3-3-3m-12 3c0 1.232.046 2.453.138 3.662a4.006 4.006 0 0 0 3.7 3.7 48.656 48.656 0 0 0 7.324 0 4.006 4.006 0 0 0 3.7-3.7c.017-.22.032-.441.046-.662M4.5 12l3 3m-3-3-3 3" />
                      </svg>
                      <span>{showOriginal[prop.id] ? "Original" : "Head-cropped"}</span>
                    </Button>
                  )}

                  {/* Primary action, centered on the placeholder / pinned to the bottom of a finished sheet */}
                  {isAsyncLoading ? (
                    <Button
                      onClick={(e) => { e.stopPropagation(); handleCancel(prop.id); }}
                      className="h-auto absolute bottom-3 px-6 py-2 rounded-full bg-red-700 hover:bg-red-600 text-xs font-bold flex items-center gap-1.5"
                    >
                      <svg className="animate-spin h-3.5 w-3.5" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                        <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                        <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                      </svg>
                      {t("propdesigner_cancel")}
                    </Button>
                  ) : jobStatus === "failed" ? (
                    <Button
                      onClick={(e) => { e.stopPropagation(); handleRetry(prop.id); }}
                      className="h-auto absolute bottom-3 px-8 py-2 rounded-full bg-[#619CD1] hover:bg-[#4A84BA] text-xs font-bold"
                    >
                      {t("propdesigner_retry")}
                    </Button>
                  ) : (
                    <Button
                      onClick={(e) => {
                        e.stopPropagation();
                        handleGenerate(prop.id, { force: prop.identitySheetSource === "series" });
                      }}
                      disabled={isAnyLoading}
                      className={`h-auto absolute px-8 py-2.5 rounded-full text-sm font-bold disabled:bg-gray-700 bg-[#619CD1] hover:bg-[#4A84BA] ${
                        imageUrl ? "bottom-3" : ""
                      }`}
                    >
                      {imageUrl
                        ? t("propdesigner_regenerate")
                        : isCharacter
                        ? t("propdesigner_generate_character")
                        : t("propdesigner_generate")}
                    </Button>
                  )}
                </div>
              </div>

              {/* Right Column: Details */}
              <div className="flex-1 flex flex-col space-y-2 overflow-hidden min-w-0">
                {/* Header */}
                <div className="flex justify-between items-start">
                  {editingPropId === prop.id ? (
                    <div className="flex items-center gap-1.5 flex-1 mr-2" onClick={e => e.stopPropagation()}>
                      <Input
                        value={editDraftName}
                        onChange={e => setEditDraftName(e.target.value)}
                        className="flex-1 h-auto px-2 py-0.5 bg-black/60 border-cyan-700 rounded !text-sm font-bold text-gray-100 focus-visible:ring-cyan-500"
                        placeholder={t("propdesigner_display_name")}
                        autoFocus
                        onKeyDown={e => { if (e.key === "Enter") saveEditProp(prop.id); if (e.key === "Escape") cancelEditProp(); }}
                      />
                      <Button
                        onClick={() => saveEditProp(prop.id)}
                        className="h-auto px-2 py-1 bg-[#619CD1] hover:bg-[#4A84BA] text-[9px] font-bold rounded shrink-0"
                      >
                        {t("propdesigner_save")}
                      </Button>
                      <Button
                        variant="secondary"
                        onClick={cancelEditProp}
                        className="h-auto px-2 py-1 text-[9px] font-bold rounded shrink-0"
                      >
                        ✕
                      </Button>
                    </div>
                  ) : (
                    <h3 className="text-base font-bold text-gray-100 flex items-center gap-2 truncate">
                      <span
                        className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                          isCharacter ? "bg-[#619CD1]" : "bg-cyan-500"
                        }`}
                      />
                      <span className="truncate">{prop.name}</span>
                      {/* {prop.isVariant && (
                        <span className="text-[8px] bg-[#619CD1]/10 text-[#619CD1]/80 px-1 rounded border border-[#619CD1]/40">
                          VARIANT
                        </span>
                      )} */}
                      {isCharacter && !prop.isVariant && prop.role?.toLowerCase().includes("protagonist") && (
                        <span className="text-[8px] px-1.5 py-0.5 rounded border font-bold uppercase bg-amber-900/40 text-amber-400 border-amber-700/60">
                          ★
                        </span>
                      )}
                      {/* <span
                        className={`text-[8px] px-1 rounded border uppercase ${
                          isCharacter
                            ? "bg-[#619CD1]/10 text-[#619CD1] border-[#619CD1]/50"
                            : "bg-teal-900/30 text-teal-400 border-teal-800"
                        }`}
                      >
                        {prop.category}
                      </span> */}
                      {/* <JobStatusBadge status={jobStatus} /> */}
                      <Button
                        variant="ghost"
                        onClick={e => { e.stopPropagation(); startEditProp(prop); }}
                        className="h-auto p-0.5 text-gray-600 hover:text-[#619CD1] hover:bg-transparent shrink-0"
                        title={t("propdesigner_edit_name")}
                      >
                        <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={2} stroke="currentColor" className="w-3.5 h-3.5">
                          <path strokeLinecap="round" strokeLinejoin="round" d="m16.862 4.487 1.687-1.688a1.875 1.875 0 1 1 2.652 2.652L10.582 16.07a4.5 4.5 0 0 1-1.897 1.13L6 18l.8-2.685a4.5 4.5 0 0 1 1.13-1.897l8.932-8.931Zm0 0L19.5 7.125" />
                        </svg>
                      </Button>
                    </h3>
                  )}

                  {/* Header actions: download the sheet, delete the item */}
                  <div className="flex items-center gap-1 shrink-0">
                    {imageUrl && (
                      <Button
                        variant="secondary"
                        onClick={(e) => { e.stopPropagation(); downloadImage(imageUrl, prop.name); }}
                        title={t("propdesigner_download_design_sheet")}
                        className="h-auto p-1.5 rounded bg-gray-700 hover:bg-gray-600 text-gray-200"
                      >
                        <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={2} stroke="currentColor" className="w-3.5 h-3.5">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M3 16.5v2.25A2.25 2.25 0 0 0 5.25 21h13.5A2.25 2.25 0 0 0 21 18.75V16.5M16.5 12 12 16.5m0 0L7.5 12m4.5 4.5V3" />
                        </svg>
                      </Button>
                    )}
                    {onDeleteProp && (
                      <Button
                        variant="ghost"
                        onClick={(e) => {
                          e.stopPropagation();
                          if (confirm(`${t("propdesigner_delete_confirm_prefix")}${prop.name}${t("propdesigner_delete_confirm_suffix")}`)) onDeleteProp(prop.id);
                        }}
                        title={t("propdesigner_delete_prop")}
                        className="h-auto p-1.5 rounded bg-red-900/40 hover:bg-red-900/70 text-red-400"
                      >
                        <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={2} stroke="currentColor" className="w-3.5 h-3.5">
                          <path strokeLinecap="round" strokeLinejoin="round" d="m14.74 9-.346 9m-4.788 0L9.26 9m9.968-3.21c.342.052.682.107 1.022.166m-1.022-.165L18.16 19.673a2.25 2.25 0 0 1-2.244 2.077H8.084a2.25 2.25 0 0 1-2.244-2.077L4.772 5.79m14.456 0a48.108 48.108 0 0 0-3.478-.397m-12 .562c.34-.059.68-.114 1.022-.165m0 0a48.11 48.11 0 0 1 3.478-.397m7.5 0v-.916c0-1.18-.91-2.164-2.09-2.201a51.964 51.964 0 0 0-3.32 0c-1.18.037-2.09 1.022-2.09 2.201v.916m7.5 0a48.667 48.667 0 0 0-7.5 0" />
                        </svg>
                      </Button>
                    )}
                  </div>
                  {/* {prop.appearingClips && prop.appearingClips.length > 0 && editingPropId !== prop.id && (
                    <div className="text-[8px] font-bold text-cyan-500 bg-cyan-950/50 px-1.5 py-0.5 rounded border border-cyan-800 uppercase shrink-0">
                      {prop.appearingClips.slice(0, 5).join(", ")}
                      {prop.appearingClips.length > 5 && "..."}
                    </div>
                  )} */}
                </div>

                {/* Descriptions (hidden) */}
                <div className="hidden grid-cols-1 md:grid-cols-2 gap-3 bg-black/10 p-2 rounded border border-gray-700/50">
                  <div className="space-y-1">
                    <span className="text-[8px] font-black text-gray-500 uppercase tracking-widest block">
                      {t("propdesigner_visual_description_en")}
                    </span>
                    <p
                      className="text-[10px] text-gray-400 leading-snug italic line-clamp-3"
                      title={prop.description}
                    >
                      {prop.description}
                    </p>
                  </div>
                  <div className="space-y-1 border-l border-gray-700/50 pl-3">
                    <span className="text-[8px] font-black text-cyan-700 uppercase tracking-widest block">
                      {t("propdesigner_purpose_context_ko")}
                    </span>
                    <p
                      className="text-[10px] text-cyan-200 leading-snug line-clamp-3"
                      title={prop.descriptionKo}
                    >
                      {prop.descriptionKo}
                    </p>
                  </div>
                </div>

                {/* Character attribute chips */}
                {isCharacter && prop.role && (
                  <div className="flex flex-wrap gap-x-4 gap-y-1 bg-black/40 rounded px-3 py-2 text-[10px] text-gray-400">
                    <span>
                      {t("propdesigner_role_prefix")}<b className="text-gray-200">{prop.role}</b>
                    </span>
                    <span>
                      {t("propdesigner_age_prefix")}<b className="text-gray-200">{prop.age}</b>
                    </span>
                    <span>
                      {t("propdesigner_gender_prefix")}<b className="text-gray-200">{prop.gender}</b>
                    </span>
                    <span>
                      {t("propdesigner_personality_prefix")}<b className="text-gray-200">{prop.personality}</b>
                    </span>
                  </div>
                )}

                {/* Template Reference (#595). Checked state is derived from whether this
                    character has templates picked — suggestions pre-seed two, so it starts
                    checked. Clicking opens the picker; unchecking clears the selection.
                    Hidden for IP→영상 (isIpToVideo) — see the prop's doc comment. */}
                {isCharacter && !isIpToVideo && (
                  <div className="flex items-center gap-2">
                    <Button
                      variant="ghost"
                      onClick={(e) => {
                        e.stopPropagation();
                        const hasTemplates = (startingImages[prop.id] || []).length > 0;
                        if (hasTemplates) {
                          setStartingImages((prev) => ({ ...prev, [prop.id]: [] }));
                        } else {
                          setActivePropId(prop.id);
                          setIsTemplateModalOpen(true);
                        }
                      }}
                      className="h-auto flex items-center gap-2 px-2 py-1 rounded hover:bg-gray-700/40"
                      title={t("propdesigner_template_reference_hint")}
                    >
                      <span
                        className={`w-3.5 h-3.5 rounded-sm border flex items-center justify-center transition-colors ${
                          (startingImages[prop.id] || []).length > 0
                            ? "bg-gray-200 border-gray-200"
                            : "bg-transparent border-gray-500"
                        }`}
                      />
                      <span className="text-[11px] font-bold text-gray-200">{t("propdesigner_template_reference")}</span>
                    </Button>
                    {(startingImages[prop.id] || []).length > 0 && (
                      <Button
                        variant="ghost"
                        onClick={(e) => {
                          e.stopPropagation();
                          setActivePropId(prop.id);
                          setIsTemplateModalOpen(true);
                        }}
                        className="h-auto p-0 text-[10px] text-gray-400 hover:text-gray-200 hover:bg-transparent"
                      >
                        ({(startingImages[prop.id] || []).length}{t("propdesigner_template_change_suffix")})
                      </Button>
                    )}
                  </div>
                )}

                {/* Reference images: upload control + the stack it feeds */}
                <div className="space-y-2">
                  <Button
                    onClick={(e) => { e.stopPropagation(); fileInputRefs.current[prop.id]?.click(); }}
                    disabled={isAnyLoading}
                    className="h-auto px-2 py-1 bg-gray-500 hover:bg-gray-400 disabled:opacity-50 text-[10px] font-bold rounded flex items-center gap-1"
                    title={t("propdesigner_upload_reference_images")}
                  >
                    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={2} stroke="currentColor" className="w-3 h-3">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
                    </svg>
                    <span>{t("propdesigner_col_reference_image")}</span>
                  </Button>
                  <input
                    type="file"
                    multiple
                    className="hidden"
                    ref={(el) => {
                      fileInputRefs.current[prop.id] = el;
                    }}
                    onChange={(e) => handleFileUpload(prop.id, e)}
                    accept="image/*"
                  />

                  {prop.referenceImages && prop.referenceImages.length > 0 && (
                    <div className="flex flex-wrap gap-2">
                      {prop.referenceImages.map((refImg, rIdx) => (
                        <div
                          key={rIdx}
                          className="relative w-16 h-16 rounded border border-cyan-900 group overflow-hidden"
                        >
                          <img src={refImg} alt={`${t("propdesigner_reference_alt_prefix")}${rIdx + 1}`} className="w-full h-full object-cover" />
                          <Button
                            type="button"
                            onClick={(event) => {
                              event.preventDefault();
                              event.stopPropagation();
                              removeReference(prop.id, rIdx);
                            }}
                            className="h-auto absolute top-0 right-0 p-1 bg-red-900/80 rounded-bl rounded-tr-none rounded-tl-none rounded-br-none opacity-0 group-hover:opacity-100"
                            aria-label={`${t("propdesigner_remove_reference_prefix")}${rIdx + 1}`}
                          >
                            <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={2} stroke="currentColor" className="w-2.5 h-2.5">
                              <path strokeLinecap="round" strokeLinejoin="round" d="M6 18 18 6M6 6l12 12" />
                            </svg>
                          </Button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* Advanced Settings — Character Master, Starting Ref, Save Template */}
                {isCharacter && (
                  <Card className="border-gray-700/50 rounded">
                    <Button
                      variant="ghost"
                      onClick={(e) => { e.stopPropagation(); toggleAdvancedOpen(prop.id); }}
                      className="h-auto w-full flex items-center justify-between px-2 py-1 text-left rounded"
                    >
                      <span className="text-[8px] font-black text-gray-500 uppercase tracking-widest">
                        {t("propdesigner_advanced_settings")}
                      </span>
                      <svg
                        xmlns="http://www.w3.org/2000/svg"
                        fill="none"
                        viewBox="0 0 24 24"
                        strokeWidth={2}
                        stroke="currentColor"
                        className={`w-3 h-3 text-gray-500 transition-transform ${advancedOpenIds.has(prop.id) ? "rotate-180" : ""}`}
                      >
                        <path strokeLinecap="round" strokeLinejoin="round" d="m19.5 8.25-7.5 7.5-7.5-7.5" />
                      </svg>
                    </Button>
                    {advancedOpenIds.has(prop.id) && (
                      <div className="px-2 pb-2 pt-1 space-y-2">
                        {/* Link to Character Master (#443) — human-confirmed, never inferred */}
                        {masterCharacters && masterCharacters.length > 0 && onLinkMasterCharacter && (() => {
                          // A controlled <select> renders as a blank box when its value
                          // matches no <option> (selectedIndex === -1). That happens when
                          // a previously-linked master is no longer in the loaded list
                          // (series changed, master deleted, or list not yet loaded when
                          // the id was saved). Render a fallback option for such a value
                          // so the box shows the stale link instead of going blank.
                          const linkedId = prop.masterCharacterId || "";
                          const isKnown = !linkedId || masterCharacters.some((m) => m.id === linkedId);
                          return (
                          <div className="flex items-center gap-2">
                            <span className="text-[8px] font-black text-indigo-400 uppercase tracking-widest shrink-0">
                              {t("propdesigner_character_master")}
                            </span>
                            <select
                              value={linkedId}
                              onChange={(e) => onLinkMasterCharacter(prop.id, e.target.value)}
                              className="flex-1 h-8 bg-slate-900 border border-indigo-800/50 rounded text-[10px] text-gray-200 px-2 [color-scheme:dark] [appearance:auto] ![background-image:none]"
                              title={t("propdesigner_character_master_hint")}
                            >
                              <option value="">{t("propdesigner_not_linked")}</option>
                              {!isKnown && (
                                <option value={linkedId}>⚠ {linkedId}{t("propdesigner_not_in_series_suffix")}</option>
                              )}
                              {masterCharacters.map((master) => (
                                <option key={master.id} value={master.id}>
                                  {master.name} ({master.id})
                                </option>
                              ))}
                            </select>
                          </div>
                          );
                        })()}

                        {/* Promote current sheet to series master (#837 base, #842 variant own
                            token) — explicit, human-triggered only, never automatic (#443
                            invariant). A variant needs a derivable canonical ID token; a
                            hand-added prop with no token neither promotes nor adopts. */}
                        {prop.masterCharacterId &&
                          (!prop.isVariant || !!extractCanonicalIdToken(prop.name)) &&
                          prop.designSheetImageUrl &&
                          prop.identitySheetSource !== "series" &&
                          onPromoteToSeriesMaster && (
                            <Button
                              onClick={(e) => {
                                e.stopPropagation();
                                onPromoteToSeriesMaster(prop.id);
                              }}
                              disabled={isPromoting?.[prop.id]}
                              className="h-auto px-2 py-1 bg-[#619CD1] hover:bg-[#4A84BA] disabled:opacity-50 text-[10px] font-bold rounded"
                            >
                              {isPromoting?.[prop.id]
                                ? t("charsheet_promoting")
                                : t("charsheet_promote_to_series")}
                            </Button>
                          )}

                        {/* Starting References — selected mannequin templates (Easy Mode only) */}
                        {isEasyMode && (startingImages[prop.id]?.length ?? 0) > 0 && (
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="text-[8px] font-black text-[#619CD1] uppercase tracking-widest shrink-0">
                              {t("propdesigner_starting_ref")}
                            </span>
                            {startingImages[prop.id].map((path, idx) => (
                              <div key={idx} className="relative group">
                                <img
                                  src={path}
                                  alt={`${t("propdesigner_template_alt_prefix")}${idx + 1}`}
                                  className="h-8 w-8 object-contain rounded border border-[#619CD1]/40 bg-black/40"
                                />
                                <Button
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    setStartingImages((prev) => ({
                                      ...prev,
                                      [prop.id]: (prev[prop.id] || []).filter((_, i) => i !== idx),
                                    }));
                                  }}
                                  className="h-auto absolute -top-1 -right-1 w-3.5 h-3.5 p-0 bg-red-900 hover:bg-red-800 rounded-full opacity-0 group-hover:opacity-100 flex items-center justify-center"
                                >
                                  <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" className="w-2.5 h-2.5">
                                    <path fillRule="evenodd" d="M5.47 5.47a.75.75 0 0 1 1.06 0L12 10.94l5.47-5.47a.75.75 0 1 1 1.06 1.06L13.06 12l5.47 5.47a.75.75 0 1 1-1.06 1.06L12 13.06l-5.47 5.47a.75.75 0 0 1-1.06-1.06L10.94 12 5.47 6.53a.75.75 0 0 1 0-1.06Z" clipRule="evenodd" />
                                  </svg>
                                </Button>
                              </div>
                            ))}
                          </div>
                        )}

                        {/* Save Template */}
                        {prop.designSheetImageUrl && onAddToTemplates && (
                          <Button
                            variant="ghost"
                            onClick={(e) => { e.stopPropagation(); onAddToTemplates(prop); }}
                            className="h-auto px-2 py-1.5 bg-[#619CD1]/20 hover:bg-[#619CD1]/40 text-[#619CD1] text-[10px] font-bold rounded flex items-center gap-1"
                            title={t("propdesigner_add_to_templates")}
                          >
                            <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={2} stroke="currentColor" className="w-3.5 h-3.5">
                              <path strokeLinecap="round" strokeLinejoin="round" d="M17.593 3.322c1.1.128 1.907 1.077 1.907 2.185V21L12 17.25 4.5 21V5.507c0-1.108.806-2.057 1.907-2.185a48.507 48.507 0 0 1 11.186 0Z" />
                            </svg>
                            <span>{t("propdesigner_save_template")}</span>
                          </Button>
                        )}
                      </div>
                    )}
                  </Card>
                )}

                {/* Variant Details Display */}
                {isCharacter && prop.isVariant && (prop.variantDetails || prop.variantVisuals || variantBaseMap.has(prop.id)) && (
                  <div className="bg-[#619CD1]/5 border border-[#619CD1]/30 rounded p-2 text-[9px] space-y-1">
                    <span className="text-[8px] font-black text-[#619CD1] uppercase tracking-widest">
                      {t("propdesigner_variant_information")}
                    </span>
                    {variantBaseMap.has(prop.id) && (() => {
                      const base = variantBaseMap.get(prop.id)!;
                      return (
                        <p className="text-[#619CD1]/80 flex items-center gap-1">
                          <b>{t("propdesigner_based_on")}</b> {base.name}
                          {base.designSheetImageUrl && (
                            <span className="text-[#619CD1] font-bold">{t("propdesigner_ref_linked")}</span>
                          )}
                          {!base.designSheetImageUrl && (
                            <span className="text-yellow-600 italic">{t("propdesigner_no_design_sheet")}</span>
                          )}
                        </p>
                      );
                    })()}
                    {prop.variantDetails && (
                      <p className="text-[#619CD1]/70">
                        <b>{t("propdesigner_variant_type")}</b> {prop.variantDetails}
                      </p>
                    )}
                    {prop.variantVisuals && (
                      <p className="text-[#619CD1]/50 italic">
                        <b>{t("propdesigner_visual_changes")}</b> {prop.variantVisuals}
                      </p>
                    )}
                  </div>
                )}

                {/* Context Prompts (hidden) */}
                {false && prop.contextPrompts && prop.contextPrompts.length > 0 && (
                  <div className="space-y-1">
                    <span className="text-[8px] font-black text-gray-500 uppercase tracking-widest">
                      {t("propdesigner_appearing_scenes_context")}
                    </span>
                    <div className="max-h-24 overflow-y-auto bg-black/20 rounded p-1.5 border border-gray-700/30">
                      {prop.contextPrompts.slice(0, 5).map((ctx, cIdx) => (
                        <div key={cIdx} className="text-[9px] mb-1.5 last:mb-0">
                          <span className="text-cyan-600 font-bold shrink-0">
                            [{ctx.clipId}]
                          </span>{" "}
                          <span
                            className="text-gray-500 italic leading-tight"
                            title={ctx.text}
                          >
                            {ctx.text.substring(0, 100)}
                            {ctx.text.length > 100 && "..."}
                          </span>
                        </div>
                      ))}
                      {prop.contextPrompts.length > 5 && (
                        <div className="text-[8px] text-gray-600">
                          +{prop.contextPrompts.length - 5}{t("propdesigner_more_suffix")}
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {/* Design Sheet Prompt */}
                <div className="space-y-1">
                  <div className="flex justify-between items-end">
                    <span className="text-[8px] font-black text-gray-500 uppercase tracking-widest">
                      {isEasyMode && isCharacter
                        ? t("propdesigner_design_sheet_prompt_easy")
                        : t("propdesigner_design_sheet_prompt_advanced")}
                    </span>
                    <div className="flex items-center gap-2">
                      {/* The reveal badge follows what the box is SHOWING, not the
                          provenance of the text: whenever the box shows Korean, the
                          half the director cannot see — and the half that reaches the
                          provider — is the English.

                          The two are independent, not exclusive. With the reading
                          layer on and a Korean source stored, both appear: reveal-
                          English because the box is Korean, and the source badge
                          because "Keep Korean" lives on it and is otherwise
                          unreachable in a Korean-language session. */}
                      {promptDisplay.isTranslated && (
                        <PromptReadingBadge englishText={promptValue} />
                      )}
                      {prop.designSheetPromptSourceKo && (
                        <TranslationBadge
                          sourceKo={prop.designSheetPromptSourceKo}
                          onKeepKorean={() => keepKoreanPrompt(prop.id)}
                        />
                      )}
                      {promptDisplay.isLoading && (
                        <span className="text-[8px] text-gray-500">
                          {t("prompt_translate_translating")}
                        </span>
                      )}
                      {isEasyMode && isCharacter && (
                        <span className="text-[8px] text-[#619CD1] animate-pulse">
                          {t("propdesigner_template_applied")}
                        </span>
                      )}
                    </div>
                  </div>
                  <PromptField
                    value={promptValue}
                    onChange={(next) => handlePromptChange(prop.id, next)}
                    onCommitEn={(text) => { void commitPromptEdit(prop.id, text); }}
                    reading={
                      promptReading.active && !promptIsKorean
                        ? {
                            text: promptDisplay.text,
                            isLoading: promptDisplay.isLoading,
                            onCommitKo: (koText) => { void commitPromptEdit(prop.id, koText); },
                            registerNode: (el) => promptReading.registerNode(el, promptValue, "image"),
                          }
                        : undefined
                    }
                    className={`w-full p-2 bg-black/40 border rounded text-[10px] font-mono focus:ring-1 outline-none transition-all resize-none ${
                      isEasyMode && isCharacter
                        ? "border-[#619CD1]/40 text-white focus:ring-[#619CD1]"
                        : "border-gray-700 text-gray-300 focus:ring-cyan-500"
                    }`}
                  />
                  <div className="hidden items-center gap-2 text-[9px] text-gray-600">
                    <span>{t("propdesigner_genre_prefix")}{genre}</span>
                    <span>|</span>
                    <span>{t("propdesigner_style_prefix")}{styleKeyword}</span>
                  </div>
                </div>

              </div>

            </div>
          );
        })}
        </div>

        {/* Section Footer */}
        <div className="p-3 bg-gray-900 border-t border-gray-700 flex justify-between items-center">
          <div className="text-[10px] text-gray-500">
            {props.length}{t("propdesigner_items_suffix")} | {t("propdesigner_genre_prefix")}{genre}
          </div>
        </div>
      </Card>
      </div>

      {/* Template Images dialog (#595) */}
      <TemplateImageModal
        isOpen={isTemplateModalOpen}
        onClose={() => setIsTemplateModalOpen(false)}
        prop={activeProp}
        imageUrl={activeProp ? getImageUrl(activeProp) : null}
        selectedPaths={startingImages[activePropId || ""] || []}
        onSelectionChange={(paths) =>
          setStartingImages((prev) => ({ ...prev, [activePropId!]: paths }))
        }
        customTemplates={customTemplates}
        onDeleteCustomTemplate={onDeleteCustomTemplate}
        promptValue={activeProp ? editablePrompts[activeProp.id] ?? "" : ""}
        onPromptChange={(value) =>
          activePropId && setEditablePrompts((prev) => ({ ...prev, [activePropId]: value }))
        }
        onGenerate={() => {
          // Generating from this dialog is an explicit authoring action on the
          // prompt and the template images, so it always generates locally —
          // adopting the series sheet here would silently discard the edit
          // the user just made (#837).
          if (activePropId) handleGenerate(activePropId, { force: true });
        }}
        isGenerating={Boolean(
          activeProp &&
            (activeLoadingId === activeProp.id ||
              activeProp.isGenerating ||
              (jobStatuses[activeProp.id] &&
                !["completed", "failed", "cancelled"].includes(jobStatuses[activeProp.id]))),
        )}
      />
    </div>
  );
}
