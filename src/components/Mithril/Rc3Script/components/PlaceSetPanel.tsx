"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/shadcnUI/Button";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import {
  checkRc3People,
  fetchRc3Place,
  RC3_WALLS,
  readRc3Place,
  saveRc3PlaceRecord,
  tagRc3Plate,
  type Rc3PlaceElement,
  type Rc3PlaceRecord,
  type Rc3PlaceView,
  type Rc3Wall,
} from "@/lib/rc3/rc3Places";

const small = "h-auto px-2 py-0.5 text-xs";
const field =
  "rounded border border-gray-300 bg-white px-1 py-0.5 text-xs text-gray-900 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100";
const WALL_KEYS: Record<Rc3Wall, TranslationKey> = {
  far: "rc3_place_wall_far",
  left: "rc3_place_wall_left",
  right: "rc3_place_wall_right",
  behind: "rc3_place_wall_behind",
};
const EMPTY: Rc3PlaceRecord = { elements: [], zones: {}, light: "" };

function People({ status }: { status: "pass" | "fail" | null | undefined }) {
  const { t } = useLanguage();
  if (!status) return <span className="text-gray-500">{t("rc3_place_people_unchecked")}</span>;
  return status === "pass" ? (
    <span className="text-green-700 dark:text-green-400">{t("rc3_place_people_pass")}</span>
  ) : (
    <span className="font-bold text-red-600 dark:text-red-400">{t("rc3_place_people_fail")}</span>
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

  return (
    <div className="space-y-2 rounded border border-gray-200 p-2 text-xs dark:border-gray-700" data-testid={`place-${backgroundId}`}>
      <div className="font-bold text-gray-800 dark:text-gray-200">{t("rc3_place_title")}</div>
      <p className="text-gray-600 dark:text-gray-400">{t("rc3_place_hint")}</p>

      <div className="flex flex-wrap items-center gap-2">
        <span>{t("rc3_place_master")}</span>
        <People status={view.mediumPeopleCheck} />
        <Button variant="outline" className={small} disabled={busy !== null} onClick={() => void act("people:", () => checkRc3People(projectId, backgroundId, null))}>
          {t("rc3_place_check_people")}
        </Button>
        <Button variant="outline" className={small} disabled={busy !== null || !view.mediumImageRef} onClick={() => void act("read", () => readRc3Place(projectId, backgroundId))}>
          {t("rc3_place_read")}
        </Button>
      </div>

      <table className="w-full">
        <tbody>
          {draft.elements.map((e, i) => (
            <tr key={i}>
              <td className="pr-1">
                <input aria-label={t("rc3_place_element")} className={`${field} w-24`} value={e.element} maxLength={40} onChange={(ev) => setElement(i, { element: ev.target.value })} />
              </td>
              <td className="pr-1">
                <input aria-label={t("rc3_place_identity")} className={`${field} w-full`} value={e.identity} maxLength={200} onChange={(ev) => setElement(i, { identity: ev.target.value })} />
              </td>
              <td className="pr-1">
                <select aria-label={t("rc3_place_wall")} className={field} value={e.wall} onChange={(ev) => setElement(i, { wall: ev.target.value as Rc3Wall })}>
                  {RC3_WALLS.map((w) => (
                    <option key={w} value={w}>
                      {t(WALL_KEYS[w])}
                    </option>
                  ))}
                </select>
              </td>
              <td>
                <Button variant="outline" className={small} onClick={() => setDraft({ ...draft, elements: draft.elements.filter((_, j) => j !== i) })}>
                  {t("rc3_place_remove")}
                </Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="outline"
          className={small}
          onClick={() => setDraft({ ...draft, elements: [...draft.elements, { element: "", identity: "", wall: "far" }] })}
        >
          {t("rc3_place_add")}
        </Button>
        <Button
          className={small}
          disabled={busy !== null || draft.elements.some((e) => !e.element.trim())}
          onClick={() => void act("save", () => saveRc3PlaceRecord(projectId, backgroundId, draft))}
        >
          {t("rc3_place_save")}
        </Button>
      </div>

      {view.plates.length > 0 && (
        <ul className="space-y-1">
          {view.plates.map((plate) => (
            <li key={plate.name} className="flex flex-wrap items-center gap-2" data-testid={`plate-${plate.name}`}>
              <span className="font-mono">{plate.name}</span>
              <label className="flex items-center gap-1">
                {t("rc3_place_faces")}
                <select
                  aria-label={`${t("rc3_place_faces")} ${plate.name}`}
                  className={field}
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
                </select>
              </label>
              <People status={plate.peopleCheck} />
              <Button
                variant="outline"
                className={small}
                disabled={busy !== null || !plate.imageRef}
                onClick={() => void act(`people:${plate.name}`, () => checkRc3People(projectId, backgroundId, plate.name))}
              >
                {t("rc3_place_check_people")}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {error && <p className="text-red-600 dark:text-red-400">{error}</p>}
    </div>
  );
}
