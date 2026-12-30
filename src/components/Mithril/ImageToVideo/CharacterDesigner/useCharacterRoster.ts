"use client";

import { useState, useCallback, useRef, useEffect } from 'react';
import type { MangaPage } from '../ImageSplitter/types';
import { CharacterRosterEntry, getPanelColorizerMeta, saveCharacterRoster, updateCharacterPaletteColors, updateCharacterSheetUrl } from '../../services/firestore/panelColorizer';
import { updateCharacterIdsAcrossPanels } from '../../services/firestore/imageSplitter';
import { uploadI2VCharacterRefImage, uploadI2VCharacterSheetImage, deleteI2VCharacterSheetImage } from '../../services/s3/images';
import { useCostTracker } from '../../CostContext';
import { recordPromptProvenance } from '../../services/firestore';
import type { PromptProvenance } from '@/lib/ai/prompts/provenance';
import { withAdultHeader } from '@/lib/ai/adultRequest';

interface UseCharacterRosterParams {
  projectId: string | null;
  pages: MangaPage[];
  cropPanelFromSource: (url: string, box2d: number[], w: number, h: number) => Promise<string>;
  customApiKey?: string;
  toast: (opts: { title: string; description?: string; variant?: 'default' | 'destructive' }) => void;
  /** 12-17: the project is adult (NSFW); its palette read stays on Gemini (X-Mithril-Adult header). */
  isNsfw?: boolean;
}

interface UseCharacterRosterReturn {
  roster: CharacterRosterEntry[];
  isMutating: boolean;
  isSuggestingPalette: boolean;
  artDirection: string;
  setArtDirection: (v: string) => void;
  reloadRoster: () => Promise<void>;
  addCustomCharacter: (name: string, description?: string) => Promise<void>;
  renameCharacter: (id: string, newName: string) => Promise<void>;
  deleteCharacter: (id: string) => Promise<void>;
  mergeCharacters: (sourceId: string, targetId: string) => Promise<void>;
  rePickReference: (characterId: string, panelId: string, pageId: string) => Promise<void>;
  generateSheet: (characterId: string) => Promise<void>;
  suggestPalette: (opts?: { characterId?: string }) => Promise<void>;
  updateColor: (characterId: string, role: string, hex: string) => Promise<void>;
}

/**
 * Crop a base64 image using box_2d coordinates (0-1000 scale).
 * Returns a base64 jpeg string (no data-URI prefix).
 */
export async function cropBase64ByBox2d(sourceBase64: string, box2d: number[]): Promise<string> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      try {
        const [ymin, xmin, ymax, xmax] = box2d;
        const w = img.naturalWidth || img.width;
        const h = img.naturalHeight || img.height;

        const cropX = (xmin / 1000) * w;
        const cropY = (ymin / 1000) * h;
        const cropW = ((xmax - xmin) / 1000) * w;
        const cropH = ((ymax - ymin) / 1000) * h;

        const canvas = document.createElement('canvas');
        canvas.width = Math.max(1, Math.round(cropW));
        canvas.height = Math.max(1, Math.round(cropH));
        const ctx = canvas.getContext('2d');
        if (!ctx) {
          reject(new Error('Failed to get canvas context'));
          return;
        }
        ctx.drawImage(img, cropX, cropY, cropW, cropH, 0, 0, canvas.width, canvas.height);
        const dataUrl = canvas.toDataURL('image/jpeg', 0.9);
        const base64 = dataUrl.includes(',') ? dataUrl.split(',')[1] : dataUrl;
        resolve(base64);
      } catch (err) {
        reject(err);
      }
    };
    img.onerror = () => reject(new Error('Failed to load image for crop'));

    // Support both data-URI and raw base64
    if (sourceBase64.startsWith('data:')) {
      img.src = sourceBase64;
    } else {
      img.src = `data:image/jpeg;base64,${sourceBase64}`;
    }
  });
}

function isS3OrCloudfrontUrl(url: string): boolean {
  let hostname: string | null = null;
  try {
    hostname = new URL(url).hostname.toLowerCase();
  } catch {
    return false;
  }
  return (
    hostname === 's3.amazonaws.com' ||
    hostname.endsWith('.s3.amazonaws.com') ||
    hostname === 's3.ap-northeast-2.amazonaws.com' ||
    hostname.endsWith('.s3.ap-northeast-2.amazonaws.com') ||
    hostname.endsWith('.cloudfront.net')
  );
}

