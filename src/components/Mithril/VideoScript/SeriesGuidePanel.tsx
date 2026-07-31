"use client";

import { useCallback, useEffect, useState } from "react";
import { Compass, Loader2, Pencil, RefreshCw, X } from "lucide-react";
import type { SeriesVideoGuide } from "../services/firestore/types";

/**
 * Series Video Guide section of the Video Script view (#702/#703, spec §3.5, A.4).
 *
 * Renders at the TOP of the view, above the scenes it governs — reading down the
 * page goes from "how this series is directed" to "how this scene is cut", which
 * is the inheritance model made visible.
 *
 * Deliberately NOT a review gate (A.4): the guide is already frozen when this
 * renders. An earlier draft proposed human sign-off before freeze and was
 * rejected — it fights the hands-off direction of IdConverter, and non-expert
 * users cannot meaningfully review camera-personality prose, so a gate everyone
 * clicks through is friction plus a false claim of approval. Visibility is the
 * protection: a bad guide is discoverable and correctable here.
 *
 * Missing guide renders nothing at all (§3.5: "Missing guide -> omit the section
 * entirely"). That is the DEFAULT state while SERIES_VIDEO_GUIDE_ENABLED is OFF,
 * not an error or an empty-state placeholder.
 */

interface SeriesGuidePanelProps {
  seriesId: string | undefined;
  projectId: string | null;
}

type EditableGuide = {
  seriesTitle: string;
  genre: string;
  directingPhilosophy: string;
  worldTone: string;
  recurringVisualMotifs: string;
  prohibitions: string;
};

// Lists edit as one line per entry — a textarea beats N inputs plus add/remove
// buttons for what is nearly always 3-8 short phrases.
function toEditable(guide: SeriesVideoGuide): EditableGuide {
  return {
    seriesTitle: guide.seriesTitle ?? "",
    genre: guide.genre ?? "",
    directingPhilosophy: guide.directingPhilosophy ?? "",
    worldTone: guide.worldTone ?? "",
    recurringVisualMotifs: (guide.recurringVisualMotifs ?? []).join("\n"),
    prohibitions: (guide.prohibitions ?? []).join("\n"),
  };
}

