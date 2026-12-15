"use client";

import { useCallback, useEffect, useState } from "react";
import { Plus, ScanText, Sofa, Trash2, Users } from "lucide-react";
import { Button, IconButton, Input, NativeSelect, cn } from "@/ui";
import { FormActions, StatusPill, UnsavedNote } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import {
  checkRc3People,
  fetchRc3Place,
  RC3_WALLS,
  readRc3Place,
  saveRc3PlaceRecord,
  tagRc3Plate,
  type Rc3Duplicate,
  type Rc3PlaceElement,
  type Rc3PlaceRecord,
  type Rc3PlaceView,
  type Rc3Wall,
} from "@/lib/rc3/rc3Places";

const WALL_KEYS: Record<Rc3Wall, TranslationKey> = {
  far: "rc3_place_wall_far",
  left: "rc3_place_wall_left",
  right: "rc3_place_wall_right",
  behind: "rc3_place_wall_behind",
};
const EMPTY: Rc3PlaceRecord = { elements: [], zones: {}, light: "" };
/** Element | how it looks | wall + remove, on one line from tablet width. */
const ELEMENT_GRID = "grid gap-2 md:grid-cols-[minmax(0,10rem)_minmax(0,1fr)_minmax(0,14rem)] md:items-center md:gap-3";

/**
 * One picture's people check. #1120, with `keyframeWarn`: the pill is about people only, and elements drawn more often
 * than the place record are a quiet note that blocks nothing.
 */
function People({ status, duplicates = [] }: { status: "pass" | "fail" | null | undefined; duplicates?: Rc3Duplicate[] }) {
  const { t } = useLanguage();
  const warn = Boolean(useRc3Config()?.keyframeWarn);
  if (!status) return <StatusPill tone="neutral">{t("rc3_place_people_unchecked")}</StatusPill>;
  const pill =
    status === "pass" ? (
      <StatusPill tone="ready">{t(warn ? "rc3_place_people_none" : "rc3_place_people_pass")}</StatusPill>
    ) : (
      <StatusPill tone="failed">{t(warn ? "rc3_place_people_found" : "rc3_place_people_fail")}</StatusPill>
    );
  if (!warn || duplicates.length === 0) return pill;
  const items = duplicates.map((d) => `${d.element} ${d.count} (${d.expected})`).join(", ");
  return (
    <>
      {pill}
      <p className="basis-full text-xs text-ink-muted">{interpolate(t("rc3_place_doubled_note"), { items })}</p>
    </>
  );
}

/**
 * Audit P1.4 (VIS-02/15/16): one background's place as a set.
 *
 * - **Record:** the place's fixed elements, how each looks, and which wall it is on. It has no
 *   positions; keyframes print it as the SET.
 * - **Walls:** each plate (a view drawn above) is tagged with the wall it faces, so a shot looking
 *   at that wall gets that plate.
 * - **People checks:** the master and every plate are checked for people.
 */