/**
 * Crop a panel region (box_2d, 0-1000 scale) from a source page image URL.
 * Returns a base64 data-URI jpeg. Proxies S3/CloudFront URLs to avoid CORS.
 */
export async function cropPanelFromSource(
  sourceImageUrl: string,
  box_2d: number[],
  width: number,
  height: number
): Promise<string> {
  return new Promise(async (resolve, reject) => {
    const img = new Image();

    let imageSrc = sourceImageUrl;
    if (isS3OrCloudfrontUrl(sourceImageUrl)) {
      try {
        const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(sourceImageUrl)}`;
        const response = await fetch(proxyUrl);
        if (!response.ok) {
          reject(new Error('Failed to fetch image through proxy'));
          return;
        }
        const blob = await response.blob();
        imageSrc = URL.createObjectURL(blob);
      } catch (error) {
        reject(error);
        return;
      }
    } else if (!sourceImageUrl.startsWith('blob:') && !sourceImageUrl.startsWith('data:')) {
      img.crossOrigin = 'anonymous';
    }

    img.onload = () => {
      try {
        const [ymin, xmin, ymax, xmax] = box_2d;
        // The stored page can be smaller than the uploaded one `width` and `height` describe.
        const sourceWidth = img.naturalWidth || width;
        const sourceHeight = img.naturalHeight || height;
        const cropX = (xmin / 1000) * sourceWidth;
        const cropY = (ymin / 1000) * sourceHeight;
        const cropWidth = ((xmax - xmin) / 1000) * sourceWidth;
        const cropHeight = ((ymax - ymin) / 1000) * sourceHeight;

        const canvas = document.createElement('canvas');
        canvas.width = cropWidth;
        canvas.height = cropHeight;
        const ctx = canvas.getContext('2d');
        if (!ctx) {
          reject(new Error('Failed to get canvas context'));
          return;
        }
        ctx.drawImage(img, cropX, cropY, cropWidth, cropHeight, 0, 0, cropWidth, cropHeight);
        const result = canvas.toDataURL('image/jpeg', 0.9);

        if (imageSrc.startsWith('blob:') && imageSrc !== sourceImageUrl) {
          URL.revokeObjectURL(imageSrc);
        }
        resolve(result);
      } catch (error) {
        reject(error);
      }
    };

    img.onerror = () => {
      if (imageSrc.startsWith('blob:') && imageSrc !== sourceImageUrl) {
        URL.revokeObjectURL(imageSrc);
      }
      reject(new Error('Failed to load image'));
    };

    img.src = imageSrc;
  });
}

export function useCharacterRoster({
  projectId,
  pages,
  cropPanelFromSource,
  customApiKey,
  toast,
  isNsfw = false,
}: UseCharacterRosterParams): UseCharacterRosterReturn {
  const [roster, setRoster] = useState<CharacterRosterEntry[]>([]);
  const [isMutating, setIsMutating] = useState(false);
  const [isSuggestingPalette, setIsSuggestingPalette] = useState(false);
  const [artDirection, setArtDirection] = useState('');
  const { trackImageGeneration } = useCostTracker();

  // Mirror the latest roster in a ref so async callbacks can read the current
  // entry synchronously. Reading state via a `setRoster` updater side-effect is
  // unreliable — the updater runs during React's commit phase, not at call time.
  const rosterRef = useRef<CharacterRosterEntry[]>([]);
  useEffect(() => {
    rosterRef.current = roster;
  }, [roster]);

  const reloadRoster = useCallback(async () => {
    if (!projectId) return;
    try {
      const meta = await getPanelColorizerMeta(projectId);
      if (meta?.characterPalettes) {
        setRoster(
          meta.characterPalettes.map((p) => ({
            id: p.id,
            name: p.name,
            description: p.description,
            referenceS3Url: p.referenceS3Url,
            sheetS3Url: p.sheetS3Url,
            sheetStatus: p.sheetS3Url ? 'ready' : 'idle',
            colors: p.colors ?? [],
            custom: p.custom ?? false,
          }))
        );
      }
    } catch (err) {
      console.error('[useCharacterRoster] Failed to reload roster:', err);
    }
  }, [projectId]);

  const addCustomCharacter = useCallback(async (name: string, description?: string) => {
    if (!projectId) return;
    const trimmedName = name.trim();
    if (!trimmedName) return;
    const trimmedDesc = description?.trim();

    // Generated id namespaced so it never collides with a Gemini-assigned id.
    const id = `custom-${
      typeof crypto !== 'undefined' && crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36)
    }`;
    const newEntry: CharacterRosterEntry = {
      id,
      name: trimmedName,
      description: trimmedDesc || undefined,
      sheetStatus: 'idle',
      colors: [],
      custom: true,
    };

    // Compute from rosterRef (the committed roster), not the setRoster updater
    // side-effect — that is not guaranteed to have run by the time we persist, and
    // a stale empty value would wipe the whole roster in Firestore.
    const nextRoster = [...rosterRef.current, newEntry];
    setRoster(nextRoster);
    try {
      await saveCharacterRoster(projectId, nextRoster);
      toast({
        title: 'Character added',
        description: `"${trimmedName}" added. Use Re-pick to give it a reference image, then Generate Sheet.`,
      });
    } catch (err) {
      console.error('[useCharacterRoster] Failed to add custom character:', err);
      toast({ variant: 'destructive', title: 'Add failed', description: String(err) });
      await reloadRoster();
    }
  }, [projectId, reloadRoster, toast]);

  const renameCharacter = useCallback(async (id: string, newName: string) => {
    if (!projectId) return;
    // Optimistic update — compute from rosterRef (the committed roster). The
    // setRoster updater side-effect is not guaranteed to run before we persist, so
    // reading a captured value from it can be a stale [] and wipe the roster.
    const nextRoster = rosterRef.current.map((entry) => (entry.id === id ? { ...entry, name: newName } : entry));
    setRoster(nextRoster);
    try {
      await saveCharacterRoster(projectId, nextRoster);
    } catch (err) {
      console.error('[useCharacterRoster] Failed to rename character:', err);
      toast({ variant: 'destructive', title: 'Rename failed', description: String(err) });
      // Revert
      await reloadRoster();
    }
  }, [projectId, reloadRoster, toast]);

  const deleteCharacter = useCallback(async (id: string) => {
    if (!projectId) return;
    setIsMutating(true);
    // Compute from rosterRef (committed roster), not the setRoster updater
    // side-effect, which may not have run yet and would persist a stale [].
    const nextRoster = rosterRef.current.filter((entry) => entry.id !== id);
    setRoster(nextRoster);
    try {
      // Remove this character ID from all panels
      await updateCharacterIdsAcrossPanels(
        projectId,
        pages.map((p) => ({ pageIndex: p.pageIndex, panels: p.panels })),
        { [id]: null }
      );

      // Save updated roster
      await saveCharacterRoster(projectId, nextRoster);

      // Best-effort: remove the character's sheet image from S3 (fire-and-forget).
      void deleteI2VCharacterSheetImage(projectId, id).catch((e) =>
        console.warn('[useCharacterRoster] Failed to delete character sheet image:', e)
      );

      toast({ title: 'Character deleted', description: `Removed from roster and all panel assignments.` });
    } catch (err) {
      console.error('[useCharacterRoster] Failed to delete character:', err);
      toast({ variant: 'destructive', title: 'Delete failed', description: String(err) });
      await reloadRoster();
    } finally {
      setIsMutating(false);
    }
  }, [projectId, pages, reloadRoster, toast]);

  const mergeCharacters = useCallback(async (sourceId: string, targetId: string) => {
    if (!projectId) return;
    setIsMutating(true);
    // Compute from rosterRef (committed roster), not the setRoster updater
    // side-effect, which may not have run yet and would persist a stale [].
    const nextRoster = rosterRef.current.filter((entry) => entry.id !== sourceId);
    setRoster(nextRoster);
    try {
      // Remap source → target in all panels
      await updateCharacterIdsAcrossPanels(
        projectId,
        pages.map((p) => ({ pageIndex: p.pageIndex, panels: p.panels })),
        { [sourceId]: targetId }
      );

      // Save updated roster (source removed)
      await saveCharacterRoster(projectId, nextRoster);

      toast({ title: 'Characters merged', description: `All panels reassigned to target character.` });
    } catch (err) {
      console.error('[useCharacterRoster] Failed to merge characters:', err);
      toast({ variant: 'destructive', title: 'Merge failed', description: String(err) });
      await reloadRoster();
    } finally {
      setIsMutating(false);
    }
  }, [projectId, pages, reloadRoster, toast]);

  const rePickReference = useCallback(async (characterId: string, panelId: string, pageId: string) => {
    if (!projectId) return;
    setIsMutating(true);
    try {
      // Find the panel and its page. Match on BOTH pageId and panelId: panel ids
      // (`panel_0`, `panel_1`, …) are page-scoped, not globally unique, so matching
      // on panelId alone would resolve to the first page's like-numbered panel and
      // crop the wrong region.
      let foundPage: MangaPage | undefined;
      let foundPanelBox2d: number[] | undefined;

      outer:
      for (const page of pages) {
        if (page.id !== pageId) continue;
        for (const panel of page.panels) {
          if (panel.id === panelId) {
            foundPage = page;
            foundPanelBox2d = panel.box_2d;
            break outer;
          }
        }
      }

      if (!foundPage || !foundPanelBox2d) {
        throw new Error('Panel not found in pages');
      }

      if (!foundPage.previewUrl || !foundPage.width || !foundPage.height) {
        throw new Error('Page is missing preview URL or dimensions');
      }

      // 1. Crop the panel from the source page image
      const panelCropDataUri = await cropPanelFromSource(
        foundPage.previewUrl,
        foundPanelBox2d,
        foundPage.width,
        foundPage.height
      );

      // Extract raw base64 from data-URI
      const panelCropBase64 = panelCropDataUri.includes(',')
        ? panelCropDataUri.split(',')[1]
        : panelCropDataUri;

      // Use the selected panel crop directly as the reference. The panel is a
      // region the user deliberately picked, so it is already correctly bounded.
      // AI tight-cropping (detect-character-bbox) misfired — it returned wrong
      // boxes and produced thumbnails that didn't match the selected panel — and
      // buys little now that reference images are opt-in and the hex palette is
      // the primary color signal. Deterministic panel crop > unreliable detection.
      const finalBase64 = panelCropBase64;

      // Upload to S3
      const s3Url = await uploadI2VCharacterRefImage(projectId, characterId, finalBase64, 'image/jpeg');

      // The S3 key is deterministic (keyed by characterId), so re-picking overwrites
      // the same object and returns an identical URL. The proxy serves images with a
      // long-lived immutable Cache-Control, so an unchanged URL would keep showing the
      // old crop. Append a version param to force a fresh fetch. The proxy derives the
      // S3 key from the path and ignores the query, so the correct object is returned.
      const bustedUrl = `${s3Url}${s3Url.includes('?') ? '&' : '?'}v=${Date.now()}`;

      // 6. Update roster entry and persist. Compute from rosterRef (committed
      // roster), not the setRoster updater side-effect, which may not have run yet
      // and would persist a stale [] that wipes the roster.
      const prevEntry = rosterRef.current.find((e) => e.id === characterId);
      const hadSheet = !!prevEntry?.sheetS3Url;
      // A re-picked reference means the previously generated sheet no longer
      // represents this character. Invalidate it so downstream consumers (palette
      // Reroll samples `sheetS3Url ?? referenceS3Url`, colorization, etc.) fall
      // through to the new reference instead of the stale sheet.
      const nextRoster = rosterRef.current.map((entry) =>
        entry.id === characterId
          ? { ...entry, referenceS3Url: bustedUrl, sheetS3Url: undefined, sheetStatus: 'idle' as const }
          : entry
      );
      setRoster(nextRoster);
      await saveCharacterRoster(projectId, nextRoster);

      // Best-effort: remove the now-stale sheet image from S3 (fire-and-forget).
      if (hadSheet) {
        void deleteI2VCharacterSheetImage(projectId, characterId).catch((e) =>
          console.warn('[useCharacterRoster] Failed to delete stale sheet image:', e)
        );
      }

      toast({
        title: 'Reference updated',
        description: hadSheet
          ? 'New reference saved. Previous character sheet cleared — regenerate it to reflect the new pick.'
          : 'New reference image saved.',
      });
    } catch (err) {
      console.error('[useCharacterRoster] Failed to re-pick reference:', err);
      toast({ variant: 'destructive', title: 'Re-pick failed', description: String(err) });
    } finally {
      setIsMutating(false);
    }
  }, [projectId, pages, cropPanelFromSource, customApiKey, toast]);

  const generateSheet = useCallback(async (characterId: string) => {
    if (!projectId) return;

    // Read the target entry from the ref (name, description, reference, colors).
    const target = rosterRef.current.find((e) => e.id === characterId);

    if (!target) {
      toast({ variant: 'destructive', title: 'Character not found', description: 'Could not find this character in the roster. Try re-extracting.' });
      return;
    }

    if (!target.referenceS3Url) {
      toast({ variant: 'destructive', title: 'No reference image', description: 'This character needs a reference image before generating a sheet.' });
      return;
    }

    const { name, description, referenceS3Url, colors } = target;

    // Optimistic: mark generating.
    setRoster((prev) =>
      prev.map((entry) =>
        entry.id === characterId ? { ...entry, sheetStatus: 'generating' } : entry
      )
    );

    try {
      // 1. Proxy-fetch the reference image and convert to base64.
      const proxyRes = await fetch(`/api/mithril/s3/proxy?url=${encodeURIComponent(referenceS3Url)}`);
      if (!proxyRes.ok) throw new Error('Failed to fetch reference image');
      const blob = await proxyRes.blob();
      const referenceBase64 = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => {
          const result = reader.result as string;
          resolve(result.includes(',') ? result.split(',')[1] : result);
        };
        reader.onerror = reject;
        reader.readAsDataURL(blob);
      });

      // 2. Generate the character sheet.
      const res = await fetch('/api/manga/generate-character-sheet', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          referenceBase64,
          name,
          description: description ?? '',
          artDirection,
          colors: colors ?? [],
          apiKey: customApiKey,
        }),
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({})) as { error?: string };
        throw new Error(err.error || 'Character sheet generation failed');
      }

      const result = await res.json() as {
        imageBase64?: string;
        error?: string;
        promptProvenance?: PromptProvenance;
      };
      if (!result.imageBase64) throw new Error(result.error || 'Character sheet generation returned no image');

      // #712 — direct routes are the pipeline's only unversioned edge
      // (logAICall is a prod no-op). Best-effort inside the helper.
      if (projectId) {
        await recordPromptProvenance(projectId, result.promptProvenance);
      }

      trackImageGeneration();

      // 3. Upload the sheet to S3 and persist the URL. The sheet key is deterministic
      // (keyed by characterId), so regenerating overwrites the same object and returns
      // an identical URL — append a version param so the immutable-cached proxy image
      // is refreshed. The proxy ignores the query when deriving the S3 key.
      const uploadedUrl = await uploadI2VCharacterSheetImage(projectId, characterId, result.imageBase64, 'image/png');
      const s3Url = `${uploadedUrl}${uploadedUrl.includes('?') ? '&' : '?'}v=${Date.now()}`;
      await updateCharacterSheetUrl(projectId, characterId, s3Url);

      // 4. Optimistic: mark ready with the new sheet URL.
      setRoster((prev) =>
        prev.map((entry) =>
          entry.id === characterId ? { ...entry, sheetS3Url: s3Url, sheetStatus: 'ready' } : entry
        )
      );

      toast({ title: 'Character sheet generated', description: `Sheet saved for "${name}".` });
    } catch (err) {
      console.error('[useCharacterRoster] Failed to generate character sheet:', err);
      setRoster((prev) =>
        prev.map((entry) =>
          entry.id === characterId ? { ...entry, sheetStatus: 'error' } : entry
        )
      );
      toast({ variant: 'destructive', title: 'Character sheet failed', description: String(err) });
    }
  }, [projectId, artDirection, customApiKey, toast, trackImageGeneration]);

  const suggestPalette = useCallback(async (opts?: { characterId?: string }) => {
    if (!projectId) return;
    setIsSuggestingPalette(true);
    try {
      let targets: CharacterRosterEntry[];
      if (opts?.characterId) {
        targets = roster.filter((e) => e.id === opts.characterId);
      } else {
        targets = roster;
      }

      const characters: Array<{ id: string; name: string; description: string; reference_crop: string }> = [];

      for (const entry of targets) {
        // Prefer the clean generated sheet over the raw crop so the suggested hex
        // palette matches the reference image PanelColorizer actually sends.
        const paletteSourceUrl = entry.sheetS3Url ?? entry.referenceS3Url;
        if (!paletteSourceUrl) continue;
        try {
          const proxyRes = await fetch(`/api/mithril/s3/proxy?url=${encodeURIComponent(paletteSourceUrl)}`);
          const blob = await proxyRes.blob();
          const base64 = await new Promise<string>((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => {
              const result = reader.result as string;
              resolve(result.includes(',') ? result.split(',')[1] : result);
            };
            reader.onerror = reject;
            reader.readAsDataURL(blob);
          });
          characters.push({
            id: entry.id,
            name: entry.name,
            description: entry.description ?? '',
            reference_crop: base64,
          });
        } catch (fetchErr) {
          console.warn(`[useCharacterRoster] Failed to fetch reference for ${entry.id}:`, fetchErr);
        }
      }

      if (characters.length === 0) {
        toast({ variant: 'destructive', title: 'No reference images', description: 'Characters need reference images before suggesting a palette.' });
        return;
      }

      const res = await fetch('/api/manga/suggest-palette', {
        method: 'POST',
        headers: withAdultHeader({ 'Content-Type': 'application/json' }, isNsfw),
        body: JSON.stringify({ characters, artDirection, apiKey: customApiKey }),
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({})) as { error?: string };
        throw new Error(err.error || 'Palette suggestion failed');
      }

      const result = await res.json() as {
        success: boolean;
        palettes: Array<{ character_id: string; colors: { role: string; hex: string }[] }>;
        promptProvenance?: PromptProvenance;
      };
      if (!result.success) throw new Error('Palette suggestion failed');

      if (projectId) {
        await recordPromptProvenance(projectId, result.promptProvenance);
      }

      const patches = result.palettes.map((p) => ({ id: p.character_id, colors: p.colors }));

      await updateCharacterPaletteColors(projectId, patches);

      // Optimistically update local roster state
      setRoster((prev) =>
        prev.map((entry) => {
          const patch = patches.find((p) => p.id === entry.id);
          return patch ? { ...entry, colors: patch.colors } : entry;
        })
      );

      toast({ title: 'Palette suggested', description: `Colors assigned to ${patches.length} character${patches.length !== 1 ? 's' : ''}.` });
    } catch (err) {
      console.error('[useCharacterRoster] suggestPalette failed:', err);
      toast({ variant: 'destructive', title: 'Palette suggestion failed', description: String(err) });
    } finally {
      setIsSuggestingPalette(false);
    }
  }, [projectId, roster, artDirection, customApiKey, toast, isNsfw]);

  const updateColor = useCallback(async (characterId: string, role: string, hex: string) => {
    if (!projectId) return;
    setRoster((prev) =>
      prev.map((entry) =>
        entry.id === characterId
          ? {
              ...entry,
              colors: entry.colors
                ? entry.colors.map((c) => (c.role === role ? { ...c, hex } : c))
                : [{ role, hex }],
            }
          : entry
      )
    );
    // Persist after local update
    const updatedEntry = roster.find((e) => e.id === characterId);
    if (updatedEntry) {
      const newColors = updatedEntry.colors
        ? updatedEntry.colors.map((c) => (c.role === role ? { ...c, hex } : c))
        : [{ role, hex }];
      await updateCharacterPaletteColors(projectId, [{ id: characterId, colors: newColors }]);
    }
  }, [projectId, roster]);

  return {
    roster,
    isMutating,
    isSuggestingPalette,
    artDirection,
    setArtDirection,
    reloadRoster,
    addCustomCharacter,
    renameCharacter,
    deleteCharacter,
    mergeCharacters,
    rePickReference,
    generateSheet,
    suggestPalette,
    updateColor,
  };
}
