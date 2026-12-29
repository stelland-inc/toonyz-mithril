"use client";

import { isAdultProject } from '../../config/projectTypes';
import { withAdultHeader } from '@/lib/ai/adultRequest';
import { useCallback, useEffect, useRef, useState } from "react";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { updateMetadata } from "../../services/firestore/metadata";
import {
  getCharacters,
  saveCharacter,
  updateCharacter,
  updateCharacterMasterSheetImage,
} from "../../services/firestore/characterSheet";
import { getIdConverter } from "../../services/firestore/idConverter";
import { buildCharacterSourceFacts, type CharacterSourceFacts } from "../../shared/characterSourceFacts";
import { getChapter } from "../../services/firestore/chapter";
import type { IdConverterEntity } from "../../services/firestore/types";
import { saveImageGenMeta } from "../../services/firestore/imageGen";
import { uploadCharacterMasterSheetImage } from "../../services/s3";
import type { GuidedSettings } from "../../services/firestore/types";
import { normalizeStylePrompt, resolveStylePrompt } from "../styleConfig";
import { DEFAULT_GUIDED_ASPECT } from "../guidedConfig";
import { isMockPipelineEnabled, mockDelay, MOCK_IMAGE_URL } from "../mockPipeline";

/**
 * Guided step 4 — "Style & Design" (PR6, §4.4). Headless hook mirroring
 * useGuidedAdaptation.ts / useGuidedIngest.ts.
 *
 * SCOPE (verified against the expert generators): only CHARACTER sheets are
 * enumerable from guided state. The expert PropDesigner / BgSheetGenerator
 * derive their item lists from their own upstream "detect"/"analyze" expert
 * stages, which the guided flow never runs — there is no clean, readily
 * reusable accessor that produces a prop/background list from the adaptation
 * result alone. Per the approved scope-control fallback we therefore wire
 * CHARACTERS ONLY here (from the adaptation `characterSummary` names), which
 * satisfies the "output character sheets" requirement. Props/backgrounds are
 * left for a later PR once a guided enumeration source exists.
 *
 * Character generation uses the same two SYNCHRONOUS Gemini routes as the
 * expert CharacterSheetGenerator — generate-profile (1K face reference) then
 * generate-master-sheet (2K turnaround + expressions, anchored to that
 * profile) — no job queue, no orchestrator subscription, so the standard
 * initialSnapshot/pendingUpdates pattern has no job stream to gate here. We
 * still keep run-scoped refs (runningRef, processedItemIdsRef) and
 * reset-on-projectId, and drive generation through a small concurrency pool
 * to avoid Gemini rate limits.
 *
 * Style is injected frontend-only: the resolved stylePrompt is merged into each
 * character prompt AND persisted via saveImageGenMeta so Stage 7 inherits it.
 */

export type GuidedDesignPhase =
  | "idle"
  | "persisting"
  | "running"
  | "done"
  | "error";

export interface GuidedDesignItem {
  kind: "character" | "prop" | "background";
  id: string;
  name: string;
  status: "pending" | "generating" | "completed" | "failed";
  imageUrl: string | null;
  error?: string;
}

export interface UseGuidedDesign {
  phase: GuidedDesignPhase;
  error: string | null;
  items: GuidedDesignItem[];
  styleId: string | null;
  /** True while the mount-time resume read is in flight (avoids flashing the
   *  "generate" prompt before already-saved sheets load). */
  hydrating: boolean;
  selectStyleAndRun: (styleId: string, options?: { skipAutoGenerate?: boolean }) => Promise<void>;
  regenerateItem: (item: GuidedDesignItem) => Promise<void>;
  reset: () => void;
}

/** Concurrency cap for synchronous Gemini calls (rate-limit guard). */
const CHAR_CONCURRENCY = 2;

function normalizeForMatch(s: string): string {
  return s.toLowerCase().replace(/[^a-z0-9가-힣]/gi, "");
}

