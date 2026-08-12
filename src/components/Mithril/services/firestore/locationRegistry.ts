import { doc, getDoc } from 'firebase/firestore';
import { db } from '@/lib/firestore';

/**
 * Series-scoped background-location number registry (#769 B1-a), read from
 * `series/{seriesId}/locationRegistry/map`. The backend
 * (`LocationRegistryService`) owns writes — the frontend only ever reads it,
 * to invert a storyboard's numeric location ("N" in a clip's "N-M"
 * backgroundId) back into the L_ slug that earned that number, so
 * `matchedLocationId` can be populated on the dominant BgSheet creation path
 * (#770 B5-a).
 */
export interface LocationRegistryDocument {
  slugs: Record<string, number>;
  aliases?: Record<string, string>;
  rawVariants?: Record<string, string[]>;
  nextNumber: number;
}

const getLocationRegistryRef = (seriesId: string) =>
  doc(db, 'series', seriesId, 'locationRegistry', 'map');

/**
 * Read the registry doc for a series, or null if the series has never
 * allocated a location number (no storyboard job has run since #769 shipped).
 */
export async function getLocationRegistry(
  seriesId: string
): Promise<LocationRegistryDocument | null> {
  if (!seriesId) return null;
  const docSnap = await getDoc(getLocationRegistryRef(seriesId));
  if (!docSnap.exists()) return null;
  return docSnap.data() as LocationRegistryDocument;
}

/**
 * Invert the registry's slug -> number map to resolve a background's
 * `locationNumber` (the leading "N" of a clip's "N-M" backgroundId) back to
 * an L_ glossary id. Prefers a raw variant that already looks like a
 * glossary id (starts with "L_"); falls back to synthesizing one from the
 * normalized slug so the field always reads like the glossary format
 * `matchedLocationId` documents.
 *
 * Returns null when the number predates the registry or was never a slug
 * (e.g. numeric-only jobs) — the caller must flag this, not guess (#770 B5-d).
 */
export function resolveLocationSlug(
  registry: LocationRegistryDocument | null,
  locationNumber: string | undefined
): string | null {
  if (!registry || !locationNumber) return null;
  const num = Number(locationNumber);
  if (!Number.isFinite(num)) return null;

  const slug = Object.entries(registry.slugs || {}).find(([, n]) => n === num)?.[0];
  if (!slug) return null;

  const variants = registry.rawVariants?.[slug] || [];
  const glossaryLike = variants.find((v) => v.toUpperCase().startsWith('L_'));
  return glossaryLike || `L_${slug}`;
}
