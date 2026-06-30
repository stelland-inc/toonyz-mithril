"use client";

import { useState, useCallback } from 'react';
import type { MangaPage } from './types';
import { CharacterRosterEntry, getPanelColorizerMeta, saveCharacterRoster, updateCharacterPaletteColors } from '../../services/firestore/panelColorizer';
import { updateCharacterIdsAcrossPanels } from '../../services/firestore/imageSplitter';
import { uploadI2VCharacterRefImage } from '../../services/s3/images';

interface UseCharacterRosterParams {
  projectId: string | null;
  pages: MangaPage[];
  cropPanelFromSource: (url: string, box2d: number[], w: number, h: number) => Promise<string>;
  customApiKey?: string;
  toast: (opts: { title: string; description?: string; variant?: 'default' | 'destructive' }) => void;
}

interface UseCharacterRosterReturn {
  roster: CharacterRosterEntry[];
  isMutating: boolean;
  isSuggestingPalette: boolean;
  artDirection: string;
  setArtDirection: (v: string) => void;
  reloadRoster: () => Promise<void>;
  renameCharacter: (id: string, newName: string) => Promise<void>;
  deleteCharacter: (id: string) => Promise<void>;
  mergeCharacters: (sourceId: string, targetId: string) => Promise<void>;
  rePickReference: (characterId: string, panelId: string) => Promise<void>;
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

export function useCharacterRoster({
  projectId,
  pages,
  cropPanelFromSource,
  customApiKey,
  toast,
}: UseCharacterRosterParams): UseCharacterRosterReturn {
  const [roster, setRoster] = useState<CharacterRosterEntry[]>([]);
  const [isMutating, setIsMutating] = useState(false);
  const [isSuggestingPalette, setIsSuggestingPalette] = useState(false);
  const [artDirection, setArtDirection] = useState('');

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
            colors: p.colors ?? [],
          }))
        );
      }
    } catch (err) {
      console.error('[useCharacterRoster] Failed to reload roster:', err);
    }
  }, [projectId]);

  const renameCharacter = useCallback(async (id: string, newName: string) => {
    if (!projectId) return;
    // Optimistic update — capture next roster synchronously from functional updater
    let nextRoster: CharacterRosterEntry[] = [];
    setRoster((prev) => {
      nextRoster = prev.map((entry) => (entry.id === id ? { ...entry, name: newName } : entry));
      return nextRoster;
    });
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
    let nextRoster: CharacterRosterEntry[] = [];
    setRoster((prev) => {
      nextRoster = prev.filter((entry) => entry.id !== id);
      return nextRoster;
    });
    try {
      // Remove this character ID from all panels
      await updateCharacterIdsAcrossPanels(
        projectId,
        pages.map((p) => ({ pageIndex: p.pageIndex, panels: p.panels })),
        { [id]: null }
      );

      // Save updated roster
      await saveCharacterRoster(projectId, nextRoster);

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
    let nextRoster: CharacterRosterEntry[] = [];
    setRoster((prev) => {
      nextRoster = prev.filter((entry) => entry.id !== sourceId);
      return nextRoster;
    });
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

  const rePickReference = useCallback(async (characterId: string, panelId: string) => {
    if (!projectId) return;
    setIsMutating(true);
    try {
      // Find the panel and its page
      let foundPage: MangaPage | undefined;
      let foundPanelBox2d: number[] | undefined;

      outer:
      for (const page of pages) {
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

      // 2. Find the character entry to get name and description (read from state)
      let characterName = characterId;
      let characterDescription = '';
      setRoster((prev) => {
        const entry = prev.find((e) => e.id === characterId);
        if (entry) {
          characterName = entry.name;
          characterDescription = entry.description ?? '';
        }
        return prev; // No state change — just reading
      });

      // 3. Call detect-character-bbox to get a tight bounding box
      const detectResponse = await fetch('/api/manga/detect-character-bbox', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          image: panelCropBase64,
          character_name: characterName,
          character_description: characterDescription,
          apiKey: customApiKey,
        }),
      });

      const detectResult = await detectResponse.json() as { success: boolean; box_2d: number[] | null; error?: string };

      let finalBase64: string;

      if (detectResult.success && detectResult.box_2d) {
        // 4. Crop tight within the panel crop
        finalBase64 = await cropBase64ByBox2d(panelCropBase64, detectResult.box_2d);
      } else {
        // Fall back to the full panel crop
        finalBase64 = panelCropBase64;
      }

      // 5. Upload to S3
      const s3Url = await uploadI2VCharacterRefImage(projectId, characterId, finalBase64, 'image/jpeg');

      // 6. Update roster entry and persist
      let nextRoster: CharacterRosterEntry[] = [];
      setRoster((prev) => {
        nextRoster = prev.map((entry) =>
          entry.id === characterId ? { ...entry, referenceS3Url: s3Url } : entry
        );
        return nextRoster;
      });
      await saveCharacterRoster(projectId, nextRoster);

      toast({ title: 'Reference updated', description: 'New reference image saved.' });
    } catch (err) {
      console.error('[useCharacterRoster] Failed to re-pick reference:', err);
      toast({ variant: 'destructive', title: 'Re-pick failed', description: String(err) });
    } finally {
      setIsMutating(false);
    }
  }, [projectId, pages, cropPanelFromSource, customApiKey, toast]);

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
        if (!entry.referenceS3Url) continue;
        try {
          const proxyRes = await fetch(`/api/mithril/s3/proxy?url=${encodeURIComponent(entry.referenceS3Url)}`);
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
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ characters, artDirection, apiKey: customApiKey }),
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({})) as { error?: string };
        throw new Error(err.error || 'Palette suggestion failed');
      }

      const result = await res.json() as { success: boolean; palettes: Array<{ character_id: string; colors: { role: string; hex: string }[] }> };
      if (!result.success) throw new Error('Palette suggestion failed');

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
  }, [projectId, roster, artDirection, customApiKey, toast]);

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
    renameCharacter,
    deleteCharacter,
    mergeCharacters,
    rePickReference,
    suggestPalette,
    updateColor,
  };
}
