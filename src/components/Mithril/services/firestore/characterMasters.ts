import {
  arrayUnion,
  collection,
  doc,
  getDoc,
  getDocs,
  query,
  runTransaction,
  setDoc,
  Timestamp,
  where,
  writeBatch,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import type { ProjectType } from '../../config/projectTypes';
import type { UserContext } from './projects';
import {
  CharacterMasterImportDataset,
  CreateSeriesInput,
  EpisodeOverrideDocument,
  EpisodeOverrideAttribute,
  MasterCharacterAttribute,
  MasterCharacterDocument,
  SeriesDocument,
  UpsertEpisodeOverrideInput,
  UpsertMasterCharacterInput,
  UpsertSeriesInput,
} from './types';
import type { CharacterLabelingProposal as CharacterLabelingJobProposal } from './jobQueue';

const WRITE_BATCH_LIMIT = 450;

// #841 — a UUID (crypto.randomUUID() doc id) never appears in prompt text,
// so it can never satisfy a canonicalIds match. Reject one at the write site
// so a future regression fails loudly instead of silently no-op-ing.
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const getSeriesRef = (seriesId: string) =>
  doc(db, 'series', seriesId);

const getCharactersCollection = (seriesId: string) =>
  collection(db, 'characterMasters', seriesId, 'characters');

const getCharacterRef = (seriesId: string, characterId: string) =>
  doc(db, 'characterMasters', seriesId, 'characters', characterId);

const getCharacterEpisodeOverridesCollection = (seriesId: string, characterId: string) =>
  collection(db, 'characterMasters', seriesId, 'characters', characterId, 'episodeOverrides');

const getEpisodeOverrideRef = (
  seriesId: string,
  characterId: string,
  projectId: string
) =>
  doc(
    db,
    'characterMasters',
    seriesId,
    'characters',
    characterId,
    'episodeOverrides',
    projectId
  );

function stripUndefinedDeep<T>(value: T): T {
  if (value === undefined || value === null) {
    return value;
  }

  if (value instanceof Timestamp || value instanceof Date) {
    return value;
  }

  if (Array.isArray(value)) {
    return value.map((item) => stripUndefinedDeep(item)) as T;
  }

  if (typeof value !== 'object') {
    return value;
  }

  const cleaned: Record<string, unknown> = {};
  for (const [key, nestedValue] of Object.entries(value as Record<string, unknown>)) {
    if (nestedValue !== undefined) {
      cleaned[key] = stripUndefinedDeep(nestedValue);
    }
  }

  return cleaned as T;
}

async function commitBatchIfNeeded(
  batchState: { batch: ReturnType<typeof writeBatch>; writes: number },
  force = false
): Promise<void> {
  if (batchState.writes === 0) {
    return;
  }

  if (!force && batchState.writes < WRITE_BATCH_LIMIT) {
    return;
  }

  await batchState.batch.commit();
  batchState.batch = writeBatch(db);
  batchState.writes = 0;
}

/**
 * Get series/IP metadata.
 */
export async function getSeries(seriesId: string): Promise<SeriesDocument | null> {
  const docSnap = await getDoc(getSeriesRef(seriesId));

  if (!docSnap.exists()) {
    return null;
  }

  return {
    id: docSnap.id,
    ...docSnap.data(),
  } as SeriesDocument;
}

/**
 * List all registered series/IPs, for populating a series picker (#561).
 */
export async function listSeries(): Promise<SeriesDocument[]> {
  const snapshot = await getDocs(collection(db, 'series'));

  return snapshot.docs
    .map((docSnap) => ({
      id: docSnap.id,
      ...docSnap.data(),
    }) as SeriesDocument)
    .sort((a, b) => a.name.localeCompare(b.name));
}

/**
 * Name key for the duplicate check (#986): trim, NFC, lowercase, collapse
 * whitespace runs. "  Solo  Leveling " and "solo leveling" are one name.
 */
export function normalizeSeriesName(name: string): string {
  return name.trim().normalize('NFC').toLowerCase().replace(/\s+/g, ' ');
}

/**
 * List the series a user may pick for a project of `projectType` (#986).
 * Exact type match; own series only unless admin. Legacy docs with no
 * `projectType` are never listed.
 */
export async function listSeriesFor(params: {
  projectType: ProjectType;
  user: UserContext;
}): Promise<SeriesDocument[]> {
  const { projectType, user } = params;
  const all = await listSeries();

  return all.filter(
    (series) =>
      series.projectType === projectType &&
      (user.role === 'admin' || series.ownerId === user.id)
  );
}

export type CreateSeriesResult =
  | { created: true; series: SeriesDocument }
  | { created: false; existing: SeriesDocument };

/**
 * Create a series with a generated ID (#986). The name is not part of the ID,
 * so two names can never merge. If the same owner already has a series of this
 * type with the same normalized name, nothing is written and the existing doc
 * is returned so the caller can offer it instead.
 */
export async function createSeries(input: CreateSeriesInput): Promise<CreateSeriesResult> {
  const name = input.name.trim();
  if (!name) {
    throw new Error('Series name is required');
  }

  const mine = await getDocs(
    query(
      collection(db, 'series'),
      where('ownerId', '==', input.ownerId),
      where('projectType', '==', input.projectType)
    )
  );
  const key = normalizeSeriesName(name);
  const duplicate = mine.docs.find(
    (docSnap) => normalizeSeriesName(String(docSnap.data().name ?? '')) === key
  );
  if (duplicate) {
    return {
      created: false,
      existing: { id: duplicate.id, ...duplicate.data() } as SeriesDocument,
    };
  }

  const ref = doc(collection(db, 'series'));
  const now = Timestamp.now();
  const data = stripUndefinedDeep({
    id: ref.id,
    name,
    ipCode: input.ipCode,
    projectType: input.projectType,
    ownerId: input.ownerId,
    createdAt: now,
    updatedAt: now,
  });
  await setDoc(ref, data);

  return { created: true, series: data as SeriesDocument };
}

/**
 * Create or update series/IP metadata. seriesId is user-assigned.
 * For scripts and the character-master tools; the picker uses `createSeries`.
 */
export async function upsertSeries(
  seriesId: string,
  input: UpsertSeriesInput
): Promise<void> {
  const now = Timestamp.now();
  const existing = await getDoc(getSeriesRef(seriesId));

  await setDoc(
    getSeriesRef(seriesId),
    stripUndefinedDeep({
      id: seriesId,
      name: input.name,
      ipCode: input.ipCode,
      ...(existing.exists() ? {} : { createdAt: now }),
      updatedAt: now,
    }),
    { merge: true }
  );
}

/**
 * Get all master characters for a series.
 */
export async function getMasterCharacters(seriesId: string): Promise<MasterCharacterDocument[]> {
  const snapshot = await getDocs(getCharactersCollection(seriesId));

  return snapshot.docs.map((docSnap) => ({
    id: docSnap.id,
    ...docSnap.data(),
  })) as MasterCharacterDocument[];
}

/**
 * Get a single master character.
 */
export async function getMasterCharacter(
  seriesId: string,
  characterId: string
): Promise<MasterCharacterDocument | null> {
  const docSnap = await getDoc(getCharacterRef(seriesId, characterId));

  if (!docSnap.exists()) {
    return null;
  }

  return {
    id: docSnap.id,
    ...docSnap.data(),
  } as MasterCharacterDocument;
}

/**
 * Create or update a master character. This is series-scoped and does not affect
 * existing project-scoped characterSheet data.
 */
export async function upsertMasterCharacter(
  seriesId: string,
  input: UpsertMasterCharacterInput
): Promise<void> {
  const now = Timestamp.now();
  const docRef = getCharacterRef(seriesId, input.id);
  const existing = await getDoc(docRef);

  await setDoc(
    docRef,
    stripUndefinedDeep({
      ...input,
      ...(existing.exists() ? {} : { importedAt: now }),
      updatedAt: now,
    }),
    { merge: true }
  );
}

/**
 * Get all episode overrides for a project across the series master roster.
 */
export async function getEpisodeOverrides(
  seriesId: string,
  projectId: string
): Promise<EpisodeOverrideDocument[]> {
  const characters = await getMasterCharacters(seriesId);
  const snapshots = await Promise.all(
    characters.map((character) =>
      getDoc(getEpisodeOverrideRef(seriesId, character.id, projectId))
    )
  );

  return snapshots
    .filter((docSnap) => docSnap.exists())
    .map((docSnap) => ({
      id: docSnap.id,
      ...docSnap.data(),
    })) as EpisodeOverrideDocument[];
}

/**
 * Get one episode override document for a character/project pair.
 */
export async function getEpisodeOverride(
  seriesId: string,
  characterId: string,
  projectId: string
): Promise<EpisodeOverrideDocument | null> {
  const docSnap = await getDoc(getEpisodeOverrideRef(seriesId, characterId, projectId));

  if (!docSnap.exists()) {
    return null;
  }

  return {
    id: docSnap.id,
    ...docSnap.data(),
  } as EpisodeOverrideDocument;
}

/**
 * Get every episode-override doc for one character across all projects/episodes
 * in the series (not scoped to a single project). Used by master-promotion
 * detection (CR-4) to see the character's full override history.
 */
export async function getCharacterEpisodeOverrides(
  seriesId: string,
  characterId: string
): Promise<EpisodeOverrideDocument[]> {
  const snapshot = await getDocs(getCharacterEpisodeOverridesCollection(seriesId, characterId));

  return snapshot.docs.map((docSnap) => ({
    id: docSnap.id,
    ...docSnap.data(),
  })) as EpisodeOverrideDocument[];
}

/**
 * Create or update the per-project episode-variable subset for one character.
 */
export async function upsertEpisodeOverride(
  seriesId: string,
  characterId: string,
  projectId: string,
  input: UpsertEpisodeOverrideInput
): Promise<void> {
  const now = Timestamp.now();
  const docRef = getEpisodeOverrideRef(seriesId, characterId, projectId);
  const existing = await getDoc(docRef);

  await setDoc(
    docRef,
    stripUndefinedDeep({
      id: projectId,
      projectId,
      characterId,
      ...input,
      ...(existing.exists() ? {} : { importedAt: now }),
      updatedAt: now,
    }),
    { merge: true }
  );
}

/**
 * A PropDesigner prop's `name` is either a bare glossary token ("C_ELISA")
 * or, once labelling has run, "TOKEN: blurb" ("C_ELISA_PRESENT: A former
 * hero..."). #839 — extract the token portion and validate it looks like one
 * (uppercase letters/digits/underscore/slash only) before treating it as a
 * canonical ID. Returns "" when no token can be derived, e.g. a hand-added
 * prop with a plain display name — callers must write nothing in that case.
 */
const ID_TOKEN_PATTERN = /^[A-Z][A-Z0-9_/]*$/;

export function extractCanonicalIdToken(propName: string): string {
  const trimmed = propName.trim();
  const colonIndex = trimmed.indexOf(':');
  const candidate = colonIndex >= 0 ? trimmed.slice(0, colonIndex).trim() : trimmed;
  return ID_TOKEN_PATTERN.test(candidate) ? candidate : '';
}

/**
 * Human-confirmed link: record a canonical ID token (e.g. an IdConverter
 * variant ID, or a PropDesigner prop's UPPERCASE_ID, via
 * extractCanonicalIdToken) as referring to this master character. Never
 * inferred by fuzzy matching — only called when a user explicitly links a
 * PropDesigner character to a master character.
 */
export async function linkMasterCharacterCanonicalId(
  seriesId: string,
  characterId: string,
  canonicalId: string
): Promise<void> {
  const trimmed = canonicalId.trim();
  if (!trimmed) return;
  if (UUID_PATTERN.test(trimmed)) {
    throw new Error(
      `linkMasterCharacterCanonicalId: refusing to write UUID "${trimmed}" — pass the character's canonical ID token (e.g. via extractCanonicalIdToken(prop.name)), not a document id.`
    );
  }

  await setDoc(
    getCharacterRef(seriesId, characterId),
    { canonicalIds: arrayUnion(trimmed), updatedAt: Timestamp.now() },
    { merge: true }
  );
}

/**
 * Promote a generated identity sheet to the series master, so every project
 * linked to this character anchors on the same sheet instead of re-rolling
 * its own look per episode (#548 spec). Never called automatically — only on
 * an explicit user "Promote to series master" action.
 *
 * #842 — a variant promotes under its own exact canonical ID token, into
 * `variantIdentitySheets[variantToken]`, and never touches `identitySheetRef`
 * (that field stays base-only). A base character keeps writing
 * `identitySheetRef` as before.
 */
export async function promoteSheetToMaster(
  seriesId: string,
  characterId: string,
  { identitySheetRef, prompt, variantToken }: { identitySheetRef: string; prompt?: string; variantToken?: string }
): Promise<void> {
  const data = variantToken
    ? {
        variantIdentitySheets: {
          [variantToken]: stripUndefinedDeep({ ref: identitySheetRef, prompt }),
        },
        updatedAt: Timestamp.now(),
      }
    : {
        identitySheetRef,
        identitySheetPrompt: prompt,
        updatedAt: Timestamp.now(),
      };

  await setDoc(getCharacterRef(seriesId, characterId), stripUndefinedDeep(data), { merge: true });
}

/**
 * Read the series master's identity sheet, if one has been promoted.
 *
 * #842 — pass `variantToken` to look up that variant's own promoted sheet in
 * `variantIdentitySheets` (exact-token match only, no fuzzy fallback). Omit it
 * for a base character's `identitySheetRef`. A variant with no promoted sheet
 * of its own returns null here — callers fall through to anchoring (#838),
 * never to the base's identitySheetRef.
 */
export async function getIdentitySheet(
  seriesId: string,
  characterId: string,
  variantToken?: string
): Promise<{ identitySheetRef: string; identitySheetPrompt?: string } | null> {
  const character = await getMasterCharacter(seriesId, characterId);
  if (!character) return null;

  if (variantToken) {
    const entry = character.variantIdentitySheets?.[variantToken];
    if (!entry?.ref) return null;
    return { identitySheetRef: entry.ref, identitySheetPrompt: entry.prompt };
  }

  if (!character.identitySheetRef) {
    return null;
  }

  return {
    identitySheetRef: character.identitySheetRef,
    identitySheetPrompt: character.identitySheetPrompt ?? undefined,
  };
}

// ============================================================================
// Master-Promotion-on-Repeat (CR-4)
//
// "Progressive Learning" from the improvement plan, reconciled with #443's
// invariant: canonical is never written back automatically. This only
// *detects* a repeated override and surfaces a proposal — committing it is a
// deliberate reviewer click (commitMasterPromotion). No background writer.
// ============================================================================

const DEFAULT_PROMOTION_MIN_EPISODES = 3;

export interface MasterPromotionSupportingEpisode {
  projectId: string;
  episodeLabel: string;
}

export interface MasterPromotionProposal {
  characterId: string;
  characterName: string;
  category: string;
  attributeName: string;
  value: string;
  occurrenceCount: number;
  supportingEpisodes: MasterPromotionSupportingEpisode[];
}

/**
 * Scan every master character's episode-override history for a series and
 * surface attribute values that repeat across >= minEpisodes distinct
 * episodes — a "this stuck, it's probably canonical now" signal (e.g. an
 * aged-up appearance that persists episode after episode). Attributes that
 * already match the master's current fixed value are skipped (nothing to
 * promote). Read-only: does not write anything.
 */
export async function detectMasterPromotionProposals(
  seriesId: string,
  minEpisodes: number = DEFAULT_PROMOTION_MIN_EPISODES
): Promise<MasterPromotionProposal[]> {
  const characters = await getMasterCharacters(seriesId);

  const perCharacterOverrides = await Promise.all(
    characters.map((character) => getCharacterEpisodeOverrides(seriesId, character.id))
  );

  const proposals: MasterPromotionProposal[] = [];

  characters.forEach((character, index) => {
    const overrides = perCharacterOverrides[index];
    const existingFixed = new Map(
      character.fixedAttributes.map((attribute) => [`${attribute.category}:${attribute.attributeName}`, attribute.value])
    );

    const groups = new Map<
      string,
      { category: string; attributeName: string; value: string; episodes: Map<string, MasterPromotionSupportingEpisode> }
    >();

    for (const override of overrides) {
      for (const attribute of override.attributes ?? []) {
        if (!attribute.value) continue;
        const key = `${attribute.category}:${attribute.attributeName}:${attribute.value}`;
        const episodeKey = attribute.episodeLabel || override.projectId;
        if (!groups.has(key)) {
          groups.set(key, {
            category: attribute.category,
            attributeName: attribute.attributeName,
            value: attribute.value,
            episodes: new Map(),
          });
        }
        groups.get(key)!.episodes.set(episodeKey, {
          projectId: override.projectId,
          episodeLabel: attribute.episodeLabel || '',
        });
      }
    }

    for (const group of groups.values()) {
      if (group.episodes.size < minEpisodes) continue;

      const currentMasterValue = existingFixed.get(`${group.category}:${group.attributeName}`);
      if (currentMasterValue === group.value) continue; // already canonical — nothing to promote

      proposals.push({
        characterId: character.id,
        characterName: character.name,
        category: group.category,
        attributeName: group.attributeName,
        value: group.value,
        occurrenceCount: group.episodes.size,
        supportingEpisodes: Array.from(group.episodes.values()),
      });
    }
  });

  return proposals.sort((a, b) => b.occurrenceCount - a.occurrenceCount);
}

/**
 * Commit a master-promotion proposal: write the repeated attribute into the
 * character's canonical fixedAttributes. Only ever called from an explicit
 * reviewer action — declining a proposal leaves the master untouched.
 */
export async function commitMasterPromotion(
  seriesId: string,
  proposal: MasterPromotionProposal
): Promise<void> {
  const existing = await getMasterCharacter(seriesId, proposal.characterId);
  if (!existing) {
    throw new Error(`Cannot promote attribute: master character ${proposal.characterId} not found`);
  }

  const promotedAttribute: MasterCharacterAttribute = {
    category: proposal.category,
    attributeName: proposal.attributeName,
    value: proposal.value,
    evidenceStatus: 'promoted_from_episode_overrides',
    quote: null,
    location: null,
    creativeSupplement: null,
    creativeRationale: null,
    registeredBatch: null,
    status: null,
  };

  await upsertMasterCharacter(seriesId, {
    id: existing.id,
    name: existing.name,
    aliases: existing.aliases,
    canonicalIds: existing.canonicalIds,
    role: existing.role,
    firstAppearance: existing.firstAppearance,
    summary: existing.summary,
    latestBatch: existing.latestBatch,
    referenceImagePath: existing.referenceImagePath,
    fixedAttributes: mergeAttributes(existing.fixedAttributes, [promotedAttribute]),
    items: existing.items,
    relationships: existing.relationships,
    promptAssemblies: existing.promptAssemblies,
  });
}

/**
 * Set (or clear, with an empty string) the series master's shared voice ID, so
 * every project linked to this character can inherit the same TTS voice
 * instead of each episode picking its own. Unlike promoteSheetToMaster this
 * is not a reviewed "promotion" — a voice pick has no evidence to weigh, so
 * it syncs immediately whenever the director sets it on a linked character.
 */
export async function setMasterCharacterVoice(
  seriesId: string,
  characterId: string,
  voiceId: string
): Promise<void> {
  await setDoc(
    getCharacterRef(seriesId, characterId),
    stripUndefinedDeep({ voiceId: voiceId || null, updatedAt: Timestamp.now() }),
    { merge: true }
  );
}

// ============================================================================
// Reference-Image Feedback Loop (CR-6, extends #443 PR6 / #449)
//
// Best-effort consistency booster, not deterministic control (Gemini image
// gen has no real reference-locking). Accumulates successful generated
// images onto the master record so later generations for the same character
// can pull recent, real output as extra grounding alongside the CR-5 `image`
// adapter prompt. Never blocks or fails the caller's own save on error.
// ============================================================================

const MAX_ACCUMULATED_REFERENCES = 12;

export interface RecordCharacterReferenceInput {
  episodeLabel: string;
  batch: string;
  prompt: string;
  referenceImagePath: string;
}

/**
 * Append a successful generated image to a master character's reference
 * history (oldest-first, capped to the most recent MAX_ACCUMULATED_REFERENCES
 * — getMasterReferenceImageUrls in characterPromptAssembly.ts reverses this
 * list to read newest-first). Runs as a transaction since multiple frames
 * for the same character can complete concurrently during a batch run.
 * No-ops silently if the character doesn't exist or has no image — this is
 * an accumulation side-effect, not something callers should fail on.
 */
export async function recordSuccessfulCharacterReference(
  seriesId: string,
  characterId: string,
  input: RecordCharacterReferenceInput
): Promise<void> {
  if (!input.referenceImagePath) return;

  const docRef = getCharacterRef(seriesId, characterId);

  await runTransaction(db, async (transaction) => {
    const snapshot = await transaction.get(docRef);
    if (!snapshot.exists()) return;

    const existing = snapshot.data() as MasterCharacterDocument;
    const promptAssemblies = [
      ...(existing.promptAssemblies ?? []),
      {
        episodeLabel: input.episodeLabel,
        batch: input.batch,
        prompt: input.prompt,
        referenceImagePath: input.referenceImagePath,
      },
    ].slice(-MAX_ACCUMULATED_REFERENCES);

    transaction.update(docRef, { promptAssemblies, updatedAt: Timestamp.now() });
  });
}

export interface ImportMasterDatasetSummary {
  seriesId: string;
  seriesCreated: boolean;
  charactersImported: number;
  episodeOverridesImported: number;
}

/**
 * Bulk-load a normalized initial master dataset from the user's character bible.
 * The app does not parse spreadsheets here; callers convert XLSX/CSV into this
 * dataset shape before calling the service.
 */
export async function importMasterDataset(
  seriesId: string,
  dataset: CharacterMasterImportDataset
): Promise<ImportMasterDatasetSummary> {
  const now = Timestamp.now();

  if (dataset.series) {
    await upsertSeries(seriesId, dataset.series);
  }

  const batchState = {
    batch: writeBatch(db),
    writes: 0,
  };

  for (const character of dataset.characters) {
    batchState.batch.set(
      getCharacterRef(seriesId, character.id),
      stripUndefinedDeep({
        ...character,
        importedAt: character.importedAt ?? now,
        updatedAt: now,
      }),
      { merge: true }
    );
    batchState.writes += 1;
    await commitBatchIfNeeded(batchState);
  }

  for (const override of dataset.episodeOverrides ?? []) {
    batchState.batch.set(
      getEpisodeOverrideRef(seriesId, override.characterId, override.projectId),
      stripUndefinedDeep({
        ...override,
        id: override.projectId,
        importedAt: override.importedAt ?? now,
        updatedAt: now,
      }),
      { merge: true }
    );
    batchState.writes += 1;
    await commitBatchIfNeeded(batchState);
  }

  await commitBatchIfNeeded(batchState, true);

  return {
    seriesId,
    seriesCreated: Boolean(dataset.series),
    charactersImported: dataset.characters.length,
    episodeOverridesImported: dataset.episodeOverrides?.length ?? 0,
  };
}

export type CharacterLabelingConflictPolicy =
  | 'episode_override'
  | 'propose_master_update'
  | 'reject';

export interface CharacterLabelingApprovalDecision {
  proposal: CharacterLabelingJobProposal;
  action?: 'approve' | 'reject';
  resolvedCharacterId?: string;
  conflictPolicy?: CharacterLabelingConflictPolicy;
}

export interface CharacterLabelingApprovalResult {
  approved: number;
  rejected: number;
  skippedAmbiguous: number;
}

/**
 * Apply reviewed character-labeling proposals to the series master and the
 * project-specific episode override docs.
 *
 * Existing master fixed traits are inherited by default. For matched/changed
 * characters, extracted fixed-trait differences are written as episode override
 * attributes unless the reviewer explicitly selects `propose_master_update`.
 */
export async function approveCharacterLabelingProposals(
  seriesId: string,
  projectId: string,
  decisions: CharacterLabelingApprovalDecision[]
): Promise<CharacterLabelingApprovalResult> {
  let approved = 0;
  let rejected = 0;
  let skippedAmbiguous = 0;

  for (const decision of decisions) {
    if (decision.action === 'reject' || decision.conflictPolicy === 'reject') {
      rejected += 1;
      continue;
    }

    const proposal = decision.proposal;
    const status = getProposalStatus(proposal);
    const needsConfirmation = getBooleanProposalField(proposal, 'needs_confirmation', 'needsConfirmation');
    const resolvedCharacterId = decision.resolvedCharacterId || getStringProposalField(
      proposal,
      'matched_character_id',
      'matchedCharacterId'
    );

    if ((status === 'ambiguous' || needsConfirmation) && !resolvedCharacterId) {
      skippedAmbiguous += 1;
      continue;
    }

    const proposedCharacterId = getStringProposalField(
      proposal,
      'proposed_character_id',
      'proposedCharacterId'
    );
    const characterId = resolvedCharacterId || proposedCharacterId;
    if (!characterId) {
      skippedAmbiguous += 1;
      continue;
    }

    const policy = decision.conflictPolicy ?? 'episode_override';
    const existing = await getMasterCharacter(seriesId, characterId);
    const masterPatch = getObjectProposalField(proposal, 'master_patch', 'masterPatch');
    const overridePatch = getObjectProposalField(proposal, 'episode_override_patch', 'episodeOverridePatch');

    const extractedFixedAttributes = normalizeMasterAttributes(
      getArrayField(masterPatch, 'fixed_attributes', 'fixedAttributes')
    );
    const overrideAttributes = normalizeEpisodeAttributes(
      getArrayField(overridePatch, 'attributes', 'attributes'),
      getStringField(overridePatch, 'episode_label', 'episodeLabel') || ''
    );

    if (status === 'new' || policy === 'propose_master_update') {
      await upsertMasterCharacter(
        seriesId,
        buildMasterUpsertInput(characterId, masterPatch, existing, extractedFixedAttributes)
      );
    } else if (!existing) {
      await upsertMasterCharacter(
        seriesId,
        buildMasterUpsertInput(characterId, masterPatch, existing, [])
      );
    }

    const fixedTraitOverrides =
      status !== 'new' && policy === 'episode_override'
        ? extractedFixedAttributes.map((attribute) =>
            masterAttributeToEpisodeAttribute(
              attribute,
              getStringField(overridePatch, 'episode_label', 'episodeLabel') || ''
            )
          )
        : [];

    await upsertEpisodeOverride(seriesId, characterId, projectId, {
      characterName:
        getStringField(overridePatch, 'character_name', 'characterName') ||
        getStringField(masterPatch, 'name', 'name') ||
        existing?.name ||
        characterId,
      attributes: [...overrideAttributes, ...fixedTraitOverrides],
    });

    approved += 1;
  }

  return { approved, rejected, skippedAmbiguous };
}

function buildMasterUpsertInput(
  characterId: string,
  patch: Record<string, unknown>,
  existing: MasterCharacterDocument | null,
  fixedAttributes: MasterCharacterAttribute[]
): UpsertMasterCharacterInput {
  return {
    id: characterId,
    name: getStringField(patch, 'name', 'name') || existing?.name || characterId,
    aliases: getStringArrayField(patch, 'aliases') ?? existing?.aliases ?? [],
    role: getStringField(patch, 'role', 'role') || existing?.role || 'minor',
    firstAppearance: existing?.firstAppearance || '',
    summary: getStringField(patch, 'summary', 'summary') || existing?.summary || '',
    latestBatch: existing?.latestBatch ?? null,
    referenceImagePath: existing?.referenceImagePath ?? null,
    fixedAttributes: mergeAttributes(existing?.fixedAttributes ?? [], fixedAttributes),
    items: existing?.items ?? [],
    relationships: existing?.relationships ?? [],
    promptAssemblies: existing?.promptAssemblies ?? [],
  };
}

function normalizeMasterAttributes(values: unknown[]): MasterCharacterAttribute[] {
  return values
    .filter((value): value is Record<string, unknown> => Boolean(value) && typeof value === 'object')
    .map((value) => ({
      category: getStringField(value, 'category', 'category'),
      attributeName:
        getStringField(value, 'attribute_name', 'attributeName') ||
        getStringField(value, 'category', 'category'),
      value: getStringField(value, 'value', 'value'),
      evidenceStatus: getStringField(value, 'evidence_status', 'evidenceStatus') || 'ai_proposed',
      quote: getNullableStringField(value, 'quote', 'quote'),
      location: getNullableStringField(value, 'location', 'location'),
      creativeSupplement: getNullableStringField(value, 'creative_supplement', 'creativeSupplement'),
      creativeRationale: getNullableStringField(value, 'creative_rationale', 'creativeRationale'),
      registeredBatch: getNullableStringField(value, 'registered_batch', 'registeredBatch'),
      status: getNullableStringField(value, 'status', 'status'),
    }))
    .filter((attribute) => attribute.value);
}

function normalizeEpisodeAttributes(values: unknown[], fallbackEpisodeLabel: string): EpisodeOverrideAttribute[] {
  return values
    .filter((value): value is Record<string, unknown> => Boolean(value) && typeof value === 'object')
    .map((value) => ({
      episodeLabel: getStringField(value, 'episode_label', 'episodeLabel') || fallbackEpisodeLabel,
      batch: getStringField(value, 'batch', 'batch'),
      category: getStringField(value, 'category', 'category'),
      attributeName:
        getStringField(value, 'attribute_name', 'attributeName') ||
        getStringField(value, 'category', 'category'),
      value: getStringField(value, 'value', 'value'),
      evidenceStatus: getStringField(value, 'evidence_status', 'evidenceStatus') || 'ai_proposed',
      quote: getNullableStringField(value, 'quote', 'quote'),
      creativeSupplement: getNullableStringField(value, 'creative_supplement', 'creativeSupplement'),
      creativeRationale: getNullableStringField(value, 'creative_rationale', 'creativeRationale'),
    }))
    .filter((attribute) => attribute.value);
}

function masterAttributeToEpisodeAttribute(
  attribute: MasterCharacterAttribute,
  episodeLabel: string
): EpisodeOverrideAttribute {
  return {
    episodeLabel,
    batch: attribute.registeredBatch || '',
    category: attribute.category,
    attributeName: attribute.attributeName,
    value: attribute.value,
    evidenceStatus: 'ai_proposed_episode_override',
    quote: attribute.quote,
    creativeSupplement: attribute.creativeSupplement,
    creativeRationale: attribute.creativeRationale,
  };
}

function mergeAttributes(
  existing: MasterCharacterAttribute[],
  incoming: MasterCharacterAttribute[]
): MasterCharacterAttribute[] {
  const byKey = new Map<string, MasterCharacterAttribute>();
  for (const attribute of existing) {
    byKey.set(`${attribute.category}:${attribute.attributeName}`, attribute);
  }
  for (const attribute of incoming) {
    byKey.set(`${attribute.category}:${attribute.attributeName}`, attribute);
  }
  return Array.from(byKey.values());
}

function getProposalStatus(proposal: CharacterLabelingJobProposal): string {
  return proposal.match_status || proposal.matchStatus || 'new';
}

function getStringProposalField(
  proposal: CharacterLabelingJobProposal,
  snakeKey: keyof CharacterLabelingJobProposal,
  camelKey: keyof CharacterLabelingJobProposal
): string {
  const value = proposal[snakeKey] ?? proposal[camelKey];
  return typeof value === 'string' ? value : '';
}

function getBooleanProposalField(
  proposal: CharacterLabelingJobProposal,
  snakeKey: keyof CharacterLabelingJobProposal,
  camelKey: keyof CharacterLabelingJobProposal
): boolean {
  return Boolean(proposal[snakeKey] ?? proposal[camelKey]);
}

function getObjectProposalField(
  proposal: CharacterLabelingJobProposal,
  snakeKey: keyof CharacterLabelingJobProposal,
  camelKey: keyof CharacterLabelingJobProposal
): Record<string, unknown> {
  const value = proposal[snakeKey] ?? proposal[camelKey];
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

function getArrayField(
  value: Record<string, unknown>,
  snakeKey: string,
  camelKey: string
): unknown[] {
  const nested = value[snakeKey] ?? value[camelKey];
  return Array.isArray(nested) ? nested : [];
}

function getStringArrayField(value: Record<string, unknown>, key: string): string[] | null {
  const nested = value[key];
  if (!Array.isArray(nested)) return null;
  return nested.filter((item): item is string => typeof item === 'string');
}

function getStringField(value: Record<string, unknown>, snakeKey: string, camelKey: string): string {
  const nested = value[snakeKey] ?? value[camelKey];
  return typeof nested === 'string' ? nested : '';
}

function getNullableStringField(value: Record<string, unknown>, snakeKey: string, camelKey: string): string | null {
  const nested = value[snakeKey] ?? value[camelKey];
  return typeof nested === 'string' && nested ? nested : null;
}