export function PlaceSetPanel({ projectId, backgroundId }: { projectId: string; backgroundId: string }) {
  const { t } = useLanguage();
  const [view, setView] = useState<Rc3PlaceView | null>(null);
  const [draft, setDraft] = useState<Rc3PlaceRecord>(EMPTY);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  // #1120: a plate's doubled elements are known only from the check just run on it.
  const [plateDuplicates, setPlateDuplicates] = useState<Record<string, Rc3Duplicate[]>>({});

  const show = (next: Rc3PlaceView) => {
    setView(next);
    setDraft(next.record ? { elements: next.record.elements, zones: next.record.zones ?? {}, light: next.record.light ?? "" } : EMPTY);
  };

  const load = useCallback(async () => {
    try {
      show(await fetchRc3Place(projectId, backgroundId));
    } catch {
      setView(null);
    }
  }, [projectId, backgroundId]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!view) return null;

  const act = async (what: string, run: () => Promise<Rc3PlaceView>) => {
    setBusy(what);
    setError(null);
    try {
      show(await run());
    } catch (err) {
      setError(err instanceof Error ? err.message : t("rc3_place_failed"));
    } finally {
      setBusy(null);
    }
  };

  const setElement = (index: number, patch: Partial<Rc3PlaceElement>) =>
    setDraft({ ...draft, elements: draft.elements.map((e, i) => (i === index ? { ...e, ...patch } : e)) });

  // The record form's own state against what is saved (only the elements are edited here).
  const dirty = JSON.stringify(draft.elements) !== JSON.stringify(view.record?.elements ?? []);

  return (
    <section className="space-y-5 rounded-2xl border border-line bg-white/[0.02] p-4" data-testid={`place-${backgroundId}`}>
      <header className="flex items-start gap-3">
        <span aria-hidden className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-brand/15 text-brand-strong [&_svg]:size-4">
          <Sofa />
        </span>
        <div className="min-w-0 space-y-1">
          <h5 className="text-small font-semibold text-ink">{t("rc3_place_title")}</h5>
          <p className="text-[12px] leading-snug text-ink-subtle">{t("rc3_place_hint")}</p>
        </div>
      </header>

      {/* The master picture: its people check and the read, each acting on that picture alone. */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-white/[0.02] px-3.5 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-small font-medium text-ink">{t("rc3_place_master")}</span>
          <People status={view.mediumPeopleCheck} duplicates={view.mediumDuplicates} />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="ghost" size="sm" disabled={busy !== null} onClick={() => void act("people:", () => checkRc3People(projectId, backgroundId, null))}>
            <Users aria-hidden />
            {t("rc3_place_check_people")}
          </Button>
          <Button variant="secondary" size="sm" disabled={busy !== null || !view.mediumImageRef} onClick={() => void act("read", () => readRc3Place(projectId, backgroundId))}>
            <ScanText aria-hidden />
            {t("rc3_place_read")}
          </Button>
        </div>
      </div>

      {/* The record: its own form, saved with the bar at its end. */}
      <div className="space-y-3">
        {draft.elements.length > 0 && (
          <div aria-hidden className={cn(ELEMENT_GRID, "hidden px-3 md:grid")}>
            <span className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle">{t("rc3_place_element")}</span>
            <span className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle">{t("rc3_place_identity")}</span>
            <span className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle">{t("rc3_place_wall")}</span>
          </div>
        )}
        <ul className="space-y-2">
          {draft.elements.map((e, i) => (
            <li key={i} className={cn(ELEMENT_GRID, "rounded-xl border border-line bg-white/[0.02] px-3 py-2.5")}>
              <Input
                aria-label={t("rc3_place_element")}
                placeholder={t("rc3_place_element")}
                className="h-9 rounded-lg px-3 text-small"
                value={e.element}
                maxLength={40}
                onChange={(ev) => setElement(i, { element: ev.target.value })}
              />
              <Input
                aria-label={t("rc3_place_identity")}
                placeholder={t("rc3_place_identity")}
                className="h-9 rounded-lg px-3 text-small"
                value={e.identity}
                maxLength={200}
                onChange={(ev) => setElement(i, { identity: ev.target.value })}
              />
              <div className="flex items-center gap-2">
                <NativeSelect
                  size="sm"
                  aria-label={t("rc3_place_wall")}
                  wrapperClassName="min-w-0 flex-1"
                  value={e.wall}
                  onChange={(ev) => setElement(i, { wall: ev.target.value as Rc3Wall })}
                >
                  {RC3_WALLS.map((w) => (
                    <option key={w} value={w}>
                      {t(WALL_KEYS[w])}
                    </option>
                  ))}
                </NativeSelect>
                <IconButton
                  size="icon-sm"
                  label={t("rc3_place_remove")}
                  className="hover:bg-status-failed/15 hover:text-status-failed"
                  onClick={() => setDraft({ ...draft, elements: draft.elements.filter((_, j) => j !== i) })}
                >
                  <Trash2 aria-hidden />
                </IconButton>
              </div>
            </li>
          ))}
        </ul>
        <button
          type="button"
          className="flex w-full items-center justify-center gap-2 rounded-xl border border-dashed border-line-strong px-3 py-2.5 text-small font-medium text-ink-muted outline-none transition-colors duration-200 hover:border-brand-strong/60 hover:bg-brand/[0.06] hover:text-brand-strong focus-visible:ring-2 focus-visible:ring-brand-strong/60"
          onClick={() => setDraft({ ...draft, elements: [...draft.elements, { element: "", identity: "", wall: "far" }] })}
        >
          <Plus aria-hidden className="size-4" />
          {t("rc3_place_add")}
        </button>
        <FormActions status={dirty ? <UnsavedNote>{t("studio_form_unsaved")}</UnsavedNote> : null}>
          <Button
            size="sm"
            loading={busy === "save"}
            disabled={busy !== null || draft.elements.some((e) => !e.element.trim())}
            onClick={() => void act("save", () => saveRc3PlaceRecord(projectId, backgroundId, draft))}
          >
            {t("rc3_place_save")}
          </Button>
        </FormActions>
      </div>

      {view.plates.length > 0 && (
        <ul className="space-y-2 border-t border-line pt-4">
          {view.plates.map((plate) => (
            <li
              key={plate.name}
              className="flex flex-wrap items-center gap-x-4 gap-y-2.5 rounded-xl border border-line bg-white/[0.02] px-3.5 py-2.5"
              data-testid={`plate-${plate.name}`}
            >
              <span className="font-mono text-small font-medium text-ink">{plate.name}</span>
              <label className="flex items-center gap-2">
                <span className="text-small font-medium text-ink-muted">{t("rc3_place_faces")}</span>
                <NativeSelect
                  size="sm"
                  aria-label={`${t("rc3_place_faces")} ${plate.name}`}
                  value={plate.faces ?? ""}
                  disabled={busy !== null}
                  onChange={(ev) =>
                    void act(`faces:${plate.name}`, () =>
                      tagRc3Plate(projectId, backgroundId, plate.name, (ev.target.value || null) as Rc3Wall | null)
                    )
                  }
                >
                  <option value="">{t("rc3_place_faces_unset")}</option>
                  {RC3_WALLS.filter((w) => w !== "far").map((w) => (
                    <option key={w} value={w}>
                      {t(WALL_KEYS[w])}
                    </option>
                  ))}
                </NativeSelect>
              </label>
              <People status={plate.peopleCheck} duplicates={plateDuplicates[plate.name]} />
              <Button
                variant="ghost"
                size="sm"
                className="ml-auto"
                disabled={busy !== null || !plate.imageRef}
                onClick={() =>
                  void act(`people:${plate.name}`, async () => {
                    const next = await checkRc3People(projectId, backgroundId, plate.name);
                    setPlateDuplicates((known) => ({ ...known, [plate.name]: next.check?.duplicates ?? [] }));
                    return next;
                  })
                }
              >
                <Users aria-hidden />
                {t("rc3_place_check_people")}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {error && <p className="text-small text-status-failed">{error}</p>}
    </section>
  );
}
