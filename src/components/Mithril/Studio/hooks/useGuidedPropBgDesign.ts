"use client";

import { isAdultProject } from '../../config/projectTypes';
import { withAdultHeader } from '@/lib/ai/adultRequest';
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMithril } from "../../MithrilContext";
import { useProject } from "@/contexts/ProjectContext";
import { getIdConverter } from "../../services/firestore/idConverter";
import {
  getProps,
  saveProp,
  updatePropDesignSheetImage,
  savePropDesignerSettings,
} from "../../services/firestore/propDesigner";
import {
  getBackgrounds,
  saveBackground,
  updateBackgroundAngleImage,
  updateBackgroundReferenceData,
  saveBgSheetSettings,
} from "../../services/firestore/bgSheet";
import {
  uploadPropDesignSheetImage,
  uploadBackgroundImage,
} from "../../services/s3";
import { getProjectStylePrompt, resolveStylePrompt, type GuidedStyleId } from "../styleConfig";
import { recordPromptProvenance } from "../../services/firestore";
import type { PromptProvenance } from "@/lib/ai/prompts/provenance";
import { findPersonAssoc, stripPersonAssoc } from "@/lib/ai/personExclusion";
import { isMockPipelineEnabled, mockDelay, MOCK_IMAGE_URL, MOCK_PROP_ITEMS } from "../mockPipeline";
import { useLanguage } from "@/contexts/LanguageContext";
import { dedupeBgNames, resolveBgName } from "../bgNames";

export type GuidedPropBgPhase =
  | "idle"
  | "detecting"
  | "generating"
  | "done"
  | "error";

export interface GuidedPropBgItem {
  kind: "prop" | "background";
  id: string;
  name: string;
  status: "pending" | "generating" | "completed" | "failed";
  imageUrl: string | null;
  prompt: string;
  error?: string;
}

export interface UseGuidedPropBgDesign {
  phase: GuidedPropBgPhase;
  error: string | null;
  propItems: GuidedPropBgItem[];
  bgItems: GuidedPropBgItem[];
  hydrating: boolean;
  run: () => Promise<void>;
  /**
   * Resumes generation for whatever is already seeded in `propItems`/`bgItems`
   * (from Firestore hydration) without re-detecting — for a run that was
   * interrupted after props/backgrounds were saved but before every image
   * finished. Unlike `run()`, this never re-seeds, so it can't duplicate
   * prop/background documents.
   */
  resumeGeneration: () => Promise<void>;
  regenerateProp: (item: GuidedPropBgItem) => Promise<void>;
  regenerateBg: (item: GuidedPropBgItem) => Promise<void>;
  reset: () => void;
}

const PROP_CONCURRENCY = 3;
// z-image-turbo runs as an async server-side job, so several can be in flight at once.
const BG_CONCURRENCY = 5;
const BG_ANGLE = "medium";

/** Runs `worker` over `items` with up to `concurrency` in flight at once. */
async function runQueue<T>(
  items: T[],
  concurrency: number,
  worker: (item: T) => Promise<void>,
): Promise<void> {
  const queue = [...items];
  const runWorker = async () => {
    for (;;) {
      const item = queue.shift();
      if (!item) break;
      await worker(item);
    }
  };
  await Promise.all(
    Array.from({ length: Math.min(concurrency, Math.max(1, items.length)) }, () => runWorker()),
  );
}

/** Short, readable tile label derived from a background description. */
function deriveBgName(description: string, index: number): string {
  const firstClause = description.split(/[.,;\n]/)[0]?.trim() ?? "";
  if (!firstClause) return `Background ${index + 1}`;
  return firstClause.length <= 60
    ? firstClause
    : `${firstClause.slice(0, 57).trimEnd()}…`;
}

/**
 * Build a background image prompt that keeps the chosen visual style dominant.
 * The style is anchored at BOTH ends of the prompt because the z-image model
 * weights leading and trailing tokens heavily — without the trailing anchor an
 * animation style tends to drift to a photoreal render.
 */
