'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { ImageIcon, Loader2, Users, Volume2 } from 'lucide-react';
import { Button as UiButton, ConfirmDialog, ProgressBar, cn } from '@/ui';
import { Disclosure, FollowColumn, SegmentTabs, StatusDot, StatusPill, WorkspaceTitle, WorkspaceToolbar, type StatusTone } from '@/features/studio/Workspace';
import { variantWord } from '../components/variantWord';
import { step3CardNames, step3IdNames, step3SpelledName, step3VersionWord } from '../utils/step3Names';

import { Button } from '@/features/studio/StudioButton';
import { useLanguage } from '@/contexts/LanguageContext';
import { jobFailureText } from '@/lib/credits/refusal';
import { subscribeToRc3Clips, subscribeToRc3VideoPlans } from '../../services/firestore/rc3Runs';
import type { Rc3Clip, Rc3VideoPlan } from '../../services/firestore/types';
import { formatRc3RunTag } from '../utils/runLabel';
import { interpolate, translate } from '@/lib/i18n';
import { useRc3ProjectConfig } from '@/lib/rc3/useRc3Config';
import { useDrawAll } from '../hooks/useDrawAll';
import { isOutsideScript } from '../utils/drawAll';
import { useRc3Identity } from '../hooks/useRc3Identity';
import { IdentityPanel, type SameEntityHint } from '../components/IdentityPanel';
import { LookSuggestion } from '../components/LookSuggestion';
import { isFaceHidden } from '@/lib/rc3/rc3Identity';
import { lookOf } from '@/lib/rc3/sheetLook';
import { libraryEntries, sameEntityFor, sameEntitySuggestions } from '../utils/sameEntity';
import { GlossaryFactMarks, GlossaryKeywords } from '../components/GlossaryFacts';
import { SeriesJoinLine, SeriesSheetOffer } from '../components/SeriesSheetOffer';
import { useRc3SeriesAssets } from '../hooks/useRc3SeriesAssets';
import { offerRowKind } from '@/lib/rc3/rc3SeriesAssets';
import { PlaceSetPanel } from '../components/PlaceSetPanel';
import { RoomReviewPanel } from '../components/RoomReviewPanel';
import { RoomRecordPage } from '../components/roomRecords/RoomRecordPage';
import { rc3GlossaryGenders, rc3ResolveVoice } from '@/lib/rc3/voices';
import { useRc3Glossary } from '../hooks/useRc3Glossary';
import { rowKey, useRc3Sheets } from '../hooks/useRc3Sheets';
import { onFixReveal, requestFix } from '@/lib/nav/fixTarget';
import { useRc3StyleProfile } from '../hooks/useRc3StyleProfile';
import { useRc3Voices } from '../hooks/useRc3Voices';
import { useRc3Upstream } from '../hooks/useRc3Upstream';
import { placeNextDrawing, placePanelPicks, useComicPanels } from '../hooks/useComicPanels';
import { useComicStyle } from '../hooks/useComicStyle';
import { useRc3Step3Records } from '../hooks/useRc3Step3Records';
import { useCharacterFlow } from '../hooks/useCharacterFlow';
import { CharacterCard, type HiddenFace } from '../components/CharacterCard';
import { CharacterCardsBar } from '../components/CharacterCardsBar';
import { Step3CharacterRecords } from '../components/Step3CharacterRecords';
import { usePicturePins } from '../hooks/usePicturePins';
import { useStep3Impact } from '../hooks/useStep3Impact';
import { newerApprovedVersion, sheetOfOtherVersion } from '../utils/step3Downstream';
import { step3EffectsOf, type Step3DirectionState } from '@/lib/rc4/step3Impact';
import { castRefreshKey, useRc3Step3Cast } from '../hooks/useRc3Step3Cast';
import { alikeNotes } from '../utils/step3AlikeNotes';
import { openFields } from '../utils/step3Cards';
import { hiddenFaces } from '../utils/hiddenFace';
import { useExpertMode } from '@/features/app/hooks';
import { placeNames, sceneSlug, scenesOf } from '../utils/screenplay';
import StyleProfilePanel from '../../PropDesigner/StyleProfilePanel';
import { ConnectedPlaces } from '../components/ConnectedPlaces';
import { PlacePlanCard, plannedPlace } from '../components/PlacePlanCard';
import { useRc3PlacePlan } from '../hooks/useRc3PlacePlan';
import { personName, personViews, textIn } from '../utils/step3Records';
import { DrawnWith } from '../components/DrawnWith';
import ArtStyleField from '../components/ArtStyleField';
import ImageModelField, { SwitchToNanoBanana } from '../components/ImageModelField';
import { Rc3VoicePicker } from '../components/Rc3VoicePicker';
import { SheetEditArea } from '../components/SheetEditArea';
import { ComicPanels } from '../components/ComicPanels';
import { BackgroundViewsPanel } from '../components/BackgroundViewsPanel';
import { VoiceSettings } from '../components/VoiceSettings';
import { CharacterVoice } from '../components/CharacterVoice';
import { useRc3VoiceProfiles } from '../hooks/useRc3VoiceProfiles';
import { isRc3VoiceBibleEnabled } from '@/lib/rc3/rc3VoiceBible';
import { profileForRow, sharedWith } from '@/lib/rc3/voiceStages';
import { drawnFromOlderText, drawnFromRecordVersion, SheetHistory } from '../components/SheetHistory';
import { rc3RedrawImpact } from '../utils/redrawImpact';
import { rc3VoiceImpact } from '../utils/voiceImpact';
import { connectedPlacesOf, drawActionKey, glossaryFactsOf, keywordsToShow, type Rc3GlossaryFacts, type Rc3SheetRow } from '../utils/sheets';
import { Rc3UpstreamPicker } from './Rc3UpstreamPicker';
import { useRc3Step } from './useRc3Step';

const GROUPS: Array<{ kind: Rc3SheetRow['kind']; titleKey: 'rc3_sheets_characters' | 'rc3_sheets_backgrounds' | 'rc3_sheets_items' }> = [
  { kind: 'character', titleKey: 'rc3_sheets_characters' },
  { kind: 'background', titleKey: 'rc3_sheets_backgrounds' },
  { kind: 'item', titleKey: 'rc3_sheets_items' },
];

/** The step's pages. The art style has its own only in expert mode (owner, 2026-12-19); voices are on the characters' cards. */
type SheetsTab = Rc3SheetRow['kind'] | 'style';

