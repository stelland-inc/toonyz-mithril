"use client";

import { useCallback, useEffect, useRef, useState } from "react";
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
  saveBgSheetSettings,
} from "../../services/firestore/bgSheet";
import {
  uploadPropDesignSheetImage,
  uploadBackgroundImage,
} from "../../services/s3";
import { resolveStylePrompt, type GuidedStyleId } from "../styleConfig";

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
  regenerateProp: (item: GuidedPropBgItem) => Promise<void>;
  regenerateBg: (item: GuidedPropBgItem) => Promise<void>;
  reset: () => void;
}

const PROP_CONCURRENCY = 2;
const BG_CONCURRENCY = 2;
const BG_ANGLE = "medium";
const BG_TEXT_LIMIT = 30_000;

export function useGuidedPropBgDesign(): UseGuidedPropBgDesign {
  const {
    storyboardGenerator,
    storySplitter,
    customApiKey,
    isLoading: projectLoading,
  } = useMithril();
  const { currentProject, currentProjectId } = useProject();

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
        if (!cancelled) setHydrating(false);
      }
    })();

    return () => {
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
        const res = await fetch("/api/generate_prop_sheet/generate-image", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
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
    [customApiKey, patchPropItem],
  );

  const generateBgItem = useCallback(
    async (projectId: string, item: GuidedPropBgItem) => {
      patchBgItem(item.id, { status: "generating", imageUrl: null, error: undefined });
      try {
        const res = await fetch("/api/generate_bg_sheet/generate-image", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ prompt: item.prompt, aspectRatio: "16:9" }),
        });
        const data = await res.json() as { error?: string; imageBase64?: string };
        if (!res.ok) throw new Error(data?.error || "Background image generation failed.");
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
          item.prompt,
          item.name,
          "",
        );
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
    [patchBgItem],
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
      currentProject.guidedSettings?.stylePrompt ??
      resolveStylePrompt(
        (currentProject.guidedSettings?.styleId as GuidedStyleId) ?? "anime-2d",
      );
    stylePromptRef.current = stylePrompt;
    const genre = currentProject.guidedSettings?.genre?.trim() ?? "";
    const scenes = storyboardGenerator.scenes;
    const storyText =
      storySplitter.result?.parts?.[0]?.text ||
      scenes.flatMap((s) => s.clips.map((c) => c.story)).filter(Boolean).join("\n\n");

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
        const detectData = await detectRes.json() as { objects?: Array<{ name: string; description?: string; descriptionKo?: string; appearingClips?: string[]; contextPrompts?: Array<{ clipId: string; text: string; refFileName?: string }>; productSheetPrompt?: string }> };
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
    setPropItems(seededProps);

    // ── Background detection ──────────────────────────────────────────────────
    let seededBgs: GuidedPropBgItem[] = [];
    console.log("[PropBg] storyText length:", storyText.length, "storySplitter.result:", storySplitter.result);
    if (storyText.trim()) {
      try {
        const analyzeRes = await fetch("/api/generate_bg_sheet/analyze", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: storyText.substring(0, BG_TEXT_LIMIT) }),
        });
        const analyzeData = await analyzeRes.json() as { backgrounds?: Array<{ name: string; description: string }> };
        if (analyzeRes.ok && Array.isArray(analyzeData.backgrounds)) {
          for (const bg of analyzeData.backgrounds) {
            const prompt = `${stylePrompt} background art: ${bg.description}, establishing shot, cinematic, high quality`;
            const bgId = await saveBackground(projectId, {
              name: bg.name,
              description: bg.description,
              angles: [],
            });
            seededBgs.push({
              kind: "background",
              id: bgId,
              name: bg.name,
              status: "pending",
              imageUrl: null,
              prompt,
            });
          }
        }
      } catch {
        // Non-fatal: continue with 0 bgs.
      }
    }
    setBgItems(seededBgs);

    if (seededProps.length === 0 && seededBgs.length === 0) {
      runningRef.current = false;
      setPhase("done");
      return;
    }

    setPhase("generating");

    // ── Batch generation (props + bgs in parallel) ────────────────────────────
    const propQueue = [...seededProps];
    const bgQueue = [...seededBgs];

    const propWorker = async () => {
      for (;;) {
        const item = propQueue.shift();
        if (!item) break;
        await generatePropItem(projectId, item);
      }
    };
    const bgWorker = async () => {
      for (;;) {
        const item = bgQueue.shift();
        if (!item) break;
        await generateBgItem(projectId, item);
      }
    };

    await Promise.all([
      ...Array.from(
        { length: Math.min(PROP_CONCURRENCY, Math.max(1, seededProps.length)) },
        () => propWorker(),
      ),
      ...Array.from(
        { length: Math.min(BG_CONCURRENCY, Math.max(1, seededBgs.length)) },
        () => bgWorker(),
      ),
    ]);

    runningRef.current = false;
    setPhase("done");
  }, [
    currentProjectId,
    currentProject,
    storyboardGenerator.scenes,
    storySplitter.result,
    customApiKey,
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
    regenerateProp,
    regenerateBg,
    reset,
  };
}
