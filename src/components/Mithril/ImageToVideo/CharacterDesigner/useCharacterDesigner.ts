"use client";

import { useState, useCallback, useEffect, useMemo } from 'react';
import { withAdultHeader } from '@/lib/ai/adultRequest';
import type { MangaPage, MangaPanel, ReadingDirection } from '../ImageSplitter/types';
import { getMangaPages, getMangaPanels, saveMangaPanel, recordPromptProvenance } from '../../services/firestore';
import type { PromptProvenance } from '@/lib/ai/prompts/provenance';
import {
  CharacterRosterEntry,
  saveCharacterRoster,
  updateCharacterPaletteColors,
} from '../../services/firestore/panelColorizer';
import { uploadI2VCharacterRefImage } from '../../services/s3/images';
import { useCharacterRoster, cropBase64ByBox2d, cropPanelFromSource } from './useCharacterRoster';

interface UseCharacterDesignerParams {
  projectId: string | null;
  customApiKey?: string;
  toast: (opts: { title: string; description?: string; variant?: 'default' | 'destructive' }) => void;
  /** 12-17: the project is adult (NSFW); its page reads stay on Gemini (X-Mithril-Adult header). */
  isNsfw?: boolean;
}

export function useCharacterDesigner({ projectId, customApiKey, toast, isNsfw = false }: UseCharacterDesignerParams) {
  const [pages, setPages] = useState<MangaPage[]>([]);
  const [isLoadingPages, setIsLoadingPages] = useState(false);
  const [isExtractingCharacters, setIsExtractingCharacters] = useState(false);
  const [extractProgress, setExtractProgress] = useState('');

  // Load PERSISTED panels from Firestore (not ImageSplitter's live reducer state).
  const loadPages = useCallback(async () => {
    if (!projectId) {
      setPages([]);
      return;
    }
    setIsLoadingPages(true);
    try {
      const firestorePages = await getMangaPages(projectId);
      const loadedPages: MangaPage[] = [];

      for (const page of firestorePages) {
        const firestorePanels = await getMangaPanels(projectId, page.pageIndex);
        const panels: MangaPanel[] = firestorePanels.map((p) => ({
          id: p.id,
          box_2d: p.box_2d,
          label: p.label,
          imageUrl: p.imageRef,
          storyboard: p.storyboard,
          characterIds: p.characterIds,
        }));

        loadedPages.push({
          id: page.originalPageId || page.id,
          pageIndex: page.pageIndex,
          previewUrl: page.imageRef ? `${page.imageRef}?t=${Date.now()}` : page.imageRef,
          fileName: page.fileName,
          panels,
          status: page.status as 'pending' | 'processing' | 'completed' | 'error',
          readingDirection: page.readingDirection as ReadingDirection,
          width: page.width,
          height: page.height,
        });
      }

      setPages(loadedPages);
    } catch (err) {
      console.error('[useCharacterDesigner] Failed to load pages:', err);
    } finally {
      setIsLoadingPages(false);
    }
  }, [projectId]);

  useEffect(() => {
    void loadPages();
  }, [loadPages]);

  // Transcription gate signals.
  const completedPagesWithPanels = useMemo(
    () => pages.filter((p) => p.status === 'completed' && p.panels.length > 0),
    [pages]
  );
  const hasCompletedPanels = completedPagesWithPanels.length > 0;
  const needsTranscription = useMemo(
    () =>
      completedPagesWithPanels.some((p) =>
        p.panels.some((panel) => !panel.storyboard?.text)
      ),
    [completedPagesWithPanels]
  );

  const roster = useCharacterRoster({
    projectId,
    pages,
    cropPanelFromSource,
    customApiKey,
    toast,
    isNsfw,
  });
  const { reloadRoster } = roster;

  useEffect(() => {
    void reloadRoster();
  }, [reloadRoster]);

  // Orphan detection keyed off panel.characterIds (reference_panel_id is not persisted).
  const referencedIds = useMemo(() => {
    const ids = new Set<string>();
    for (const page of pages) {
      for (const panel of page.panels) {
        for (const id of panel.characterIds ?? []) ids.add(id);
      }
    }
    return ids;
  }, [pages]);

  const orphanedRoster = useMemo(
    () => roster.roster.filter((entry) => !entry.custom && !referencedIds.has(entry.id)),
    [roster.roster, referencedIds]
  );
  // Ids of characters that carry a palette but are not tagged on any panel. These
  // are surfaced in the roster with a badge rather than hidden — silently pruning
  // them made palettes "disappear" (roster showed fewer characters than exist).
  const orphanedIds = useMemo(
    () => new Set(orphanedRoster.map((entry) => entry.id)),
    [orphanedRoster]
  );
  // Show the FULL persisted roster; orphans are marked (see orphanedIds) instead
  // of removed. Manually added (custom) characters have no panel assignment by
  // construction, so pruning would have hidden them too.
  const displayRoster = roster.roster;
  // Only flag orphans once at least one panel carries an assignment — otherwise a
  // freshly loaded (not-yet-extracted) project would falsely flag every entry.
  const hasOrphans = referencedIds.size > 0 && orphanedRoster.length > 0;

  // Extract stable character roster from transcribed panels and persist characterIds +
  // project-level roster to Firestore.
  const extractCharactersAll = useCallback(async (opts?: { skipExtracted?: boolean; artDirection?: string }) => {
    if (isExtractingCharacters) return;

    const pagesWithPanels = pages.filter(
      (p) => p.status === 'completed' && p.panels.length > 0
    );
    if (pagesWithPanels.length === 0) return;

    if (opts?.skipExtracted) {
      const allHaveIds = pagesWithPanels.every((p) =>
        p.panels.every((panel) => panel.storyboard?.text && panel.characterIds && panel.characterIds.length >= 0)
      );
      if (allHaveIds) return;
    }

    setIsExtractingCharacters(true);
    setExtractProgress('0');

    try {
      // Build flat InputPanel list from all pages. Prefer the panel's existing S3
      // crop URL (panel.imageUrl) so the request body stays small — sending every
      // panel's base64 inline overflows Vercel's 4.5 MB request limit (HTTP 413).
      // Only crop client-side as a fallback for panels without an S3 crop.
      type InputPanel = { panel_id: string; crop_url?: string; crop_image?: string; script_text: string };
      const inputPanels: InputPanel[] = [];

      for (const page of pagesWithPanels) {
        for (let i = 0; i < page.panels.length; i++) {
          const panel = page.panels[i];
          if (!panel.storyboard?.text) continue;

          if (panel.imageUrl) {
            inputPanels.push({
              panel_id: panel.id,
              crop_url: panel.imageUrl,
              script_text: panel.storyboard.text,
            });
            continue;
          }

          // Fallback: no S3 crop — crop from the page preview and send base64.
          if (!page.width || !page.height || !page.previewUrl) continue;
          try {
            const croppedBase64 = await cropPanelFromSource(
              page.previewUrl,
              panel.box_2d,
              page.width,
              page.height
            );
            inputPanels.push({
              panel_id: panel.id,
              crop_image: croppedBase64.includes(',') ? croppedBase64.split(',')[1] : croppedBase64,
              script_text: panel.storyboard.text,
            });
          } catch (e) {
            console.error(`Failed to crop panel ${panel.id} for extraction:`, e);
          }
        }
      }

      if (inputPanels.length === 0) return;

      setExtractProgress(`0/${inputPanels.length}`);

      // Window the panels on the CLIENT, one Gemini call per request, carrying the
      // accumulating roster forward. Processing the whole chapter in a single
      // request runs many sequential Gemini calls server-side and overruns the
      // function timeout (HTTP 504). One window per request keeps each call short
      // and lets us show real progress.
      const EXTRACT_WINDOW_SIZE = 12;
      type RosterMember = { id: string; name: string; description: string; reference_panel_id: string };
      let extractedRoster: RosterMember[] = [];
      const assignMap = new Map<string, string[]>();

      for (let start = 0; start < inputPanels.length; start += EXTRACT_WINDOW_SIZE) {
        const window = inputPanels.slice(start, start + EXTRACT_WINDOW_SIZE);

        const response = await fetch('/api/manga/extract-characters', {
          method: 'POST',
          headers: withAdultHeader({ 'Content-Type': 'application/json' }, isNsfw),
          body: JSON.stringify({
            roster_so_far: extractedRoster,
            panels: window,
            apiKey: customApiKey,
          }),
        });

        if (!response.ok) {
          const err = await response.json().catch(() => ({}));
          throw new Error(err.error || 'Character extraction failed');
        }

        const result = await response.json();
        if (!result.success) throw new Error(result.error || 'Extraction failed');

        // #712 — direct routes are the pipeline's only unversioned edge
        // (logAICall is a prod no-op). Best-effort inside the helper; the
        // ledger is keyed on the prompt stamp, so the per-window loop here
        // upserts one document rather than one per window.
        if (projectId) {
          await recordPromptProvenance(projectId, result.promptProvenance);
        }

        const windowResult = result as {
          roster: RosterMember[];
          panel_assignments: { panel_id: string; character_ids: string[] }[];
        };

        extractedRoster = windowResult.roster;
        for (const a of windowResult.panel_assignments) {
          assignMap.set(a.panel_id, a.character_ids);
        }

        setExtractProgress(`${Math.min(start + window.length, inputPanels.length)}/${inputPanels.length}`);
      }

      if (projectId) {
        // Persist characterIds to each panel in Firestore
        for (const page of pagesWithPanels) {
          if (page.pageIndex === undefined) continue;
          for (let i = 0; i < page.panels.length; i++) {
            const panel = page.panels[i];
            const ids = assignMap.get(panel.id);
            if (ids !== undefined) {
              await saveMangaPanel(projectId, page.pageIndex, i, {
                box_2d: panel.box_2d,
                label: panel.label || '',
                imageRef: panel.imageUrl || '',
                storyboard: panel.storyboard,
                characterIds: ids,
              });
            }
          }
        }

        // Tight-crop pass: for each roster member, detect a tight character bbox
        // within their reference panel crop and upload the result to S3.
        const cropBase64Map = new Map<string, string>();
        const rosterEntries = await Promise.all(
          extractedRoster.map(async (member) => {
            let referenceS3Url: string | undefined;
            let refPage: typeof pagesWithPanels[number] | undefined;
            let refPanel: (typeof pagesWithPanels[number]['panels'])[number] | undefined;

            for (const page of pagesWithPanels) {
              const match = page.panels.find((p) => p.id === member.reference_panel_id);
              if (match) {
                refPage = page;
                refPanel = match;
                break;
              }
            }

            if (refPage?.previewUrl && refPage.width && refPage.height && refPanel) {
              try {
                const panelCropDataUri = await cropPanelFromSource(
                  refPage.previewUrl,
                  refPanel.box_2d,
                  refPage.width,
                  refPage.height
                );
                const panelCropBase64 = panelCropDataUri.includes(',')
                  ? panelCropDataUri.split(',')[1]
                  : panelCropDataUri;

                const detectRes = await fetch('/api/manga/detect-character-bbox', {
                  method: 'POST',
                  headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify({
                    image: panelCropBase64,
                    character_name: member.name,
                    character_description: member.description,
                    apiKey: customApiKey,
                  }),
                });
                const detectData = await detectRes.json() as {
                  success: boolean;
                  box_2d: number[] | null;
                  promptProvenance?: PromptProvenance;
                };
                if (projectId) {
                  await recordPromptProvenance(projectId, detectData.promptProvenance);
                }

                // Only keep a reference when detection returns a tight single-character
                // box. A failed detection would otherwise leave the whole panel crop
                // (multiple characters), which is useless as a thumbnail and pollutes
                // palette inference — so we leave the character with no reference image
                // and let the user re-pick one manually.
                if (detectData.success && detectData.box_2d) {
                  const finalBase64 = await cropBase64ByBox2d(panelCropBase64, detectData.box_2d);
                  if (finalBase64) {
                    cropBase64Map.set(member.id, finalBase64);
                    referenceS3Url = await uploadI2VCharacterRefImage(
                      projectId,
                      member.id,
                      finalBase64,
                      'image/jpeg'
                    );
                  }
                }
              } catch (cropErr) {
                console.warn(`[useCharacterDesigner] Tight-crop failed for ${member.id}, leaving no reference:`, cropErr);
              }
            }

            return { id: member.id, name: member.name, description: member.description, referenceS3Url };
          })
        );

        // Preserve any manually added (custom) characters — extraction rebuilds
        // the roster from the AI pass only, which would otherwise drop them.
        const customEntries = roster.roster.filter((e) => e.custom);
        await saveCharacterRoster(projectId, [...rosterEntries, ...customEntries]);

        // Auto-suggest palette for the newly extracted roster (non-fatal)
        try {
          const missingCrops = rosterEntries.filter(
            (e) => !cropBase64Map.has(e.id) && e.referenceS3Url
          );
          if (missingCrops.length > 0) {
            await Promise.all(
              missingCrops.map(async (entry) => {
                try {
                  const proxyUrl = `/api/mithril/s3/proxy?url=${encodeURIComponent(entry.referenceS3Url!)}`;
                  const res = await fetch(proxyUrl);
                  if (res.ok) {
                    const blob = await res.blob();
                    const base64 = await new Promise<string>((resolve) => {
                      const reader = new FileReader();
                      reader.onload = () => {
                        const dataUrl = reader.result as string;
                        resolve(dataUrl.includes(',') ? dataUrl.split(',')[1] : dataUrl);
                      };
                      reader.readAsDataURL(blob);
                    });
                    if (base64) cropBase64Map.set(entry.id, base64);
                  }
                } catch {
                  // skip on individual failure
                }
              })
            );
          }

          const paletteCharacters = rosterEntries
            .map((entry) => ({
              id: entry.id,
              name: entry.name,
              description: entry.description ?? '',
              reference_crop: cropBase64Map.get(entry.id) ?? '',
            }))
            .filter((c) => c.reference_crop !== '');

          if (paletteCharacters.length > 0) {
            const paletteRes = await fetch('/api/manga/suggest-palette', {
              method: 'POST',
              headers: withAdultHeader({ 'Content-Type': 'application/json' }, isNsfw),
              body: JSON.stringify({ characters: paletteCharacters, apiKey: customApiKey, artDirection: opts?.artDirection }),
            });
            if (paletteRes.ok) {
              const paletteResult = await paletteRes.json();
              if (projectId) {
                await recordPromptProvenance(projectId, paletteResult.promptProvenance);
              }
              if (paletteResult.success && Array.isArray(paletteResult.palettes)) {
                await updateCharacterPaletteColors(
                  projectId,
                  paletteResult.palettes.map(
                    (p: { character_id: string; colors: { role: string; hex: string }[] }) => ({
                      id: p.character_id,
                      colors: p.colors,
                    })
                  )
                );
              }
            }
          }
        } catch (paletteErr) {
          console.warn('[useCharacterDesigner] Auto-suggest palette failed (non-fatal):', paletteErr);
        }
      }

      toast({
        title: 'Characters extracted',
        description: `Roster: ${extractedRoster.length} character${extractedRoster.length !== 1 ? 's' : ''} across ${inputPanels.length} panels.`,
      });

      // Refresh persisted panels (characterIds) + roster so the UI + orphan
      // detection reflect the new assignments.
      await loadPages();
      await reloadRoster();
    } catch (error) {
      console.error('Character extraction failed:', error);
      toast({
        variant: 'destructive',
        title: 'Character extraction failed',
        description: String(error),
      });
    } finally {
      setIsExtractingCharacters(false);
      setExtractProgress('');
    }
  }, [isExtractingCharacters, pages, customApiKey, projectId, toast, loadPages, reloadRoster, roster.roster, isNsfw]);

  return {
    // Persisted pages
    pages,
    isLoadingPages,
    reloadPages: loadPages,

    // Gate signals
    hasCompletedPanels,
    needsTranscription,

    // Extraction
    isExtractingCharacters,
    extractProgress,
    extractCharactersAll,

    // Orphans
    orphanedRoster,
    orphanedIds,
    hasOrphans,

    // Roster ops (displayRoster is the full roster; orphans marked via orphanedIds)
    ...roster,
    displayRoster,
  };
}