function splitLines(value: string): string[] {
  return value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

export default function SeriesGuidePanel({ seriesId, projectId }: SeriesGuidePanelProps) {
  const [guide, setGuide] = useState<SeriesVideoGuide | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<"save" | "regenerate" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isEditing, setIsEditing] = useState(false);
  const [draft, setDraft] = useState<EditableGuide | null>(null);

  const loadGuide = useCallback(async () => {
    if (!seriesId) {
      setGuide(null);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`/api/series-video-guide/${encodeURIComponent(seriesId)}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to load series video guide");
      setGuide(data.guide ?? null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load series video guide");
    } finally {
      setLoading(false);
    }
  }, [seriesId]);

  useEffect(() => {
    void loadGuide();
  }, [loadGuide]);

  const startEditing = () => {
    if (!guide) return;
    setDraft(toEditable(guide));
    setIsEditing(true);
    setError(null);
  };

  const cancelEditing = () => {
    setIsEditing(false);
    setDraft(null);
  };

  const handleSave = async () => {
    if (!seriesId || !draft) return;
    setBusy("save");
    setError(null);
    try {
      const res = await fetch("/api/series-video-guide/update", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          seriesId,
          seriesTitle: draft.seriesTitle,
          genre: draft.genre,
          directingPhilosophy: draft.directingPhilosophy,
          worldTone: draft.worldTone,
          recurringVisualMotifs: splitLines(draft.recurringVisualMotifs),
          prohibitions: splitLines(draft.prohibitions),
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to save series video guide");
      setGuide(data.guide);
      setIsEditing(false);
      setDraft(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save series video guide");
    } finally {
      setBusy(null);
    }
  };

  const handleRegenerate = async () => {
    if (!seriesId || !projectId) return;
    setBusy("regenerate");
    setError(null);
    try {
      const res = await fetch("/api/series-video-guide/regenerate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ seriesId, projectId, genreHint: guide?.genre }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to regenerate series video guide");
      setGuide(data.guide);
      setIsEditing(false);
      setDraft(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to regenerate series video guide");
    } finally {
      setBusy(null);
    }
  };

  // No series, or no guide for it: omit the section entirely (§3.5). A one-off
  // project and a series whose guide has never been generated look the same here,
  // and both are normal.
  if (!seriesId) return null;
  if (!guide && !loading && !error) return null;

  const motifs = guide?.recurringVisualMotifs ?? [];
  const prohibitions = guide?.prohibitions ?? [];
  const characterNotes = Object.entries(guide?.characterDirectingNotes ?? {});

  return (
    <section className="rounded-xl border border-purple-200 bg-purple-50/40 shadow-sm dark:border-purple-900/60 dark:bg-purple-950/20">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-purple-100 px-4 py-3 dark:border-purple-900/50">
        <div className="flex items-center gap-2">
          <Compass className="h-4 w-4 text-purple-500" />
          <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
            Series Video Guide
          </h3>
          {guide && (
            <span className="rounded-full bg-purple-100 px-2 py-0.5 text-[11px] font-medium text-purple-700 dark:bg-purple-900/60 dark:text-purple-300">
              v{guide.version}
            </span>
          )}
          {/* A.4: the edit affordance should be more prominent than an ordinary
              field, because this shapes every episode — hence the explicit label. */}
          <span className="text-[11px] text-purple-700/80 dark:text-purple-300/80">
            affects all episodes in this series
          </span>
        </div>

        {guide && !isEditing && (
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={startEditing}
              className="flex items-center gap-1 rounded px-2 py-1 text-xs font-medium text-purple-700 transition-colors hover:bg-purple-100 dark:text-purple-300 dark:hover:bg-purple-900/40"
            >
              <Pencil className="h-3.5 w-3.5" />
              Edit
            </button>
            <button
              type="button"
              onClick={handleRegenerate}
              disabled={busy !== null || !projectId}
              className="flex items-center gap-1 rounded px-2 py-1 text-xs font-medium text-gray-600 transition-colors hover:bg-gray-100 disabled:opacity-50 dark:text-gray-400 dark:hover:bg-gray-800"
              title="Re-judge the series' directing identity from the source material"
            >
              {busy === "regenerate" ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <RefreshCw className="h-3.5 w-3.5" />
              )}
              Regenerate
            </button>
          </div>
        )}

        {isEditing && (
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={handleSave}
              disabled={busy !== null}
              className="flex items-center gap-1 rounded bg-purple-600 px-2.5 py-1 text-xs font-medium text-white transition-colors hover:bg-purple-700 disabled:opacity-50"
            >
              {busy === "save" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              Save
            </button>
            <button
              type="button"
              onClick={cancelEditing}
              disabled={busy !== null}
              className="flex items-center gap-1 rounded px-2 py-1 text-xs font-medium text-gray-600 transition-colors hover:bg-gray-100 disabled:opacity-50 dark:text-gray-400 dark:hover:bg-gray-800"
            >
              <X className="h-3.5 w-3.5" />
              Cancel
            </button>
          </div>
        )}
      </div>

      <div className="px-4 py-4">
        {loading && (
          <div className="flex items-center gap-2 text-xs text-gray-500 dark:text-gray-400">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            Loading series video guide…
          </div>
        )}

        {error && (
          <div className="mb-3 rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
            {error}
          </div>
        )}

        {guide && isEditing && draft && (
          <div className="space-y-3">
            <EditField
              label="Series Title"
              value={draft.seriesTitle}
              onChange={(v) => setDraft({ ...draft, seriesTitle: v })}
            />
            <EditField
              label="Genre"
              value={draft.genre}
              onChange={(v) => setDraft({ ...draft, genre: v })}
            />
            <EditField
              label="Directing Philosophy"
              value={draft.directingPhilosophy}
              onChange={(v) => setDraft({ ...draft, directingPhilosophy: v })}
              rows={4}
              hint="Equipment and technique language — hold length, lens, cutting rhythm, blocking. Not adjectives."
            />
            <EditField
              label="World Tone"
              value={draft.worldTone}
              onChange={(v) => setDraft({ ...draft, worldTone: v })}
              rows={2}
            />
            <EditField
              label="Recurring Visual Motifs"
              value={draft.recurringVisualMotifs}
              onChange={(v) => setDraft({ ...draft, recurringVisualMotifs: v })}
              rows={3}
              hint="One per line."
            />
            <EditField
              label="Prohibitions"
              value={draft.prohibitions}
              onChange={(v) => setDraft({ ...draft, prohibitions: v })}
              rows={3}
              hint="One per line. Negative, checkable constraints — these are the only field that can be linted."
            />
            <p className="text-[11px] italic text-gray-500 dark:text-gray-500">
              Saving bumps the guide version; episodes generated before the change may
              no longer match it.
            </p>
          </div>
        )}

        {guide && !isEditing && (
          <div className="space-y-3">
            {guide.directingPhilosophy && (
              <ReadField label="Directing Philosophy" value={guide.directingPhilosophy} />
            )}
            {guide.worldTone && <ReadField label="World Tone" value={guide.worldTone} />}
            {(guide.seriesTitle || guide.genre) && (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {guide.seriesTitle && <ReadField label="Series Title" value={guide.seriesTitle} />}
                {guide.genre && <ReadField label="Genre" value={guide.genre} />}
              </div>
            )}
            {motifs.length > 0 && <ReadList label="Recurring Visual Motifs" items={motifs} />}
            {characterNotes.length > 0 && (
              <div>
                <FieldLabel>Character Directing Notes</FieldLabel>
                <div className="space-y-1">
                  {characterNotes.map(([characterId, note]) => (
                    <div key={characterId} className="flex gap-2 text-sm">
                      <span className="shrink-0 font-mono text-xs text-purple-700 dark:text-purple-300">
                        {characterId}
                      </span>
                      <span className="text-gray-700 dark:text-gray-300">{note}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
            {prohibitions.length > 0 && <ReadList label="Prohibitions" items={prohibitions} />}
          </div>
        )}
      </div>
    </section>
  );
}

function FieldLabel({ children }: { children: React.ReactNode }) {
  return (
    <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-500">
      {children}
    </div>
  );
}

function ReadField({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <FieldLabel>{label}</FieldLabel>
      <p className="text-sm leading-relaxed text-gray-700 dark:text-gray-300">{value}</p>
    </div>
  );
}

function ReadList({ label, items }: { label: string; items: string[] }) {
  return (
    <div>
      <FieldLabel>{label}</FieldLabel>
      <ul className="space-y-0.5 pl-4 text-sm text-gray-700 dark:text-gray-300">
        {items.map((item, i) => (
          <li key={i} className="list-disc leading-relaxed">
            {item}
          </li>
        ))}
      </ul>
    </div>
  );
}

function EditField({
  label,
  value,
  onChange,
  rows = 1,
  hint,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  rows?: number;
  hint?: string;
}) {
  return (
    <div>
      <FieldLabel>{label}</FieldLabel>
      {rows > 1 ? (
        <textarea
          value={value}
          rows={rows}
          onChange={(e) => onChange(e.target.value)}
          className="w-full rounded-md border border-gray-300 bg-white px-2 py-1.5 text-sm text-gray-800 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-200"
        />
      ) : (
        <input
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="w-full rounded-md border border-gray-300 bg-white px-2 py-1.5 text-sm text-gray-800 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-200"
        />
      )}
      {hint && <p className="mt-1 text-[11px] text-gray-500 dark:text-gray-500">{hint}</p>}
    </div>
  );
}