/**
 * Find the glossary entity that matches a character name produced by the
 * story-adaptation LLM.  The LLM may output a romanized English name
 * (e.g. "Han Yeoreum") while the glossary entity name is Korean ("한여름"),
 * but the variant ID always embeds the romanization ("C_HANYEOREUM_...").
 * We therefore try two strategies:
 *   1. Exact normalized match against the entity name.
 *   2. Check whether the normalized name appears inside any variant ID.
 */
function findGlossaryEntity(
  entities: IdConverterEntity[],
  name: string,
): IdConverterEntity | undefined {
  const norm = normalizeForMatch(name);
  if (!norm) return undefined;
  return entities.find(
    (e) =>
      normalizeForMatch(e.name) === norm ||
      e.variants.some((v) => v.id.toLowerCase().includes(norm)),
  );
}

/** Fields the expert CharacterSheetGenerator's analyze step extracts from the
 *  source text (same shape as /api/generate_character_sheet/analyze's output
 *  and CharacterDocument) — optional here since guided mode falls back to a
 *  bare name whenever analysis hasn't run or didn't find this character. */
interface AnalyzedCharacterDetails {
  age?: string;
  gender?: string;
  traits?: string;
  appearance?: string;
  clothing?: string;
  personality?: string;
}

/** Plain-language character description, fed as both the profile-generation
 *  prompt and the `characterDetails` the master-sheet template renders. When
 *  `analyzed` data is available (from running the same analyze step the
 *  expert CharacterSheetGenerator uses — see selectStyleAndRun), this closes
 *  the quality gap that previously left guided-mode sheets looking different
 *  from expert mode; otherwise it falls back to name/genre/style only. */
function buildCharacterDetails(
  name: string,
  genre: string,
  stylePrompt: string,
  analyzed?: AnalyzedCharacterDetails,
): string {
  return `Name: ${name}
${analyzed?.age ? `Age: ${analyzed.age}\n` : ""}${analyzed?.gender ? `Gender: ${analyzed.gender}\n` : ""}${analyzed?.traits ? `Features: ${analyzed.traits}\n` : ""}${analyzed?.appearance ? `Appearance: ${analyzed.appearance}\n` : ""}${analyzed?.clothing ? `Clothing: ${analyzed.clothing}\n` : ""}${analyzed?.personality ? `Personality: ${analyzed.personality}\n` : ""}Genre: ${genre || "general"}
Style: ${stylePrompt}`;
}

