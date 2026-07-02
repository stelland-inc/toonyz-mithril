import {
  collection,
  doc,
  getDoc,
  getDocs,
  setDoc,
  Timestamp,
  writeBatch,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import {
  CharacterMasterImportDataset,
  EpisodeOverrideDocument,
  MasterCharacterDocument,
  SeriesDocument,
  UpsertEpisodeOverrideInput,
  UpsertMasterCharacterInput,
  UpsertSeriesInput,
} from './types';

const WRITE_BATCH_LIMIT = 450;

const getSeriesRef = (seriesId: string) =>
  doc(db, 'series', seriesId);

const getCharactersCollection = (seriesId: string) =>
  collection(db, 'characterMasters', seriesId, 'characters');

const getCharacterRef = (seriesId: string, characterId: string) =>
  doc(db, 'characterMasters', seriesId, 'characters', characterId);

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
 * Create or update series/IP metadata. seriesId is user-assigned.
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
 * Bulk-load a normalized initial master dataset from the user's character bible.
 * The app does not parse spreadsheets here; callers convert XLSX/CSV into this
 * dataset shape before calling the service.
 */
export async function importMasterDataset(
  seriesId: string,
  dataset: CharacterMasterImportDataset
): Promise<void> {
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
}