export function buildBgImagePrompt(stylePrompt: string, description: string): string {
  return `${stylePrompt}. Background art, environment only, no characters or people. ${description}. Wide establishing shot. Art style: ${stylePrompt}.`;
}

/**
 * Negative prompt that suppresses photo-realism for every non-live-action
 * style. Deliberately omits "3d render"/"cgi" so stylized-3D presets (Pixar,
 * 3D Anime) aren't fought. Empty for the live-action preset, which wants
 * realism.
 */
export function buildBgNegativePrompt(styleId: string | undefined): string {
  if (styleId === "live-action") return "";
  return "photorealistic, photograph, photo, realistic photograph, hyperrealistic, dslr, stock photo, live action footage";
}

export function useGuidedPropBgDesign(): UseGuidedPropBgDesign {
  const {
    storyboardGenerator,
    customApiKey,
    isLoading: projectLoading,
  } = useMithril();
  const { language } = useLanguage();
  const { currentProject, currentProjectId } = useProject();
  const isAdult = isAdultProject(currentProject);

  // Style-aware negatives are stable per project run; recompute only on change.
  const bgNegativePrompt = useMemo(
    () => buildBgNegativePrompt(currentProject?.guidedSettings?.styleId),
    [currentProject?.guidedSettings?.styleId],
  );

  const [phase, setPhase] = useState<GuidedPropBgPhase>("idle");
  const [error, setError] = useState<string | null>(null);
  const [propItems, setPropItems] = useState<GuidedPropBgItem[]>([]);
  const [bgItems, setBgItems] = useState<GuidedPropBgItem[]>([]);
  const [hydrating, setHydrating] = useState(true);

  const runningRef = useRef(false);
  const hydratedRef = useRef(false);
  const stylePromptRef = useRef<string>("");

  const resetRefs = useCallback(() => {
    runningRef.current = false;
  }, []);

  const reset = useCallback(() => {
    resetRefs();
    setPhase("idle");
    setError(null);
    setPropItems([]);
    setBgItems([]);
  }, [resetRefs]);

  // Reset on project change and re-arm resume hydration.
  useEffect(() => {
    resetRefs();
    hydratedRef.current = false;
    setHydrating(true);
    setPhase("idle");
    setError(null);
    setPropItems([]);
    setBgItems([]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

  // Mount-time resume: rehydrate from Firestore if sheets were already generated.
  useEffect(() => {
    if (hydratedRef.current) return;
    if (projectLoading) return;
    const projectId = currentProjectId;
    if (!projectId) return;
    // Nothing to resume if storyboard isn't available yet.
    if (storyboardGenerator.scenes.length === 0) {
      setHydrating(false);
      return;
    }

    hydratedRef.current = true;
    let cancelled = false;

    void (async () => {
      try {
        const [savedProps, savedBgs] = await Promise.all([
          getProps(projectId),
          getBackgrounds(projectId),
        ]);

        const hydratedProps: GuidedPropBgItem[] = savedProps
          .filter((p) => p.category === "object")
          .map((p) => ({
            kind: "prop" as const,
            id: p.id,
            name: p.name,
            status: p.designSheetImageRef
              ? ("completed" as const)
              : ("pending" as const),
            imageUrl: p.designSheetImageRef
              ? `${p.designSheetImageRef}?t=${Date.now()}`
              : null,
            prompt: p.designSheetPrompt || "",
          }));

        const hydratedBgs: GuidedPropBgItem[] = savedBgs.map((bg) => {
          const mediumAngle = bg.angles.find(
            (a) => a.angle === BG_ANGLE && a.imageRef,
          );
          return {
            kind: "background" as const,
            id: bg.id,
            name: bg.name,
            status: mediumAngle ? ("completed" as const) : ("pending" as const),
            imageUrl: mediumAngle
              ? `${mediumAngle.imageRef}?t=${Date.now()}`
              : null,
            prompt:
              mediumAngle?.prompt ||
              bg.description ||
              "",
          };
        });

        if (cancelled) return;
        const anyCompleted =
          hydratedProps.some((it) => it.status === "completed") ||
          hydratedBgs.some((it) => it.status === "completed");
        setPropItems(hydratedProps);
        setBgItems(hydratedBgs);
        if (anyCompleted) {
          setPhase("done");
        }
      } catch {
        // Leave idle — run() will re-detect.
      } finally {
        // Always clear the hydrating flag — even when this run was cancelled by
        // a dep change (projectLoading / scenes.length). hydratedRef stays true,
        // so a superseding effect run early-returns without re-hydrating; if we
        // gated this on !cancelled, nothing else would turn the flag off and
        // pbHydrating would stay stuck at true forever.
        setHydrating(false);
      }
    })();

    return () => {
      // NOTE: do NOT reset hydratedRef here. This effect must hydrate at most
      // once per project. run() toggles MithrilContext.isLoading and the
      // storyboard subscription re-pushes scenes during generation, both of
      // which re-fire this effect's deps. Re-hydrating then re-reads Firestore
      // (where in-flight items are still `pending`) and clobbers the live
      // generating/completed state, leaving the design tiles stuck loading.
      // Project changes are handled by the [currentProjectId] reset effect.
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectLoading, currentProjectId, storyboardGenerator.scenes.length]);

  const patchPropItem = useCallback(
    (id: string, patch: Partial<GuidedPropBgItem>) => {
      setPropItems((prev) =>
        prev.map((it) => (it.id === id ? { ...it, ...patch } : it)),
      );
    },
    [],
  );

  const patchBgItem = useCallback(
    (id: string, patch: Partial<GuidedPropBgItem>) => {
      setBgItems((prev) =>
        prev.map((it) => (it.id === id ? { ...it, ...patch } : it)),
      );
    },
    [],
  );

  const generatePropItem = useCallback(
    async (projectId: string, item: GuidedPropBgItem) => {
      patchPropItem(item.id, { status: "generating", imageUrl: null, error: undefined });
      try {
        if (isMockPipelineEnabled()) {
          await mockDelay(400);
          await updatePropDesignSheetImage(projectId, item.id, MOCK_IMAGE_URL, item.prompt);
          patchPropItem(item.id, {
            status: "completed",
            imageUrl: `${MOCK_IMAGE_URL}?t=${Date.now()}`,
          });
          return;
        }

        const res = await fetch("/api/generate_prop_sheet/generate-image", {
          method: "POST",
          headers: withAdultHeader({ "Content-Type": "application/json" }, isAdult),
          body: JSON.stringify({
            prompt: item.prompt,
            aspectRatio: "16:9",
            customApiKey: customApiKey || undefined,
          }),
        });
        const data = await res.json() as { error?: string; imageBase64?: string };
        if (!res.ok) throw new Error(data?.error || "Prop image generation failed.");
        if (!data.imageBase64) throw new Error("No image was generated.");
        const url = await uploadPropDesignSheetImage(
          projectId,
          item.id,
          data.imageBase64,
        );
        await updatePropDesignSheetImage(projectId, item.id, url, item.prompt);
        patchPropItem(item.id, {
          status: "completed",
          imageUrl: `${url}?t=${Date.now()}`,
        });
      } catch (err) {
        patchPropItem(item.id, {
          status: "failed",
          error: err instanceof Error ? err.message : "Unknown error",
        });
      }
    },
    [isAdult, customApiKey, patchPropItem],
  );

  const generateBgItem = useCallback(
    async (projectId: string, item: GuidedPropBgItem) => {
      patchBgItem(item.id, { status: "generating", imageUrl: null, error: undefined });
      try {
        if (isMockPipelineEnabled()) {
          await mockDelay(400);
          await updateBackgroundAngleImage(
            projectId,
            item.id,
            BG_ANGLE,
            MOCK_IMAGE_URL,
            item.prompt,
            item.name,
          );
          await updateBackgroundReferenceData(projectId, item.id, { referenceImageRef: MOCK_IMAGE_URL }, item.name);
          patchBgItem(item.id, {
            status: "completed",
            imageUrl: `${MOCK_IMAGE_URL}?t=${Date.now()}`,
          });
          return;
        }

        const requestImage = async (prompt: string) => {
          const response = await fetch("/api/generate_bg_sheet/generate-image", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              prompt,
              aspectRatio: "16:9",
              negativePrompt: bgNegativePrompt || undefined,
            }),
          });
          const body = await response.json() as {
            error?: string;
            imageBase64?: string;
            promptProvenance?: PromptProvenance;
          };
          return { response, body };
        };

        let usedPrompt = item.prompt;
        let { response: res, body: data } = await requestImage(usedPrompt);
        // The person-exclusion guard rejects any description that mentions a person. Rather than
        // failing the whole background, drop the offending sentences and try once more.
        if (!res.ok && res.status === 400) {
          const stripped = stripPersonAssoc(item.prompt);
          if (stripped !== item.prompt && findPersonAssoc(item.prompt) !== null) {
            usedPrompt = stripped;
            ({ response: res, body: data } = await requestImage(usedPrompt));
          }
        }
        if (!res.ok) throw new Error(data?.error || "Background image generation failed.");

        // #712 — direct routes are the pipeline's only unversioned edge
        // (logAICall is a prod no-op). Best-effort inside the helper.
        await recordPromptProvenance(projectId, data.promptProvenance);
        if (!data.imageBase64) throw new Error("No image was generated.");
        const url = await uploadBackgroundImage(
          projectId,
          item.id,
          BG_ANGLE,
          data.imageBase64,
        );
        await updateBackgroundAngleImage(
          projectId,
          item.id,
          BG_ANGLE,
          url,
          usedPrompt,
          item.name,
        );
        // The background sheet shows a single master image per background, so the generated
        // image is also stored as the master reference (otherwise the sheet card looks empty).
        await updateBackgroundReferenceData(projectId, item.id, { referenceImageRef: url }, item.name);
        patchBgItem(item.id, {
          status: "completed",
          imageUrl: `${url}?t=${Date.now()}`,
        });
      } catch (err) {
        patchBgItem(item.id, {
          status: "failed",
          error: err instanceof Error ? err.message : "Unknown error",
        });
      }
    },
    [patchBgItem, bgNegativePrompt],
  );

  const run = useCallback(async () => {
    if (runningRef.current) return;
    const projectId = currentProjectId;
    if (!projectId || !currentProject) {
      setError("No project selected.");
      setPhase("error");
      return;
    }
    if (storyboardGenerator.scenes.length === 0) {
      setError("Generate the storyboard first.");
      setPhase("error");
      return;
    }

    const stylePrompt =
      getProjectStylePrompt(currentProject) ||
      (currentProject.guidedSettings?.stylePrompt ??
        resolveStylePrompt(
          (currentProject.guidedSettings?.styleId as GuidedStyleId) ?? "anime-2d",
        ));
    stylePromptRef.current = stylePrompt;
    const genre = currentProject.guidedSettings?.genre?.trim() ?? "";
    const scenes = storyboardGenerator.scenes;

    runningRef.current = true;
    setPhase("detecting");
    setError(null);
    setPropItems([]);
    setBgItems([]);

    try {
      // Persist settings before generation so data is linked even if interrupted.
      await Promise.all([
        savePropDesignerSettings(projectId, {
          styleKeyword: stylePrompt,
          propBasePrompt: "",
          genre,
        }),
        saveBgSheetSettings(projectId, {
          styleKeyword: stylePrompt,
          backgroundBasePrompt: "",
        }),
      ]);
    } catch {
      // Non-fatal: continue even if settings write fails.
    }

    // ── Prop detection ────────────────────────────────────────────────────────
    let seededProps: GuidedPropBgItem[] = [];
    if (isMockPipelineEnabled()) {
      await mockDelay(400);
      for (const mockItem of MOCK_PROP_ITEMS) {
        const prompt = `${mockItem.description}, ${stylePrompt}`;
        try {
          const propId = await saveProp(projectId, {
            name: mockItem.name,
            category: "object",
            description: mockItem.description,
            descriptionKo: mockItem.description,
            appearingClips: [],
            contextPrompts: [],
            designSheetPrompt: prompt,
          });
          seededProps.push({
            kind: "prop",
            id: propId,
            name: mockItem.name,
            status: "pending",
            imageUrl: null,
            prompt,
          });
        } catch {
          // Non-fatal: skip this item, keep the rest.
        }
      }
    } else {
      try {
        const idConverterDoc = await getIdConverter(projectId);
        const objectIds = (idConverterDoc?.glossary ?? [])
          .filter((e) => e.type === "ITEM")
          .flatMap((e) => e.variants.map((v) => v.id));

        if (objectIds.length > 0) {
          const detectRes = await fetch("/api/generate_prop_sheet/detect", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              scenes,
              objectIds,
              genre,
              customApiKey: customApiKey || undefined,
            }),
          });
          const detectData = await detectRes.json() as { promptProvenance?: PromptProvenance[]; objects?: Array<{ name: string; description?: string; descriptionKo?: string; appearingClips?: string[]; contextPrompts?: Array<{ clipId: string; text: string; refFileName?: string }>; productSheetPrompt?: string }> };
          if (detectRes.ok) await recordPromptProvenance(projectId, detectData.promptProvenance);
          if (detectRes.ok && Array.isArray(detectData.objects)) {
            for (const obj of detectData.objects) {
              const prompt = obj.productSheetPrompt
                ? `${obj.productSheetPrompt}, ${stylePrompt}`
                : `Prop design sheet: ${obj.name}, ${stylePrompt}`;
              const propId = await saveProp(projectId, {
                name: obj.name,
                category: "object",
                description: obj.description || "",
                descriptionKo: obj.descriptionKo || "",
                appearingClips: obj.appearingClips || [],
                contextPrompts: obj.contextPrompts || [],
                designSheetPrompt: prompt,
              });
              seededProps.push({
                kind: "prop",
                id: propId,
                name: obj.name,
                status: "pending",
                imageUrl: null,
                prompt,
              });
            }
          }
        }
      } catch {
        // Non-fatal: prop detection failure doesn't abort bg.
      }
    }
    setPropItems(seededProps);

    // ── Background derivation (aligned with the storyboard) ────────────────────
    // Single source of truth: the storyboard's own per-clip background data — NOT
    // a re-analysis of the raw prose (which drifts from what was actually boarded
    // and can hallucinate locations). We group clips by their location key
    // (backgroundId is "<locationKey>-<angle>") and use the clip's backgroundPrompt
    // as the description, mirroring MithrilContext.buildPrevPartContext. First clip
    // seen for a location wins, preserving storyboard order.
    const bgRegistry = new Map<string, string>(); // locationKey -> backgroundPrompt
    for (const scene of scenes) {
      for (const clip of scene.clips) {
        const description = clip.backgroundPrompt?.trim();
        if (!description) continue;
        // Fall back to the description as the key when a clip lacks a backgroundId,
        // so a background is never dropped (identical descriptions still dedupe).
        const locationKey =
          clip.backgroundId?.split("-", 1)[0]?.trim() || description;
        if (!bgRegistry.has(locationKey)) {
          bgRegistry.set(locationKey, description);
        }
      }
    }

    // Short, distinct display names: descriptions all open with the same style/shot wording, so
    // the old first-clause name made every background look identical. Resolved in parallel with a
    // timeout and a local fallback, so naming can never block or fail the run.
    const bgDescriptions = Array.from(bgRegistry.values());
    const resolvedBgNames = dedupeBgNames(
      await Promise.all(
        bgDescriptions.map((description, i) =>
          isMockPipelineEnabled()
            ? Promise.resolve(deriveBgName(description, i))
            : resolveBgName(description, language === "en" ? "en" : "ko", customApiKey, deriveBgName(description, i)),
        ),
      ),
    );

    let seededBgs: GuidedPropBgItem[] = [];
    let bgIndex = 0;
    for (const description of bgDescriptions) {
      const name = resolvedBgNames[bgIndex];
      const prompt = buildBgImagePrompt(stylePrompt, description);
      try {
        const bgId = await saveBackground(projectId, {
          name,
          description,
          angles: [],
        });
        seededBgs.push({
          kind: "background",
          id: bgId,
          name,
          status: "pending",
          imageUrl: null,
          prompt,
        });
      } catch {
        // Non-fatal: skip this background, keep the rest.
      }
      bgIndex++;
    }
    setBgItems(seededBgs);

    if (seededProps.length === 0 && seededBgs.length === 0) {
      runningRef.current = false;
      setPhase("done");
      return;
    }

    setPhase("generating");

    // ── Batch generation (props + bgs in parallel) ────────────────────────────
    await Promise.all([
      runQueue(seededProps, PROP_CONCURRENCY, (item) => generatePropItem(projectId, item)),
      runQueue(seededBgs, BG_CONCURRENCY, (item) => generateBgItem(projectId, item)),
    ]);

    runningRef.current = false;
    setPhase("done");
  }, [
    currentProjectId,
    currentProject,
    storyboardGenerator.scenes,
    customApiKey,
    language,
    generatePropItem,
    generateBgItem,
  ]);

  const resumeGeneration = useCallback(async () => {
    if (runningRef.current) return;
    const projectId = currentProjectId;
    if (!projectId) {
      setError("No project selected.");
      setPhase("error");
      return;
    }
    if (storyboardGenerator.scenes.length === 0) {
      setError("Generate the storyboard first.");
      setPhase("error");
      return;
    }

    const pendingProps = propItems.filter((it) => it.status !== "completed");
    const pendingBgs = bgItems.filter((it) => it.status !== "completed");
    if (pendingProps.length === 0 && pendingBgs.length === 0) {
      setPhase("done");
      return;
    }

    runningRef.current = true;
    setError(null);
    setPhase("generating");

    await Promise.all([
      runQueue(pendingProps, PROP_CONCURRENCY, (item) => generatePropItem(projectId, item)),
      runQueue(pendingBgs, BG_CONCURRENCY, (item) => generateBgItem(projectId, item)),
    ]);

    runningRef.current = false;
    setPhase("done");
  }, [
    currentProjectId,
    storyboardGenerator.scenes.length,
    propItems,
    bgItems,
    generatePropItem,
    generateBgItem,
  ]);

  const regenerateProp = useCallback(
    async (item: GuidedPropBgItem) => {
      const projectId = currentProjectId;
      if (!projectId || item.kind !== "prop") return;
      const prompt =
        item.prompt ||
        `Prop design sheet: ${item.name}, ${stylePromptRef.current}`;
      await generatePropItem(projectId, { ...item, prompt });
    },
    [currentProjectId, generatePropItem],
  );

  const regenerateBg = useCallback(
    async (item: GuidedPropBgItem) => {
      const projectId = currentProjectId;
      if (!projectId || item.kind !== "background") return;
      await generateBgItem(projectId, item);
    },
    [currentProjectId, generateBgItem],
  );

  return {
    phase,
    error,
    propItems,
    bgItems,
    hydrating,
    run,
    resumeGeneration,
    regenerateProp,
    regenerateBg,
    reset,
  };
}