export function useGuidedDesign(): UseGuidedDesign {
  const { storyAdaptation, customApiKey, isLoading: projectLoading } = useMithril();
  const { currentProject, currentProjectId, setCurrentProject } = useProject();
  const isAdult = isAdultProject(currentProject);

  const [phase, setPhase] = useState<GuidedDesignPhase>("idle");
  const [error, setError] = useState<string | null>(null);
  const [items, setItems] = useState<GuidedDesignItem[]>([]);
  const [styleId, setStyleId] = useState<string | null>(
    currentProject?.guidedSettings?.styleId ?? null,
  );
  // True until the mount-time resume read resolves (see hydration effect).
  const [hydrating, setHydrating] = useState(true);

  // Standard orchestrator-pattern refs. Characters run synchronously (no job
  // stream), but props/backgrounds — when wired in a later PR — submit to the
  // prop/bg orchestrators, so we reserve the gating refs now and reset them all
  // together on project change.
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const propJobIdsRef = useRef<Set<string>>(new Set());
  const bgJobIdsRef = useRef<Set<string>>(new Set());
  // Guards the completion watcher so it only reacts to OUR run().
  const runningRef = useRef(false);
  // Guards the one-shot resume hydration per mount / project.
  const hydratedRef = useRef(false);
  // Resolved style for the active run (so regenerate reuses the same string).
  const stylePromptRef = useRef<string>("");

  const resetRefs = useCallback(() => {
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
    propJobIdsRef.current = new Set();
    bgJobIdsRef.current = new Set();
    runningRef.current = false;
  }, []);

  const reset = useCallback(() => {
    resetRefs();
    setPhase("idle");
    setError(null);
    setItems([]);
    setStyleId(null);
  }, [resetRefs]);

  // Reset everything when the project changes (re-arm resume hydration too).
  useEffect(() => {
    resetRefs();
    hydratedRef.current = false;
    setHydrating(true);
    setPhase("idle");
    setError(null);
    setItems([]);
    setStyleId(currentProject?.guidedSettings?.styleId ?? null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

  // ── Resume: rehydrate already-generated character sheets on mount ─────────
  // Generation persists each sheet to the character doc (masterSheetImageRef).
  // On remount (navigating away and back) items[] starts empty, so without this
  // the worker would see the "generate" prompt again instead of their finished
  // sheets. Read persisted characters once project data has loaded, match them
  // to the adaptation summary names, and jump straight to the review grid when
  // any sheet already exists — never re-running the paid generation.
  useEffect(() => {
    if (hydratedRef.current) return;
    if (projectLoading) return; // wait for project + adaptation to load
    const projectId = currentProjectId;
    if (!projectId) return;

    hydratedRef.current = true;

    const savedStyleId = currentProject?.guidedSettings?.styleId ?? null;
    const names = Array.from(
      new Set(
        (storyAdaptation.result?.characterSummary ?? [])
          .map((n) => n.trim())
          .filter(Boolean),
      ),
    );
    if (!savedStyleId || names.length === 0) {
      setHydrating(false);
      return;
    }

    let cancelled = false;
    void (async () => {
      try {
        const chars = await getCharacters(projectId);
        const byName = new Map(
          chars.map((c) => [c.name.trim().toLowerCase(), c]),
        );
        const hydrated: GuidedDesignItem[] = names.map((name) => {
          const match = byName.get(name.toLowerCase());
          const ref = match?.masterSheetImageRef;
          return {
            kind: "character" as const,
            id: match?.id ?? name,
            name,
            status: ref ? ("completed" as const) : ("pending" as const),
            imageUrl: ref ? `${ref}?t=${Date.now()}` : null,
          };
        });
        if (cancelled) return;
        // Only resume into the review grid if at least one sheet exists;
        // otherwise stay idle so the resume hint offers to generate.
        if (hydrated.some((it) => it.status === "completed")) {
          setItems(hydrated);
          setStyleId(savedStyleId);
          setPhase("done");
        }
      } catch {
        // Leave idle — the resume hint lets the worker (re)generate.
      } finally {
        if (!cancelled) setHydrating(false);
      }
    })();

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectLoading, currentProjectId, storyAdaptation.result]);

  // Patch a single item in place.
  const patchItem = useCallback(
    (id: string, patch: Partial<GuidedDesignItem>) => {
      setItems((prev) =>
        prev.map((it) => (it.id === id ? { ...it, ...patch } : it)),
      );
    },
    [],
  );

  // ── Generate one character sheet (synchronous Gemini) ─────────────────────
  const generateCharacter = useCallback(
    async (
      projectId: string,
      characterId: string,
      name: string,
      genre: string,
      stylePrompt: string,
      analyzed?: AnalyzedCharacterDetails,
    ) => {
      patchItem(characterId, { status: "generating", error: undefined });
      try {
        if (isMockPipelineEnabled()) {
          await mockDelay(400);
          await updateCharacterMasterSheetImage(
            projectId,
            characterId,
            MOCK_IMAGE_URL,
            "Mock preview prompt — no real generation ran.",
          );
          patchItem(characterId, {
            status: "completed",
            imageUrl: `${MOCK_IMAGE_URL}?t=${Date.now()}`,
          });
          return;
        }

        // Every character goes through the same two-stage pipeline as the
        // expert CharacterSheetGenerator: a fast 1K profile locks the face,
        // then the master-sheet prompt (turnaround + expressions) anchors to
        // that profile. `analyzed` carries the same appearance/clothing/
        // personality fields expert mode's analyze step extracts, when available.
        const characterDetails = buildCharacterDetails(name, genre, stylePrompt, analyzed);

        const profileResponse = await fetch(
          "/api/generate_character_sheet/generate-profile",
          {
            method: "POST",
            headers: withAdultHeader({ "Content-Type": "application/json" }, isAdult),
            body: JSON.stringify({
              prompt: `Character portrait headshot, front-facing, neutral expression.\n\n${characterDetails}`,
              customApiKey: customApiKey || undefined,
            }),
          },
        );
        const profileData = await profileResponse.json();
        if (!profileResponse.ok) {
          throw new Error(profileData?.error || "Character profile generation failed.");
        }
        const profileImageBase64: string | undefined = profileData?.imageBase64;
        if (!profileImageBase64) {
          throw new Error("No profile image was generated.");
        }

        const sheetResponse = await fetch(
          "/api/generate_character_sheet/generate-master-sheet",
          {
            method: "POST",
            headers: withAdultHeader({ "Content-Type": "application/json" }, isAdult),
            body: JSON.stringify({
              characterName: name,
              prompt: characterDetails,
              profileImageBase64,
              customApiKey: customApiKey || undefined,
            }),
          },
        );
        const sheetData = await sheetResponse.json();
        if (!sheetResponse.ok) {
          throw new Error(sheetData?.error || "Character sheet generation failed.");
        }
        const imageBase64: string | undefined = sheetData?.imageBase64;
        if (!imageBase64) {
          throw new Error("No character sheet was generated.");
        }

        const imageUrl = await uploadCharacterMasterSheetImage(
          projectId,
          characterId,
          imageBase64,
        );
        await updateCharacterMasterSheetImage(
          projectId,
          characterId,
          imageUrl,
          characterDetails,
        );

        patchItem(characterId, {
          status: "completed",
          imageUrl: `${imageUrl}?t=${Date.now()}`,
        });
      } catch (err) {
        patchItem(characterId, {
          status: "failed",
          error: err instanceof Error ? err.message : "Unknown error",
        });
      }
    },
    [isAdult, customApiKey, patchItem, currentProject],
  );

  // ── Entry point ───────────────────────────────────────────────────────────
  const selectStyleAndRun = useCallback(
    async (nextStyleId: string, options?: { skipAutoGenerate?: boolean }) => {
      const projectId = currentProjectId;
      if (!projectId || !currentProject) {
        setError("No project selected.");
        setPhase("error");
        return;
      }

      const summary = storyAdaptation.result?.characterSummary ?? [];
      const names = Array.from(
        new Set(summary.map((n) => n.trim()).filter(Boolean)),
      );
      if (names.length === 0) {
        setError(
          "Complete the Adaptation step first — there are no characters to design.",
        );
        setPhase("error");
        return;
      }

      const stylePrompt = normalizeStylePrompt(resolveStylePrompt(nextStyleId));
      stylePromptRef.current = stylePrompt;
      const genre = currentProject.guidedSettings?.genre?.trim() || "";

      setError(null);
      setStyleId(nextStyleId);
      setPhase("persisting");

      // Declared out here so the generation pool below can resolve ids without
      // relying on a synchronous setItems updater read.
      let seeded: GuidedDesignItem[] = [];
      // Same analyze-by-name map built below, kept in scope for the generation
      // pool worker further down (outside this try block).
      let analyzedByName = new Map<string, AnalyzedCharacterDetails>();

      try {
        // Close the "guided sheets look different from expert mode" gap: run
        // the same /analyze step the expert CharacterSheetGenerator runs on
        // the Stage 1 chapter text, so characters get real appearance/
        // clothing/personality instead of a bare name. Non-fatal — if there's
        // no chapter text yet or the call fails, fall back to name-only like
        // before (same pattern as the canonicalIds glossary lookup below).
        try {
          const chapter = await getChapter(projectId);
          if (chapter?.content) {
            // #968: the converted chapter has almost no 그녀/그 left, so the glossary's gender
            // (read from the raw source) goes along with the text. {} when the gate is off.
            let characterSourceFacts: CharacterSourceFacts = {};
            try {
              characterSourceFacts = buildCharacterSourceFacts((await getIdConverter(projectId))?.glossary);
            } catch {
              // Non-fatal: analysis falls back to the text alone.
            }
            const analyzeRes = await fetch("/api/generate_character_sheet/analyze", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                text: chapter.content,
                characterSourceFacts: Object.keys(characterSourceFacts).length > 0 ? characterSourceFacts : undefined,
              }),
            });
            if (analyzeRes.ok) {
              const analyzeData = await analyzeRes.json();
              const analyzedCharacters: Array<AnalyzedCharacterDetails & { name?: string }> =
                analyzeData?.characters ?? [];
              analyzedByName = new Map(
                analyzedCharacters
                  .filter((c) => c.name)
                  .map((c) => [normalizeForMatch(c.name as string), c]),
              );
            }
          }
        } catch {
          // Non-fatal — characters fall back to name-only details.
        }

        // Persist style selection on the project doc (mirror TypeGenreStep) so
        // it survives reload and the in-memory project reflects it immediately.
        const existing = currentProject.guidedSettings;
        const aspectRatio = existing?.aspectRatio ?? DEFAULT_GUIDED_ASPECT;
        const guidedSettings: GuidedSettings = {
          // outputType/durationSeconds are required — fall back to the prior
          // step's persisted values (the guided flow always sets them in PR4).
          outputType: existing?.outputType ?? "trailer",
          durationSeconds: existing?.durationSeconds ?? 15,
          ...(existing?.genre ? { genre: existing.genre } : {}),
          aspectRatio,
          styleId: nextStyleId,
          stylePrompt,
        };
        await updateMetadata(projectId, { guidedSettings });
        setCurrentProject({ ...currentProject, guidedSettings });

        // Persist the style so Stage 7 (image generation) inherits it.
        await saveImageGenMeta(projectId, stylePrompt, aspectRatio);

        // Enumerate items: seed (or reuse) one character doc per summary name.
        const existingChars = await getCharacters(projectId);
        const byName = new Map(
          existingChars.map((c) => [c.name.trim().toLowerCase(), c]),
        );

        seeded = [];
        for (const name of names) {
          const match = byName.get(name.toLowerCase());
          const analyzed = analyzedByName.get(normalizeForMatch(name));
          let id: string;
          if (match) {
            id = match.id;
          } else {
            id = await saveCharacter(projectId, {
              name,
              age: analyzed?.age || "",
              gender: analyzed?.gender || "",
              traits: analyzed?.traits || "",
              appearance: analyzed?.appearance || "",
              clothing: analyzed?.clothing || "",
              personality: analyzed?.personality || "",
              backgroundStory: "",
            });
          }
          seeded.push({
            kind: "character",
            id,
            name,
            status: "pending",
            imageUrl: null,
          });
        }

        // Persist canonical IDs from the IDConverter glossary so that
        // collectCharacterRefs (useGuidedFrames) can match storyboard
        // imagePrompts that reference the ID form (e.g. C_HANYEOREUM_ORIGINAL_YOUNG)
        // instead of the human name produced by the adaptation LLM.
        try {
          const idDoc = await getIdConverter(projectId);
          const entities = idDoc?.glossary ?? [];
          if (entities.length > 0) {
            await Promise.all(
              seeded.map(({ id, name }) => {
                const entity = findGlossaryEntity(entities, name);
                if (!entity) return Promise.resolve();
                const canonicalIds = entity.variants.map((v) => v.id);
                return updateCharacter(projectId, id, { canonicalIds });
              }),
            );
          }
        } catch {
          // Non-fatal — frame generation falls back to name-only matching.
        }

        setItems(seeded);
      } catch (err) {
        runningRef.current = false;
        setError(
          err instanceof Error ? err.message : "Failed to prepare design step.",
        );
        setPhase("error");
        return;
      }

      // "캐릭터 설정하기" (character-setup mode, #2 backlog): land on the character
      // sheet with empty image boxes instead of auto-generating every portrait —
      // the director regenerates/uploads per character from there. Skip the
      // generation pool and go straight to "done" so the guided flow doesn't get
      // stuck waiting on a run that never starts (the completion watcher below
      // only fires once runningRef is true).
      if (options?.skipAutoGenerate) {
        setPhase("done");
        return;
      }

      // Run generation via a small concurrency pool.
      runningRef.current = true;
      setPhase("running");

      const queue = [...names];
      // Resolve ids alongside names from the just-built seeded list (in scope),
      // rather than relying on a synchronous setItems updater read.
      const idByName = new Map(seeded.map((it) => [it.name, it.id]));

      const worker = async () => {
        for (;;) {
          const name = queue.shift();
          if (name === undefined) break;
          const id = idByName.get(name);
          if (!id) continue;
          const analyzed = analyzedByName.get(normalizeForMatch(name));
          await generateCharacter(projectId, id, name, genre, stylePrompt, analyzed);
        }
      };

      const pool = Array.from(
        { length: Math.min(CHAR_CONCURRENCY, names.length) },
        () => worker(),
      );
      await Promise.all(pool);
    },
    [
      currentProjectId,
      currentProject,
      storyAdaptation.result,
      setCurrentProject,
      generateCharacter,
    ],
  );

  // ── Single-item re-run ────────────────────────────────────────────────────
  const regenerateItem = useCallback(
    async (item: GuidedDesignItem) => {
      const projectId = currentProjectId;
      if (!projectId) return;
      if (item.kind !== "character") return; // only characters wired (see scope note)

      const genre = currentProject?.guidedSettings?.genre?.trim() || "";
      const stylePrompt =
        stylePromptRef.current ||
        resolveStylePrompt(currentProject?.guidedSettings?.styleId ?? "anime-2d");

      // Read back whatever appearance/clothing/personality the initial seeding
      // analyze step saved on this character doc (see selectStyleAndRun) —
      // avoids re-running analyze on every single regenerate.
      let analyzed: AnalyzedCharacterDetails | undefined;
      try {
        const chars = await getCharacters(projectId);
        const char = chars.find((c) => c.id === item.id);
        if (char && (char.appearance || char.clothing || char.personality)) {
          analyzed = {
            age: char.age,
            gender: char.gender,
            traits: char.traits,
            appearance: char.appearance,
            clothing: char.clothing,
            personality: char.personality,
          };
        }
      } catch {
        // Non-fatal — falls back to name-only details.
      }

      runningRef.current = true;
      setPhase("running");
      await generateCharacter(projectId, item.id, item.name, genre, stylePrompt, analyzed);
    },
    [currentProjectId, currentProject, generateCharacter],
  );

  // ── Completion watcher ────────────────────────────────────────────────────
  // Gated by runningRef so it only reacts to OUR run(). All items terminal →
  // done. (We surface per-item failures inline rather than failing the whole
  // run; a hard submit error sets phase='error' directly in selectStyleAndRun.)
  useEffect(() => {
    if (!runningRef.current) return;
    if (items.length === 0) return;
    const allTerminal = items.every(
      (it) => it.status === "completed" || it.status === "failed",
    );
    if (allTerminal) {
      runningRef.current = false;
      setPhase("done");
    }
  }, [items]);

  return {
    phase,
    error,
    items,
    styleId,
    hydrating,
    selectStyleAndRun,
    regenerateItem,
    reset,
  };
}