/** RC3 stepper step: character and background sheets for one approved script (#991 D7). */
export default function Rc3SheetsStep() {
  const { t, language } = useLanguage();
  const step = useRc3Step();
  // #1027 S16: depth 3 so the frames a redraw would touch are known; plans and clips follow.
  const up = useRc3Upstream(step.projectId, step.enabled, 3, step.rc3Selection, step.sourceState);
  const comicPanels = useComicPanels(step.enabled ? step.projectId : null, up.run, step.projectType);
  const sheets = useRc3Sheets(step.enabled ? step.projectId : null, up.run, comicPanels);
  const scenes = useMemo(() => scenesOf(up.run?.script), [up.run?.script]);
  const style = useRc3StyleProfile(step.enabled ? step.projectId : null);
  const hasStyleImages = (style.profile?.anchors?.length ?? 0) > 0;
  const brief = up.run?.brief?.style;
  const comicStyle = useComicStyle({
    projectId: step.enabled ? step.projectId : null,
    comic: comicPanels,
    settingsLoaded: Boolean(step.artStyleLoaded),
    chosen: step.artStyle?.trim() || step.packStyle || '',
    brief: typeof brief === 'string' ? brief.trim() : '',
    saveArtStyle: step.saveArtStyle,
    onSaved: style.reload,
  });
  // The open tab (characters, places, props) and the entry open in each; the first until the PD picks.
  const [tab, setTab] = useState<SheetsTab>('character');
  const { expert } = useExpertMode();
  const [moreVoices, setMoreVoices] = useState(false);
  const [selectedByKind, setSelectedByKind] = useState<Partial<Record<Rc3SheetRow['kind'], string>>>({});
  const config = useRc3ProjectConfig(step.projectId);
  const identityOn = Boolean(config?.identityAssets);
  // Step 3 M0 (S3-001): the foundation switch (the "No look stated" mark, the versions-of-one-person block). Off, neither
  // shows. Not everything M0 changed waits for it: the variant hint under the identity panel (rc3_identity_variant_hint)
  // was reworded and shows with identity assets on, whatever this switch says.
  const step3On = Boolean(config?.step3Foundation);
  // Stream G wave 1 (S3-201, M1-9): the character page on the Step 3 records, one card per person. The server sends the
  // page switch ANDed with the foundation switch (`step3Records`). Off, nothing is read and the page is as before.
  const recordsOn = Boolean(config?.step3Records);
  // CD-103: the run shown here, so the people its script adds to the glossary are asked about too.
  const step3Records = useRc3Step3Records(step.enabled ? step.projectId : null, recordsOn, up.run?.id ?? null);
  // CC-1: the owner's picture pins for approved looks, only with the picture pins switch (the server ANDs the records).
  const picturePinsOn = recordsOn && Boolean(config?.picturePins);
  // CC-5 (D-CC-1): outfits for an age, and approval only once a version holds what a drawing needs.
  const outfitStatesOn = recordsOn && config?.outfitStates === true;
  // CC-2: the crops of pinned pictures, only with the approved crops switch (the server ANDs the pins and identity crops).
  const picturePins = usePicturePins(step.enabled ? step.projectId : null, picturePinsOn, Boolean(config?.approvedCrops));
  // CC-14: what an approval here changes later, only for the character-identity switches the server says run; with
  // CC-3's switch on, its verdict on the direction later steps use, read again after each approval or answer.
  const step3Effects = useMemo(() => step3EffectsOf(config), [config]);
  // CC-14 review M-1: "no direction yet" only once the directions are read, and an approved direction the later
  // steps leave out (the script or a design sheet changed after it) is said as such.
  const step3Direction: Step3DirectionState =
    up.direction !== null
      ? 'inUse'
      : up.directionsLoaded === false
        ? 'reading'
        : (up.unavailableDirections ?? []).length > 0
          ? 'dropped'
          : 'none';
  const step3Impact = useStep3Impact(
    step.enabled ? step.projectId : null,
    up.run?.id ?? null,
    up.direction?.id ?? null,
    // `step3EffectsOf` answers no effect while the records page is off, so this is off with it.
    step3Effects.staleness,
    step3Records.decided
  );
  const characters = sheets.rows.filter((row) => row.kind === 'character');
  // Audit P1.3: crops and identity records, re-read when a character sheet changes.
  const identity = useRc3Identity(
    step.enabled ? step.projectId : null,
    identityOn,
    characters.map((row) => row.imageRef ?? '').join('|'),
    // CC-12: with the age switch, each variant's sheet is anchored on its record's base, read for the page's run
    config?.ageVariants === true ? (up.run?.id ?? null) : null
  );
  // Audit P2.5: sheets other episodes of the series drew, re-read when this project's sheets change.
  const series = useRc3SeriesAssets(
    step.enabled ? step.projectId : null,
    Boolean(config?.seriesAssets),
    sheets.rows.map((row) => `${row.id}:${row.imageRef ?? ''}`).join('|')
  );
  // #1158: after `useRc3Identity`, whose re-read for a new picture a linked character's draw waits for.
  const drawAll = useDrawAll({
    projectId: step.enabled ? step.projectId : null,
    runId: up.run?.id ?? null,
    sheets,
    identity: identityOn
      ? { list: identity.listProject === step.projectId ? identity.list : null, forDraw: identity.forDraw }
      : null,
    series: {
      // Canon offers count as references here, not reuse (spec D4): the master sheet's age is not known.
      kindOf: (row) => {
        const offer = series.reuseFor(row.id);
        if (offer && offerRowKind(offer) === row.kind) return 'reuse';
        return row.kind === 'character' && series.referenceFor(row.id) ? 'reference' : null;
      },
      offerFor: (row) => series.reuseFor(row.id),
      referenceFor: (row) => series.referenceFor(row.id),
      apply: series.apply,
    },
  });
  /** What the batch pays for: the draws, with or without a face reference. */
  const paid = drawAll.asking ? [...drawAll.asking.reference, ...drawAll.asking.draw] : [];
  /** Reused sheets another episode has not approved yet, by that episode (spec D6). */
  const unapprovedReuseByEpisode = (reuse: readonly Rc3SheetRow[]): Map<string, Rc3SheetRow[]> => {
    const byEpisode = new Map<string, Rc3SheetRow[]>();
    for (const row of reuse) {
      const offer = series.reuseFor(row.id);
      if (!offer || offer.approved) continue;
      const episode = String(offer.fromEpisode ?? '?');
      byEpisode.set(episode, [...(byEpisode.get(episode) ?? []), row]);
    }
    return byEpisode;
  };
  /** The groups a batch leaves out, each with its sentence (spec D13). */
  const leftOutOf = (plan: typeof drawAll.plan): Array<[Parameters<typeof t>[0], Rc3SheetRow[]]> =>
    ([
      ['rc3_sheets_draw_all_outside', plan.outside],
      ['rc3_sheets_draw_all_unapproved', plan.unapproved],
      ['rc3_sheets_draw_all_skipped', plan.blocked],
    ] as Array<[Parameters<typeof t>[0], Rc3SheetRow[]]>).filter(([, rows]) => rows.length > 0);
  const leftOut = drawAll.asking ? leftOutOf(drawAll.asking) : [];
  /** Reused sheets already approved where they come from; the others have their own line by episode (spec R15). */
  const approvedReuse = drawAll.asking
    ? drawAll.asking.reuse.filter((row) => series.reuseFor(row.id)?.approved !== false)
    : [];
  const drawAllCount = drawAll.plan.reuse.length + drawAll.plan.reference.length + drawAll.plan.draw.length;
  // VC (P-1..P-3): one listener on the Voice Bible for the step; each character card shows its own
  // profile, and the series section lists the rest.
  const voiceBibleOn = isRc3VoiceBibleEnabled();
  const voiceProfiles = useRc3VoiceProfiles(step.projectId, step.seriesId, voiceBibleOn && step.enabled);
  const voiceCards = up.run ? sharedWith(voiceProfiles, characters.map((row) => ({ id: row.id, label: row.label }))) : new Map<string, string[]>();
  const onCards: ReadonlySet<string> = new Set(voiceCards.keys());
  const [plans, setPlans] = useState<Rc3VideoPlan[]>([]);
  const [clips, setClips] = useState<Rc3Clip[]>([]);
  const voices = useRc3Voices(step.enabled ? step.projectId : null);
  const glossary = useRc3Glossary(step.enabled ? step.projectId : null);
  const genders = useMemo(() => rc3GlossaryGenders(glossary), [glossary]);
  // S3-207 (G-03): the cast side by side, on the same switch as the character records. Which characters share which
  // scenes of the run shown here; read once the records list is there, and again when it changes what it is made of (a
  // person, a version) or after an approval or answer was taken (S207-R-L3). Off, nothing is read.
  const recordList = step3Records.list;
  const castRefresh = castRefreshKey(recordList, step3Records.decided);
  const step3Cast = useRc3Step3Cast(
    step.enabled ? step.projectId : null,
    up.run?.id ?? null,
    recordsOn && recordList !== null,
    castRefresh
  );
  const sceneLabels = useMemo(() => {
    if (!recordsOn) return {};
    const places = placeNames(glossary);
    return Object.fromEntries(
      scenesOf(up.run?.script)
        .filter((scene) => scene.scene_id)
        .map((scene) => [scene.scene_id, sceneSlug(scene, places)])
        .filter(([, slug]) => slug)
    );
  }, [recordsOn, glossary, up.run?.script]);

  const runId = up.run?.id ?? null;
  const directionId = up.direction?.id ?? null;
  const storyboardId = up.storyboard?.id ?? null;
  const projectId = step.enabled ? step.projectId : null;
  useEffect(() => {
    setPlans([]);
    if (!projectId || !runId || !directionId || !storyboardId) return;
    return subscribeToRc3VideoPlans(projectId, runId, directionId, storyboardId, setPlans);
  }, [projectId, runId, directionId, storyboardId]);

  // The newest plan (plans arrive newest first): the one a redraw would leave behind.
  const planId = plans[0]?.id ?? null;
  useEffect(() => {
    setClips([]);
    if (!projectId || !runId || !directionId || !storyboardId || !planId) return;
    return subscribeToRc3Clips(projectId, runId, directionId, storyboardId, planId, setClips);
  }, [projectId, runId, directionId, storyboardId, planId]);

  // #1033 D12: "Change voice" on the video step names a character. Scroll to its picker once the
  // rows are there, then clear the focus.
  const focusVoice = step.rc3Selection.focusVoice ?? null;
  const setSelection = step.setRc3Selection;
  useEffect(() => {
    if (!focusVoice || sheets.loading) return;
    setTab('character');
    const node = Array.from(document.querySelectorAll<HTMLElement>('[data-voice-row]')).find(
      (el) => el.dataset.voiceRow === focusVoice.variantId
    );
    node?.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
    // Rows that have not arrived yet: keep the focus until they do. An unknown ID is dropped.
    if (node || sheets.rows.length > 0) setSelection({ focusVoice: null });
  }, [focusVoice, sheets.loading, sheets.rows, setSelection]);

  // Owner decisions 2026-12-19: one card per character and version, filled in and approved before the drawing.
  // The place plan draws from text only, so a webtoon's places are drawn from their own cards (#1209 P2).
  const placePlanOn = config?.placePlan === true && step.projectType !== 'webtoon-to-video-rc3';
  const placePlan = useRc3PlacePlan(step.enabled ? step.projectId : null, placePlanOn, up.run?.id ?? null, sheets.styleText, step.imageModel);
  /** #1200 D4: offered beside every failed drawing on this page. */
  const switchModel = <SwitchToNanoBanana current={step.imageModel ?? config?.imageModels?.default} onSave={step.saveImageModel} />;
  // The pictures just drawn are the places' own pictures too (the server saves them so): the list reads them again.
  const drawingPlaces = placePlan.drawing;
  const wasDrawingPlaces = useRef(false);
  const refreshSheets = sheets.refresh;
  useEffect(() => {
    if (wasDrawingPlaces.current && !drawingPlaces) void refreshSheets();
    wasDrawingPlaces.current = drawingPlaces;
  }, [drawingPlaces, refreshSheets]);
  const flow = useCharacterFlow({
    projectId: step.projectId,
    enabled: recordsOn && step.enabled,
    records: step3Records,
    rows: characters,
    sheets,
    fromCards: recordsOn && config?.sheetFromRecord === true,
    forDraw: identityOn ? identity.forDraw : undefined,
    onApproved: identityOn ? (ids) => keepHidden(ids) : undefined,
  });
  // A face the script keeps from the viewer stays hidden in every picture once its card is approved, unless the person
  // says on the card that it may be shown.
  const [faceShown, setFaceShown] = useState<ReadonlySet<string>>(new Set());
  const hiddenInScript = useMemo(
    () => hiddenFaces(scenesOf(up.run?.script), (id) => {
      const known = flow.cards.get(id);
      return (known && personName(known.person.record, 'ko')) || undefined;
    }),
    [up.run?.script, flow.cards]
  );
  const identityRecordOf = (id: string) =>
    identityOn && identity.listProject === step.projectId ? (identity.list?.records?.[id] ?? null) : undefined;
  const saveFace = async (id: string, hidden: boolean): Promise<boolean> => {
    const saved = identityRecordOf(id);
    if (saved === undefined || isFaceHidden(saved) === hidden) return true;
    const others = (saved?.constraints ?? []).filter((c) => c.kind !== 'face_hidden');
    return identity.saveRecord(
      id,
      {
        inheritsFrom: saved?.inheritsFrom ?? null,
        ageNote: saved?.ageNote ?? '',
        constraints: hidden ? [...others, { kind: 'face_hidden' }] : others,
      },
      saved?.version ?? 0
    );
  };
  async function keepHidden(ids: string[]) {
    for (const id of ids) if (hiddenInScript.has(id) && !faceShown.has(id)) await saveFace(id, true);
  }
  const hiddenFaceOf = (id: string, done: boolean): HiddenFace | undefined => {
    const saved = identityRecordOf(id);
    const quote = hiddenInScript.get(id) ?? '';
    if (saved === undefined || (!quote && !isFaceHidden(saved))) return undefined;
    return {
      quote,
      hidden: isFaceHidden(saved) || (!done && !faceShown.has(id)),
      busy: identity.busy.includes(id),
      onChange: (hidden) => {
        setFaceShown((prev) => {
          const next = new Set(prev);
          if (hidden) next.delete(id);
          else next.add(id);
          return next;
        });
        // Before the approval a script's face is only decided here; approving the card saves it.
        if (done || !hidden) void saveFace(id, hidden);
      },
    };
  };
  const cardsRef = useRef(flow.cards);
  cardsRef.current = flow.cards;

  // "Fix this" (handoff §4.4): a blocker on another step names a sheet; open its tab and card.
  const sheetRows = sheets.rows;
  useEffect(
    () =>
      onFixReveal((id) => {
        if (id === 'art-style') return setTab('style');
        if (id === 'voices') {
          setTab('character');
          return setMoreVoices(true);
        }
        if (id.startsWith('person:')) {
          setTab('character');
          const owner = [...cardsRef.current].find(([, card]) => `person:${card.person.record.recordKey}` === id);
          const own = owner && sheetRows.find((r) => r.kind === 'character' && r.id === owner[0]);
          if (own) setSelectedByKind((prev) => (prev.character === rowKey(own) ? prev : { ...prev, character: rowKey(own) }));
          return;
        }
        // "3 pictures are missing": the first one of them.
        const row = id === 'sheets-missing' ? sheetRows.find((r) => !r.docId) : id.startsWith('sheet:') ? sheetRows.find((r) => r.id === id.slice('sheet:'.length)) : undefined;
        if (!row) return;
        setTab(row.kind);
        setSelectedByKind((prev) => (prev[row.kind] === rowKey(row) ? prev : { ...prev, [row.kind]: rowKey(row) }));
      }),
    [sheetRows]
  );

  if (!step.enabled) {
    return <div className="p-6 text-sm text-ink-muted">{t('rc3_script_disabled')}</div>;
  }

  const unprepared = sheets.rows.filter((row) => !row.docId).length;
  // The count is of what the script uses: an entry outside it is counted apart, never as missing (spec D7).
  const scriptRows = sheets.rows.filter((row) => !isOutsideScript(row));
  const outsideCount = sheets.rows.length - scriptRows.length;
  const drawn = scriptRows.filter((row) => row.imageRef).length;
  const drawnLabel = interpolate(t('rc3_sheets_drawn_count'), { drawn, total: scriptRows.length });
  // Library order: characters, backgrounds, items — the same order the rows are drawn in below.
  const ordered = GROUPS.flatMap(({ kind }) => sheets.rows.filter((row) => row.kind === kind));
  const kindsWithRows = GROUPS.filter(({ kind }) => ordered.some((row) => row.kind === kind));
  const wantedKind: Rc3SheetRow['kind'] = tab === 'style' ? 'character' : tab;
  const activeKind = kindsWithRows.some(({ kind }) => kind === wantedKind) ? wantedKind : (kindsWithRows[0]?.kind ?? wantedKind);
  const onRows = tab !== 'style';
  // Everyone the story has, for the notes about two people who look alike; the cards themselves come from `flow`.
  const people = recordList ? personViews(recordList.records, { outfits: outfitStatesOn }) : [];
  const carded = new Set([...flow.cards.values()].map((card) => card.person.record.recordKey));
  const pictureOfCard = (cardId: string) => sheets.cardPicture?.(cardId) ?? sheets.rows.find((row) => row.docId === cardId)?.imageRef ?? null;
  const alike = alikeNotes(people, step3Cast.scenes, sceneLabels, language, t);
  // A project the records are not for shows its drawings alone, as before there were cards; never a failure to read them.
  const recordsHere = recordsOn && !(recordList === null && step3Records.readFailure === 'notAllowed');
  const cardsTab = recordsHere && activeKind === 'character';
  const tabRows = ordered.filter((row) => row.kind === activeKind);
  const picked = selectedByKind[activeKind];
  const activeKey = (picked && tabRows.some((row) => rowKey(row) === picked) ? picked : null) ?? (tabRows[0] ? rowKey(tabRows[0]) : null);
  // What the PD reads for each entry: never a raw id, and variants of one name (a child and an
  // adult) told apart within their own kind. Step 3 raw-ID follow-up (OQ-7, plan Q1): Step 3's own names
  // (`step3CardNames`): the 3 life-stage endings in words, "모습 n" where no word tells cards apart, unique within a
  // kind. Display only: the shared `entityLabels` and `variantWord` are unchanged on every other step.
  const names = step3CardNames(sheets.rows, t);
  const nameOf = (row: Rc3SheetRow) => names[`${row.kind}:${row.id}`] ?? row.label;
  // E2: a linked base that is not a card here, with no sheet name, is spelled out with its version word.
  const spellName = (id: string) => step3SpelledName(id, t);
  // Step 3 M1-8 (S3-103 part a; owner decision of 2026-11-26: always on, no switch): the glossary's role, age group and
  // keywords on the cards, and one person's versions grouped in the list. From the glossary this page reads
  // (`useRc3Glossary`); the groups are the page's own (`sameEntitySuggestions`: one glossary person record, from its own
  // version list, never from names), never the sheets hook's M0-only `sameEntity`. With no glossary, or nothing in it
  // to show, there are no groups and no facts, and the page is as before. It changes what the page shows, never a request.
  const listEntries =
    activeKind === 'character' ? libraryEntries(tabRows, sameEntitySuggestions({ glossary, rows: sheets.rows })) : null;
  const glossaryFactsFor = (row: Rc3SheetRow): Rc3GlossaryFacts | null => glossaryFactsOf(glossary, row.kind, row.id);
  const keywordsFor = (row: Rc3SheetRow, facts: Rc3GlossaryFacts) => {
    const exclude = [facts.name, nameOf(row)];
    if (row.kind === 'character') {
      // The card's version word in both languages, so the keywords shown do not depend on the page's language.
      const token = row.id.split('_').filter(Boolean).pop() ?? '';
      exclude.push(variantWord((key) => translate(key, 'ko'), token), variantWord((key) => translate(key, 'en'), token));
      // Step 3 raw-ID follow-up: and Step 3's own version words (PRETEEN, TEEN, ELDER), in both languages too.
      for (const lang of ['ko', 'en'] as const) {
        const word = step3VersionWord((key) => translate(key, lang), token);
        if (word) exclude.push(word);
      }
    }
    return keywordsToShow(facts.tags, exclude);
  };
  // M0 CP1.2: a character card's name by its ID, for the identity reference a linked card shows. S3-005 final pass: the
  // same names in the identity panel, told apart without IDs. Step 3 raw-ID follow-up: the page's names are unique within
  // a kind (`step3CardNames`, "모습 n" where no word tells cards apart), so no ID is ever added.
  const characterNames: Record<string, string> = Object.fromEntries(characters.map((r) => [r.id, nameOf(r)]));
  const characterNameOf = (entityId: string): string | undefined => characterNames[entityId];
  // M0 CP1.3: the identity list this page shows, and only for its own project. A character card shows its identity
  // reference from it. S3-005 final pass: Draw goes by the same list once confirmed (`identity.forDraw`): it waits for a
  // read or identity action still running, reads a list that could not be read once more, and goes without the
  // reference if it still cannot; the card shows each of those states.
  const shownIdentity = identityOn && identity.listProject === step.projectId ? identity.list : null;
  // Step 3 M0 (S3-005): the glossary's versions of one person, for a character card. Versions share their glossary
  // name, so every card is named by a name that tells it apart (the page's names, unique within a kind; never an ID). No
  // version is ranked or suggested as the base: the PD chooses (fix pass 3).
  const sameEntityOf = (row: Rc3SheetRow): SameEntityHint | null => {
    const group = step3On ? sameEntityFor(sheets.sameEntity ?? [], row.id) : null;
    if (!group) return null;
    const otherVersionIds = group.memberIds.filter((id) => id !== row.id && characters.some((c) => c.id === id));
    if (otherVersionIds.length === 0) return null;
    return {
      otherVersionIds,
      drawnIds: otherVersionIds.filter((id) => Boolean(characters.find((c) => c.id === id)?.imageRef)),
      names: characterNames,
    };
  };
  // VC P-2: the other character cards that show the same voice profile, by their display names.
  const voiceOf = (row: Rc3SheetRow) => profileForRow(voiceProfiles, row.id, row.label);
  const sharedNamesOf = (row: Rc3SheetRow, docId: string | undefined) =>
    (docId ? voiceCards.get(docId) ?? [] : [])
      .filter((id) => id !== row.id)
      .map((id) => characters.find((other) => other.id === id))
      .filter((other): other is Rc3SheetRow => Boolean(other))
      .map(nameOf);
  // Owner, 2026-12-19: a storyboard is drawn only from what a person approved, so a drawn object or place still says so.
  const itemOf = (row: Rc3SheetRow) => (row.kind === 'item' ? recordList?.items?.find((item) => item.readable && item.ids.includes(row.id)) : undefined);
  const toApprove = (row: Rc3SheetRow) =>
    row.kind === 'item'
      ? Boolean(itemOf(row)?.waiting.length)
      : placePlanOn && row.kind === 'background' && ['waiting', 'not_drawn'].includes(plannedPlace(placePlan, row.id)?.approval ?? '');
  const waitingRows = ordered.filter(toApprove);
  const statusText = (row: Rc3SheetRow) => {
    const status = sheets.states[rowKey(row)]?.status;
    if (status === 'generating') return t('rc3_sheets_drawing');
    if (status === 'failed') return t('rc3_sheets_failed');
    const card = flow.cards.get(row.id);
    if (card && !card.done && !row.imageRef) {
      const left = openFields(card.view).length;
      return left > 0 ? interpolate(t('rc3_card_left'), { n: left }) : t('rc3_card_to_approve');
    }
    if (!row.docId) return t('rc3_sheets_no_entry');
    if (toApprove(row)) return t('rc3_card_to_approve');
    return row.imageRef ? t('rc3_sheets_drawn') : t('rc3_sheets_not_drawn');
  };
  const toneOf = (row: Rc3SheetRow): StatusTone => {
    const status = sheets.states[rowKey(row)]?.status;
    if (status === 'generating') return 'running';
    if (status === 'failed') return 'failed';
    if (!row.docId) return 'neutral';
    if (toApprove(row)) return 'blocked';
    return row.imageRef ? 'ready' : 'blocked';
  };
  /** A card's entry in the list beside the cards. M1-8 only nests these under a person; the entry itself is unchanged. */
  const entryButton = (row: Rc3SheetRow) => {
    const key = rowKey(row);
    const active = key === activeKey;
    const tone = toneOf(row);
    return (
      <button
        type="button"
        aria-pressed={active}
        aria-label={`${nameOf(row)}, ${statusText(row)}`}
        // Step 3 raw-ID follow-up (Q3): no ID on hover; the ID is in the card's folded technical details.
        data-row-id={row.id}
        onClick={() => setSelectedByKind((prev) => ({ ...prev, [row.kind]: key }))}
        className={cn(
          'group flex w-full items-center gap-3 rounded-2xl p-2 pr-3 text-left outline-none transition-colors focus-visible:ring-2 focus-visible:ring-brand-strong/60',
          active ? 'bg-brand/15 ring-1 ring-inset ring-brand-strong/40' : 'hover:bg-white/[0.05]'
        )}
      >
        <span className="relative flex size-12 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-line bg-black/50">
          {row.imageRef ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={row.imageRef} alt="" className="h-full w-full object-cover" />
          ) : (
            <ImageIcon aria-hidden className="size-5 text-ink-subtle" strokeWidth={1.5} />
          )}
          {tone === 'running' && (
            <span className="absolute inset-0 flex items-center justify-center bg-canvas/60">
              <Loader2 aria-hidden className="size-4 animate-spin text-brand-strong" />
            </span>
          )}
        </span>
        {/* Drawn from attributes so each name stays a single text in the page. */}
        <span aria-hidden className="min-w-0 flex-1">
          <span
            data-text={nameOf(row)}
            className={cn('block truncate text-small font-medium before:content-[attr(data-text)]', active ? 'text-ink' : 'text-ink-muted group-hover:text-ink')}
          />
          <span data-text={statusText(row)} className="block truncate text-[12px] text-ink-subtle before:content-[attr(data-text)]" />
        </span>
        <StatusDot tone={tone} />
      </button>
    );
  };
  /** Step 3 M1-8: a person's heading in the list, by the glossary's own name, never an ID. */
  const personHeading = (entry: { name: string; rows: Rc3SheetRow[] }) =>
    interpolate(t(entry.name ? 'rc3_sheets_person_group' : 'rc3_sheets_person_group_unnamed'), {
      name: entry.name,
      count: entry.rows.length,
    });

  return (
    <div className="mx-auto w-full max-w-[88rem] space-y-5">
      <WorkspaceToolbar
        actions={
          up.run && (
            <>
              <Rc3UpstreamPicker
                labelKey="rc3_step_pick_run"
                missingKey="rc3_step_approve_script_first"
                options={up.runs.map((r) => ({
                  id: r.id,
                  label: formatRc3RunTag(up.runTags[r.id], (n) => interpolate(t('rc3_script_source_part'), { n })),
                }))}
                state={up.runsState}
                selectedId={up.run?.id ?? null}
                onChange={(id) => step.setRc3Selection({ runId: id, directionId: null, storyboardId: null })}
                approveStageId={step.stageIdOf('rc3-script')}
                onGoApprove={step.goToStage}
              />
              <span className="inline-flex items-center gap-2.5 rounded-full border border-line bg-white/[0.04] py-1.5 pl-3 pr-3.5 text-xs font-medium tabular-nums text-ink-muted">
                <ProgressBar
                  value={scriptRows.length > 0 ? drawn / scriptRows.length : 0}
                  label={drawnLabel}
                  tone={scriptRows.length > 0 && drawn === scriptRows.length ? 'completed' : 'brand'}
                  className="w-14"
                />
                <span data-testid="sheets-drawn-count">
                  {drawnLabel}
                  {outsideCount > 0 && ` · ${interpolate(t('rc3_sheets_drawn_outside'), { n: outsideCount })}`}
                </span>
              </span>
              {waitingRows.length > 0 && (
                // Owner, 2026-12-19: the storyboard waits for these; the button opens the next one.
                <UiButton size="sm" variant="secondary" data-testid="sheets-to-approve" onClick={() => requestFix({ stage: 41, id: `sheet:${waitingRows[0].id}` })}>
                  {interpolate(t('rc3_sheets_to_approve'), { n: waitingRows.length })}
                </UiButton>
              )}
              {sheets.error && <span className="text-sm text-status-failed">{jobFailureText(sheets.error, language)}</span>}
              {drawAll.running ? (
                <UiButton size="sm" variant="secondary" onClick={drawAll.stop} disabled={drawAll.finishing}>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  {drawAll.finishing ? t('rc3_sheets_draw_all_stopping') : t('rc3_sheets_draw_all_stop')}
                </UiButton>
              ) : (
                // #1158: one clear action at a time, so not before every entry is prepared.
                !sheets.loading && !sheets.creating && unprepared === 0 && drawAllCount > 0 && (
                  <UiButton size="sm" onClick={() => void drawAll.ask()} disabled={drawAll.checking || comicPanels.status === 'loading' || comicStyle.busy}>
                    {drawAll.checking && <Loader2 className="h-4 w-4 animate-spin" />}
                    {interpolate(t('rc3_sheets_draw_all'), { count: drawAllCount })}
                  </UiButton>
                )
              )}
            </>
          )
        }
      >
        <WorkspaceTitle icon={Users} title={t('rc3_sheets_title')} />
        {up.run ? (
          <SegmentTabs<SheetsTab>
            label={t('rc3_sheets_title')}
            items={[
              ...(kindsWithRows.length > 0 ? kindsWithRows : GROUPS.slice(0, 1)).map(({ kind, titleKey }) => {
                const rows = sheets.rows.filter((row) => row.kind === kind);
                const ready = rows.filter((row) => row.imageRef).length;
                return {
                  id: kind,
                  label: t(titleKey),
                  done: rows.length > 0 && ready === rows.length && !rows.some(toApprove),
                  count: rows.length === 0 ? undefined : ready === rows.length ? rows.length : `${ready}/${rows.length}`,
                };
              }),
              ...(expert || tab === 'style' ? [{ id: 'style' as const, label: t('rc3_step3_guide_art_style'), done: hasStyleImages }] : []),
            ]}
            value={onRows ? activeKind : tab}
            onChange={setTab}
          />
        ) : (
          <Rc3UpstreamPicker
            labelKey="rc3_step_pick_run"
            missingKey="rc3_step_approve_script_first"
            options={up.runs.map((r) => ({
              id: r.id,
              label: formatRc3RunTag(up.runTags[r.id], (n) => interpolate(t('rc3_script_source_part'), { n })),
            }))}
            state={up.runsState}
            selectedId={null}
            onChange={(id) => step.setRc3Selection({ runId: id, directionId: null, storyboardId: null })}
            approveStageId={step.stageIdOf('rc3-script')}
            onGoApprove={step.goToStage}
          />
        )}
      </WorkspaceToolbar>

      {up.run && (
        <>
          {drawAll.asking && (
            <ConfirmDialog
              open
              onOpenChange={(open) => {
                if (!open) drawAll.cancel();
              }}
              tone="default"
              title={interpolate(t('rc3_sheets_draw_all_title'), {
                count: drawAll.asking.reuse.length + drawAll.asking.reference.length + drawAll.asking.draw.length,
              })}
              description={
                <span className="block space-y-2" data-testid="draw-all-details">
                  {approvedReuse.length > 0 && (
                    <span className="block">
                      {interpolate(t('rc3_sheets_draw_all_reuse'), { names: approvedReuse.map(nameOf).join(', ') })}
                    </span>
                  )}
                  {[...unapprovedReuseByEpisode(drawAll.asking.reuse)].map(([episode, rows]) => (
                    <span className="block text-status-draft" key={episode}>
                      {interpolate(t('rc3_sheets_draw_all_reuse_unapproved'), { episode, names: rows.map(nameOf).join(', ') })}
                    </span>
                  ))}
                  {drawAll.asking.reference.length > 0 && (
                    <span className="block">
                      {interpolate(t('rc3_sheets_draw_all_reference'), { names: drawAll.asking.reference.map(nameOf).join(', ') })}
                    </span>
                  )}
                  {drawAll.asking.reference.length + drawAll.asking.draw.length > 0 && (
                    <>
                      <span className="block font-medium text-ink">
                        {interpolate(t('rc3_sheets_draw_all_split'), {
                          characters: paid.filter((row) => row.kind === 'character').length,
                          places: paid.filter((row) => row.kind === 'background').length,
                          props: paid.filter((row) => row.kind === 'item').length,
                        })}
                      </span>
                      <span className="block">{t('rc3_sheets_draw_all_cost')}</span>
                      {(() => {
                        // #1209: said before it starts, so a person can pick panels first.
                        const fromText = comicPanels.status === 'off' ? [] : paid.filter((row) =>
                          row.kind === 'character'
                            ? sheets.nextDrawing(row, shownIdentity).panels.length === 0
                            : row.kind === 'background' && placePanelPicks(row, comicPanels, scenes).length === 0
                        );
                        return fromText.length > 0 && (
                          <span className="block text-status-draft">
                            {interpolate(t('rc3_comic_panels_draw_all_text'), { names: fromText.map(nameOf).join(', ') })}
                          </span>
                        );
                      })()}
                      {!sheets.styleText && !hasStyleImages && (
                        <span className="block text-status-draft">{t('rc3_sheets_draw_all_no_style')}</span>
                      )}
                    </>
                  )}
                  {leftOut.map(([key, rows]) => (
                    <span className="block" key={key}>
                      {interpolate(t(key), { names: rows.map(nameOf).join(', ') })}
                    </span>
                  ))}
                </span>
              }
              confirmLabel={t('rc3_sheets_draw')}
              cancelLabel={t('cancel')}
              onConfirm={drawAll.confirm}
            />
          )}
          {!drawAll.running && !sheets.loading && (
            // Spec D13: what Draw all leaves out, also while its button is hidden.
            <div data-testid="draw-all-left-out" className="space-y-1 px-1 text-sm text-ink-secondary">
              {leftOutOf(drawAll.plan).map(([key, rows]) => (
                <p key={key} role="status">{interpolate(t(key), { names: rows.map(nameOf).join(', ') })}</p>
              ))}
            </div>
          )}
          {comicPanels.status === 'failed' && (
            <p role="alert" className="px-1 text-sm text-status-failed">{t('rc3_comic_panels_read_failed')}</p>
          )}
          {drawAll.linksFailed && (
            <p role="status" className="px-1 text-sm text-status-failed">{t('rc3_sheets_draw_all_no_links')}</p>
          )}
          {drawAll.skipped.length > 0 && (
            <p role="status" className="px-1 text-sm text-status-draft">
              {interpolate(t('rc3_sheets_draw_all_skipped'), {
                names: sheets.rows.filter((row) => drawAll.skipped.includes(rowKey(row))).map(nameOf).join(', '),
              })}
            </p>
          )}
          {(sheets.creating || (!sheets.loading && unprepared > 0)) && (
            // #1158: the first thing to do here, so it comes first. Only while some entries still need a sheet slot.
            <section
              aria-labelledby="sheets-prepare-title"
              data-testid="sheets-prepare"
              className="flex flex-wrap items-center justify-between gap-4 rounded-3xl border border-brand-strong/40 bg-brand/[0.08] px-6 py-5"
            >
              <div className="min-w-0 max-w-3xl space-y-1">
                <h2 id="sheets-prepare-title" className="text-title-md font-semibold text-ink">
                  {t('rc3_sheets_prepare_title')}
                </h2>
                <p className="text-sm leading-relaxed text-ink-muted">
                  {interpolate(t('rc3_sheets_prepare_body'), { count: unprepared })}
                </p>
              </div>
              <UiButton onClick={() => void sheets.createEntries()} disabled={sheets.creating}>
                {sheets.creating && <Loader2 className="h-4 w-4 animate-spin" />}
                {sheets.creating ? t('rc3_sheets_creating') : t('rc3_sheets_create')}
              </UiButton>
            </section>
          )}
          <p className="max-w-4xl px-1 text-sm leading-relaxed text-ink-muted">{t('rc3_sheets_intro')}</p>
          {step.projectId && (
            // Keyed: typed, unsaved text never carries over to another project. Siblings need different keys, or React leaves copies.
            <ArtStyleField
              key={`style:${step.projectId}`}
              saved={step.artStyle ?? ''}
              effective={sheets.styleText ?? ''}
              onSave={step.saveArtStyle}
            />
          )}
          {step.projectId && config?.imageModels && (
            <ImageModelField
              key={`model:${step.projectId}`}
              saved={step.imageModel}
              models={config.imageModels}
              onSave={step.saveImageModel}
            />
          )}
          {step.projectType === 'manga-to-video-rc3' && (
            <p className="px-1 text-sm text-ink-muted">{t('rc3_comic_panels_manga')}</p>
          )}
          {(comicStyle.notUsed || comicStyle.failed) && (
            <div className="flex flex-wrap items-center gap-3 px-1 text-sm text-status-draft" data-testid="comic-style">
              {comicStyle.notUsed && <p>{t('rc3_comic_style_not_used')}</p>}
              {comicStyle.failed && <p role="alert" className="text-status-failed">{t('rc3_comic_style_failed')}</p>}
              <Button variant="secondary" size="sm" disabled={comicStyle.busy} onClick={() => void comicStyle.use()}>
                {t('rc3_comic_style_use')}
              </Button>
            </div>
          )}
          {step.projectId && (
            <StyleProfilePanel
              projectId={step.projectId}
              profile={style.profile}
              onSave={(anchors, rules) => style.save(anchors, rules, sheets.styleText)}
            />
          )}
          {onRows && sheets.rows.length === 0 && !sheets.loading && (
            <p className="rounded-3xl border border-dashed border-line-strong bg-white/[0.015] px-6 py-10 text-center text-sm text-ink-muted">
              {t('rc3_sheets_empty')}
            </p>
          )}

          {sheets.rows.length > 0 && (
            <div className={cn('space-y-4', !onRows && 'hidden')}>
              {cardsTab && (
                <CharacterCardsBar
                  records={step3Records}
                  progress={flow.progress}
                  approving={flow.approving}
                  drawing={flow.drawing}
                  onApproveAll={flow.approveAll}
                  onDrawAll={flow.drawAll}
                />
              )}
            <div className="grid items-start gap-5 lg:grid-cols-[17rem_minmax(0,1fr)]">
              {/* Library: the entries of the open tab, with their sheet and state */}
              <FollowColumn>
              <nav
                data-fix-id="sheets-library"
                data-fix-also="sheets-missing"
                aria-label={t('rc3_sheets_title')}
                className="rounded-3xl border border-line bg-surface-raised/30 p-2 shadow-card"
              >
                <ul className="space-y-1">
                  {listEntries
                    ? listEntries.map((entry) =>
                        entry.kind === 'card' ? (
                          <li key={rowKey(entry.row)}>{entryButton(entry.row)}</li>
                        ) : (
                          // Step 3 M1-8: one person's versions under the person's name; only shown together, never linked.
                          <li key={`person:${rowKey(entry.rows[0])}`} data-testid={`library-person-${entry.rows[0].id}`}>
                            <p
                              id={`library-person-heading-${entry.rows[0].id}`}
                              className="break-words px-2 pb-1 pt-2 text-[12px] font-medium text-ink-subtle"
                              title={t('rc3_sheets_person_group_hint')}
                            >
                              {personHeading(entry)}
                            </p>
                            <ul className="space-y-1 pl-3" aria-labelledby={`library-person-heading-${entry.rows[0].id}`}>
                              {entry.rows.map((row) => (
                                <li key={rowKey(row)}>{entryButton(row)}</li>
                              ))}
                            </ul>
                          </li>
                        )
                      )
                    : tabRows.map((row) => <li key={rowKey(row)}>{entryButton(row)}</li>)}
                </ul>
              </nav>
              </FollowColumn>

              {/* The open entry. Every entry stays mounted (as before); only the open one is shown. */}
              <div className="min-w-0">
                {ordered.map((row) => {
                  const key = rowKey(row);
                  const state = sheets.states[key];
                  const generating = state?.status === 'generating';
                  const facts = glossaryFactsFor(row);
                  const drawing = row.kind === 'background' ? null : sheets.nextDrawing(row, shownIdentity);
                  const card = row.kind === 'character' ? flow.cards.get(row.id) : undefined;
                  const locked = row.kind === 'character' && flow.locked(row);
                  const voice = row.kind === 'character' && (() => {
                            // #1033: the backend reads the sheet text or the glossary text, never a story fact.
                            const text = row.docId || row.inGlossary ? row.description : '';
                            return (
                              <div data-voice-row={row.id}>
                                <Rc3VoicePicker
                                  variantId={row.id}
                                  current={voices.voiceFor(row.id, genders[row.id], text)}
                                  impactOf={(voiceId) =>
                                    rc3VoiceImpact(
                                      clips,
                                      row.id,
                                      voiceId ?? rc3ResolveVoice(row.id, null, genders[row.id], text)
                                    )
                                  }
                                  onPick={(voiceId) => voices.pick(row.id, voiceId)}
                                />
                              </div>
                            );
                          })();
                  const ownVoice = voiceBibleOn && row.kind === 'character' && step.projectId && (
                            // VC P-1: this character's own voice, on its card.
                            <CharacterVoice
                              projectId={step.projectId}
                              rowId={row.id}
                              name={nameOf(row)}
                              profile={voiceOf(row)}
                              sharedNames={sharedNamesOf(row, voiceOf(row)?.docId)}
                              runId={up.run?.id ?? null}
                              approver={step.approver}
                            />
                          );
                  const guardNote = (() => {
                            // Step 3 M0 (S3-004b CP4.2, O-11): the prompt guard (off by default) only suggests; the PD
                            // accepts or keeps. A hidden-face rule is suggested only once the constraint is saved (O-12).
                            const suggestion =
                              sheets.lookSuggestion?.(row, {
                                // The saved record, as the identity panel reads it (a card with no sheet has no list row).
                                faceHidden: isFaceHidden(shownIdentity?.records?.[row.id] ?? null),
                              }) ?? null;
                            return suggestion && sheets.acceptLookSuggestion && sheets.keepLookSuggestion ? (
                              <LookSuggestion
                                rowId={row.id}
                                suggestion={suggestion}
                                disabled={generating}
                                onAccept={() => sheets.acceptLookSuggestion!(row, suggestion)}
                                onKeep={() => sheets.keepLookSuggestion!(row)}
                              />
                            ) : null;
                          })();
                  const styleHint = config?.sheetEditRedraw && row.kind !== 'background' && !sheets.styleText && !hasStyleImages && !row.imageRef && (
                            // #1071 (D4): suggested, never required: Draw stays enabled. Style images saved in the
                            // panel above also set the style (every draw sends them), so they clear the hint too.
                            <p className="text-xs leading-relaxed text-status-draft" data-testid={`sheet-no-style-${row.id}`}>
                              {t('rc3_sheets_no_style_hint')}
                            </p>
                          );
                  const identityTools = identityOn && row.kind === 'character' && row.docId && (
                            <IdentityPanel
                              entityId={row.id}
                              drawn={Boolean(row.imageRef)}
                              others={characters
                                .filter((other) => other.id !== row.id && other.imageRef)
                                .map((other) => ({ id: other.id, label: other.label }))}
                              identity={identity}
                              nameOf={characterNameOf}
                              spellName={spellName}
                              {...(step3On ? { sameEntity: sameEntityOf(row) } : {})}
                              // S3-004b CP4.3 (O-12): the story says the face is hidden; the panel suggests the box.
                              faceHiddenInStory={sheets.faceHiddenInStory?.(row) ?? false}
                              // CC-2 phase review L-b: with the approved crops on, crops are decided on the Step 3 card.
                              cropsInStep3={picturePins.cropsOn}
                            />
                          );
                  const problems = (
                    <>
                          {state?.status === 'failed' && (
                            <div data-testid={`sheet-failed-${row.id}`} className="rounded-xl border border-status-failed/30 bg-status-failed/10 px-3 py-2 text-xs text-status-failed">
                              {/* #1182: a failure after the card's picture says the picture is the earlier one. */}
                              {t(state.overPicture ? 'rc3_sheets_last_attempt_failed' : 'rc3_sheets_failed')}:{' '}
                              {state.styleDrift ? interpolate(t('rc3_sheets_style_drift'), { action: t(drawActionKey(row)) }) : jobFailureText(state.error, language)}
                              {state.overPicture && ` ${t('rc3_sheets_earlier_picture_kept')}`}
                              <div className="mt-2 empty:hidden">
                                {switchModel}
                              </div>
                            </div>
                          )}
                          {state?.status === 'failed' && state.personSentences && state.personSentences.length > 0 && (
                            <div className="space-y-2 rounded-xl border border-line bg-white/[0.02] p-3 text-xs text-ink-muted">
                              <div>{t('rc3_sheets_person_found')}</div>
                              <ul className="list-disc pl-5">
                                {state.personSentences.map((sentence) => (
                                  <li key={sentence}>{sentence}</li>
                                ))}
                              </ul>
                              {state.personNothingLeft ? (
                                <div data-testid={`sheet-person-nothing-left-${row.id}`}>{t('rc3_sheets_person_nothing_left')}</div>
                              ) : (
                                <Button variant="secondary" size="sm" disabled={generating} onClick={() => void sheets.removeAndDraw(row)}>
                                  {t('rc3_sheets_person_remove_draw')}
                                </Button>
                              )}
                            </div>
                          )}
                          {(() => {
                            const offer = !row.imageRef ? series.offerFor(row.id) : null;
                            return offer && offerRowKind(offer) === row.kind ? (
                              <SeriesSheetOffer offer={offer} series={series} onUsed={() => void sheets.refresh()} />
                            ) : null;
                          })()}
                    </>
                  );
                  const promptTools = (
                    <>
                          {row.kind !== 'item' && comicPanels.status !== 'off' && (
                            <ComicPanels
                              key={`comic:${key}`}
                              row={row}
                              comic={comicPanels}
                              scenes={scenes}
                              next={drawing ?? placeNextDrawing(row, comicPanels, scenes)}
                              fromRecord={Boolean(sheets.recordLook?.(row))}
                              disabled={generating}
                              actions={sheets}
                            />
                          )}
                          <SheetEditArea
                            row={row}
                            actions={sheets}
                            busy={generating}
                            // M0 CP1.2: the identity reference and sentence the next draw uses, from the page's list.
                            // CP1.3 / S3-005 final pass: Draw goes by the same list once confirmed; the card says when it
                            // is still being read, could not be read, or a linked reference cannot be used, and what the
                            // last Draw did when the card could not show it beforehand.
                            identityList={shownIdentity}
                            identityState={identityOn ? identity.listState : undefined}
                            identityNotice={sheets.identityNotices?.[key]}
                            nameOf={characterNameOf}
                            spellName={spellName}
                            // S3-004b fix pass (B1): locked while an Accept of the guard's suggestion runs for this row.
                            descriptionLocked={sheets.lookSuggestionAccepting?.(row) ?? false}
                          />
                          <SheetHistory
                            row={row}
                            name={nameOf(row)}
                            disabled={generating || sheets.restoring != null}
                            saving={sheets.restoring === key}
                            errorCode={sheets.restoreError?.rowKey === key ? sheets.restoreError.code : null}
                            onRestore={(r, entry) => void sheets.restore(r, entry)}
                          />
                    </>
                  );
                  // One card per place: with its plan, the plan's pictures and list stand in for the sheet and its prompt.
                  const planned = placePlanOn && row.kind === 'background' ? plannedPlace(placePlan, row.id) : null;
                  // A place never drawn starts with its plan, so it is not drawn twice; its own drawing is back if that fails.
                  const planFirst =
                    placePlanOn && row.kind === 'background' && !planned && !row.imageRef && !generating &&
                    placePlan.view?.open.includes(row.id) === true && placePlan.view.plan?.status !== 'failed';
                  return (
                    <article
                      key={key}
                      data-fix-id={`sheet:${row.id}`}
                      data-fix-also={card ? `person:${card.person.record.recordKey}` : undefined}
                      className={cn(
                        'min-w-0 overflow-clip rounded-3xl border border-line bg-surface-raised/40 shadow-card',
                        key !== activeKey && 'hidden'
                      )}
                    >
                      <header className="flex flex-wrap items-start justify-between gap-4 border-b border-line px-6 py-5">
                        <div className="min-w-0 space-y-2">
                          <div className="flex flex-wrap items-center gap-2 text-title-md font-semibold text-ink">
                            <span data-row-id={row.id}>{nameOf(row)}</span>
                            {row.inGlossary === false && (
                              <span
                                className="rounded-full px-2 py-0.5 text-xs font-bold bg-status-draft/15 text-status-draft"
                                title={t('rc3_sheets_not_in_glossary_hint')}
                                data-testid={`row-glossary-flag-${row.id}`}
                              >
                                {t('rc3_sheets_not_in_glossary')}
                              </span>
                            )}
                            {isOutsideScript(row) && (
                              // Spec D7: Draw all and the drawn count leave it out; its own Draw still works.
                              <span
                                className="rounded-full border border-line px-2 py-0.5 text-xs font-bold text-ink-secondary"
                                title={t('rc3_sheets_outside_script_hint')}
                                data-testid={`row-outside-script-${row.id}`}
                              >
                                {t('rc3_sheets_outside_script')}
                              </span>
                            )}
                            {step3On && row.kind === 'character' && !card && !lookOf(row.description).stated && (
                              // Step 3 M0 (S3-004 a): information only; nothing is filled in or drawn because of it.
                              <span
                                className="rounded-full px-2 py-0.5 text-xs font-bold bg-status-draft/15 text-status-draft"
                                title={t('rc3_sheets_no_look_hint')}
                                data-testid={`row-no-look-${row.id}`}
                              >
                                {t('rc3_sheets_no_look')}
                              </span>
                            )}
                            {facts && <GlossaryFactMarks rowId={row.id} facts={facts} />}
                          </div>
                          <StatusPill tone={toneOf(row)}>
                            {statusText(row)}
                          </StatusPill>
                          {facts && !card && <GlossaryKeywords rowId={row.id} keywords={keywordsFor(row, facts)} />}
                          {!row.docId && row.orphans && row.orphans.length > 0 && (
                            // Batch 12: a sheet drawn for an earlier ID of this character or place.
                            <label className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
                              {t('rc3_sheets_use_existing')}
                              <select
                                data-testid={`row-orphans-${row.id}`}
                                className="h-8 rounded-lg border border-line-strong bg-surface-raised px-2 text-xs text-ink [color-scheme:dark]"
                                defaultValue=""
                                onChange={(e) => {
                                  if (e.target.value) void sheets.linkOrphan(row, e.target.value);
                                }}
                              >
                                <option value="">{t('rc3_sheets_use_existing_none')}</option>
                                {(() => {
                                  // Step 3 raw-ID follow-up (C1): each old sheet by a readable name, never its ID. The
                                  // option's value (the sheet's document) and what a choice writes are unchanged.
                                  const orphanNames = step3IdNames(row.orphans.map((o) => o.key), glossary, t, row.kind);
                                  return row.orphans.map((o, i) => (
                                    <option key={o.docId} value={o.docId}>
                                      {orphanNames[i]}
                                    </option>
                                  ));
                                })()}
                              </select>
                            </label>
                          )}
                          {/* Step 3 raw-ID follow-up (Q3): the script's ID for support and glossary work, folded. */}
                          <details className="text-xs text-ink-subtle" data-testid={`row-technical-${row.id}`}>
                            <summary className="inline-flex min-h-6 cursor-pointer items-center rounded outline-none hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/60">
                              {t('rc3_sheets_technical')}
                            </summary>
                            <code className="mt-1 block break-words font-mono text-xs leading-relaxed">
                              {interpolate(t('rc3_sheets_script_id'), { id: row.id })}
                            </code>
                          </details>
                        </div>
                        {/* #1071: one group, so the header's space-between keeps Draw new next to Redraw. */}
                        <div className="flex shrink-0 flex-wrap items-center gap-2">
                          {drawing?.edit && (
                            // #1071 (S8): the main button edits the current picture; this one draws from scratch.
                            <UiButton
                              variant="secondary"
                              disabled={!row.docId || generating}
                              onClick={() => void sheets.draw(row, identityOn ? identity.forDraw : undefined, { fresh: true })}
                            >
                              {t('rc3_sheets_draw_new')}
                            </UiButton>
                          )}
                          {!planned && !planFirst && <Button
                            className="gap-2"
                            disabled={!row.docId || generating || locked || comicStyle.busy || (row.kind !== 'item' && comicPanels.status === 'loading')}
                            title={locked ? t('rc3_card_draw_locked') : undefined}
                            onClick={() => void sheets.draw(row, identityOn ? identity.forDraw : undefined)}
                          >
                            {generating && <Loader2 className="h-4 w-4 animate-spin" />}
                            {generating ? t('rc3_sheets_drawing') : t(drawActionKey(row))}
                          </Button>}
                        </div>
                      </header>
                      {(() => {
                        const item = itemOf(row);
                        if (!item) return null;
                        const waits = item.waiting.length > 0;
                        const here = step3Records.failure?.target === item.recordKey;
                        return (
                          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-6 py-3" data-testid={`item-approval-${row.id}`}>
                            <p className="min-w-0 flex-1 text-small text-ink-muted">
                              {t(!waits ? 'rc3_item_approved_hint' : row.imageRef ? 'rc3_item_approve_hint' : 'rc3_item_approve_after')}
                            </p>
                            {!waits ? (
                              <StatusPill tone="ready">{t('rc3_pplan_approved')}</StatusPill>
                            ) : row.imageRef && recordList?.available.approve ? (
                              <Button
                                size="sm"
                                className="gap-2"
                                disabled={generating || step3Records.busy !== null}
                                onClick={() => void step3Records.approve(item, item.waiting)}
                              >
                                {step3Records.busy === item.recordKey && <Loader2 className="h-4 w-4 animate-spin" />}
                                {t('rc3_item_approve')}
                              </Button>
                            ) : null}
                            {here && <p role="alert" className="basis-full text-xs text-status-failed">{t('rc3_pplan_fail')}</p>}
                          </div>
                        );
                      })()}
                      {row.imageRef && up.direction && (() => {
                        // #1027 S16: what a redraw would send back to be drawn or rendered again.
                        const impact = rc3RedrawImpact(row.docId, up.direction.assetSources, up.frames, clips);
                        if (impact.frames === 0 && impact.clips === 0) return null;
                        return (
                          <p className="border-b border-line px-6 py-2 text-xs text-status-draft" data-testid={`redraw-impact-${row.id}`}>
                            {interpolate(t('rc3_sheets_redraw_impact'), { frames: impact.frames, clips: impact.clips })}
                          </p>
                        );
                      })()}

                      {!planned && !planFirst && <div className={cn('grid gap-6 p-6', card ? 'xl:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]' : 'xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]')}>
                        {/* The sheet and its earlier versions */}
                        <div className="min-w-0">
                          <div className="relative flex aspect-[16/9] w-full items-center justify-center overflow-hidden rounded-2xl border border-line bg-black/60">
                            {generating ? (
                              <div className="flex flex-col items-center gap-2 text-ink-subtle">
                                <Loader2 className="h-10 w-10 animate-spin text-brand-strong" />
                                <span className="text-sm">{t('rc3_sheets_drawing')}</span>
                              </div>
                            ) : row.imageRef ? (
                              // eslint-disable-next-line @next/next/no-img-element
                              <img src={row.imageRef} alt={nameOf(row)} className="block h-full w-full object-contain" />
                            ) : (
                              <ImageIcon className="h-10 w-10 text-ink-subtle" strokeWidth={1} />
                            )}
                          </div>
                          {!generating && <div className="mt-2"><DrawnWith model={row.currentDraw?.imageModel} /></div>}
                          {!generating && drawnFromRecordVersion(row.currentDraw) !== null && (
                            // C-12 review C12-R-M4: drawn from the approved record, so no card line to compare with.
                            <p className="mt-2 text-xs text-ink-muted" data-testid={`sheet-current-record-${row.id}`}>
                              {interpolate(t('rc3_sheets_history_from_record'), {
                                version: String(drawnFromRecordVersion(row.currentDraw)),
                              })}
                            </p>
                          )}
                          {!generating && step3Effects.pins && (() => {
                            // CC-14: drawn from an approved version older than the one approved now (with picture pins
                            // on, a draw and a pin need the look as approved now).
                            const now = newerApprovedVersion(recordList?.records ?? [], row.currentDraw?.fromRecord?.source);
                            return now === null ? null : (
                              <p className="mt-1 text-xs text-status-draft" data-testid={`sheet-current-record-older-${row.id}`}>
                                {interpolate(t('rc3_s3fx_sheet_older_version'), {
                                  version: String(drawnFromRecordVersion(row.currentDraw)),
                                  now: String(now),
                                })}
                              </p>
                            );
                          })()}
                          {!generating && row.kind === 'character' && row.docId && (() => {
                            // The picture shows another version of this person than the episode uses (long hair, not cut).
                            const other = sheetOfOtherVersion(recordList?.records ?? [], step3Cast, row.docId, row.currentDraw?.fromRecord?.source);
                            return other === null ? null : (
                              <p className="mt-1 text-xs text-status-draft" data-testid={`sheet-current-version-${row.id}`}>
                                {other.drawn
                                  ? interpolate(t('rc3_s3_sheet_other_version'), { drawn: textIn(other.drawn.label, language), used: textIn(other.used.label, language) })
                                  : interpolate(t('rc3_s3_sheet_version_not_drawn'), { used: textIn(other.used.label, language) })}
                              </p>
                            );
                          })()}
                          {!generating && drawnFromOlderText(row.currentDraw, row.description) && (
                            <p className="mt-2 text-xs text-status-draft" data-testid={`sheet-current-older-${row.id}`}>
                              {t('rc3_sheets_history_current_older_text')}
                            </p>
                          )}
                          {card && (
                            <div className="mt-4 space-y-4">
                              {problems}
                              {ownVoice ?? voice}
                            </div>
                          )}
                        </div>

                        {card ? (
                          <CharacterCard
                            card={card}
                            cards={flow.cards}
                            records={step3Records}
                            projectId={step.projectId ?? ''}
                            versions={outfitStatesOn}
                            pins={picturePinsOn ? picturePins : undefined}
                            pictureOf={picturePinsOn ? pictureOfCard : undefined}
                            notes={alike.get(card.person.record.recordKey)}
                            hiddenFace={hiddenFaceOf(row.id, card.done)}
                            onApproved={flow.approved}
                          />
                        ) : (
                          // What the next draw uses
                          <div className="flex min-w-0 flex-col gap-3">
                            {voice}
                            {problems}
                            {guardNote}
                            {styleHint}
                            {promptTools}
                          </div>
                        )}
                      </div>}
                      {card && (
                        // The written prompt, earlier drawings and reference links: there for who wants them, never a second card.
                        <div className="border-t border-line px-6 py-5">
                          <Disclosure variant="inline" title={t('rc3_card_picture_details')} icon={ImageIcon}>
                            <div className="space-y-4 px-3.5 py-3">
                              {ownVoice && voice}
                              {promptTools}
                              {identityTools}
                            </div>
                          </Disclosure>
                        </div>
                      )}

                      {placePlanOn && row.kind === 'background' && (
                        // Owner, 2026-12-19: what is in this place and what its doors open onto, worked out from the script.
                        <div className={cn('px-6 py-5 empty:hidden', !planned && !planFirst && 'border-t border-line')}>
                          <PlacePlanCard
                            place={row.id}
                            plan={placePlan}
                            before={row.imageRef}
                            switchModel={switchModel}
                          />
                        </div>
                      )}
                      {row.kind === 'background' && !(planned && planned.opensOnto.length > 0) && sheets.rows.filter((other) => other.kind === 'background').length > 1 && (
                        <div className="border-t border-line px-6 py-5">
                          <ConnectedPlaces
                            row={row}
                            connected={connectedPlacesOf(row, sheets.rows)}
                            others={sheets.rows.filter((other) => other.kind === 'background')}
                            nameOf={nameOf}
                            onChange={(ids) => sheets.saveConnections(row, ids)}
                            disabled={generating || !row.docId}
                          />
                        </div>
                      )}
                      {/* Identity and place tools, full width under the sheet */}
                      {((!card && (identityTools || ownVoice)) ||
                        (!config?.roomRecords && !placePlanOn && row.kind === 'background' && row.docId && step.projectId)) && (
                        <div className="space-y-4 border-t border-line px-6 py-5">
                          {!card && ownVoice}
                          {!card && identityTools}
                          {!config?.roomRecords && !placePlanOn && row.kind === 'background' && row.docId && row.imageRef && step.projectId && (
                            // Intent rc3-one-background-for-every-zone: views for other zones of this place.
                            <BackgroundViewsPanel projectId={step.projectId} backgroundId={row.docId} />
                          )}
                          {!config?.roomRecords && !placePlanOn && config?.placeSets && row.kind === 'background' && row.docId && row.imageRef && step.projectId && (
                            // Audit P1.4: the place as a set: record, plate walls, people checks.
                            <PlaceSetPanel projectId={step.projectId} backgroundId={row.docId} />
                          )}
                          {!config?.roomRecords && !placePlanOn && row.kind === 'background' && row.docId && step.projectId && (
                            // RC4 E2-3: the owner's review of the Bible room this sheet is bound to (hidden when off or unbound).
                            <RoomReviewPanel projectId={step.projectId} backgroundId={row.docId} />
                          )}
                        </div>
                      )}
                    </article>
                  );
                })}
                {config?.roomRecords && !placePlanOn && activeKind === 'background' && step.projectId && (
                  // S3-302: the project's room page, once, in place of each background's three room panels.
                  <RoomRecordPage runId={up.run?.id ?? null} projectId={step.projectId} />
                )}
              </div>
            </div>
            {cardsTab && recordList !== null && recordList.records.length > 0 && (
              <Step3CharacterRecords
                records={step3Records}
                onCards={carded}
                pins={picturePinsOn ? picturePins : undefined}
                pictureOf={picturePinsOn ? pictureOfCard : undefined}
                effects={step3Effects}
                impact={step3Impact}
                direction={step3Direction}
                outfits={outfitStatesOn}
              />
            )}
            {activeKind === 'character' && step.projectId && (
              // VC P-3: what belongs to the whole series. Owner, 2026-12-19: no tab of its own, each character's voice is on its card.
              <div data-fix-id="voices" tabIndex={-1} className="rounded-3xl outline-none">
                <Disclosure title={t('rc3_card_more_voices')} icon={Volume2} open={moreVoices} onOpenChange={setMoreVoices} bodyClassName="p-5">
                  <VoiceSettings
                    projectId={step.projectId}
                    seriesId={step.seriesId ?? null}
                    approver={step.approver}
                    profiles={voiceBibleOn ? voiceProfiles : undefined}
                    hidden={onCards}
                    runId={up.run?.id ?? null}
                  />
                </Disclosure>
              </div>
            )}
            </div>
          )}
        </>
      )}
      {!up.run && step.projectId && (
        // VS-7: voices are set in this step. VC P-3: without an approved run there are no cards, so
        // every profile stays in the series section.
        <VoiceSettings
          projectId={step.projectId}
          seriesId={step.seriesId ?? null}
          approver={step.approver}
          profiles={voiceBibleOn ? voiceProfiles : undefined}
        />
      )}
    </div>
  );
}
