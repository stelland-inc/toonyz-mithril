/** Audit P2.5: sheets other episodes of the series drew, offered for reuse (client side). */

export interface Rc3SeriesSheetOffer {
  entityId: string;
  entityKey: string;
  kind: "character" | "item" | "place";
  fromProjectId: string;
  fromEpisode: number | null;
  fromIds: string[];
  docId: string;
  imageRef: string;
  approved: boolean;
  /** Audit P3.2: "canon" when the sheet is the series master's identity sheet, not an episode's. */
  source?: "canon";
}

/** A character's sheet at another age in the series: never offered for reuse, only a face reference for a draw. */
export interface Rc3SeriesSheetReference {
  entityId: string;
  fromProjectId: string;
  fromEpisode: number | null;
  fromId: string;
  docId: string;
  imageRef: string;
  approved: boolean;
}

export interface Rc3SeriesAssets {
  seriesId: string | null;
  offers: Rc3SeriesSheetOffer[];
  /** Nearest episode first. Absent from a backend that predates it. */
  references?: Rc3SeriesSheetReference[];
  join: { ids: number; recurring: number; recurringWithSheet: number } | null;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/rc3-series-assets${path}`, init);
  const data = (await response.json().catch(() => ({}))) as T & { error?: string; code?: string };
  if (!response.ok) {
    const error = new Error(data?.error || "Request failed") as Error & { code?: string };
    error.code = data?.code;
    throw error;
  }
  return data;
}

export function fetchRc3SeriesAssets(projectId: string): Promise<Rc3SeriesAssets> {
  return call<Rc3SeriesAssets>(`?${new URLSearchParams({ projectId })}`);
}

export function applyRc3SeriesSheet(projectId: string, offer: Rc3SeriesSheetOffer): Promise<unknown> {
  return call("/use", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      projectId,
      entityId: offer.entityId,
      fromProjectId: offer.fromProjectId,
      docId: offer.docId,
    }),
  });
}

/** The sheet rows' kind for an offer (a place is a background row). */
export function offerRowKind(offer: Rc3SeriesSheetOffer): "character" | "item" | "background" {
  return offer.kind === "place" ? "background" : offer.kind;
}
