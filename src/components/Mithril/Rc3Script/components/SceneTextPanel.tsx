"use client";

import { useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { Button } from "@/components/shadcnUI/Button";
import { Input } from "@/components/shadcnUI/Input";
import type { Rc3SceneTextEntry } from "@/lib/rc3/sceneText";
import type { Rc3Run } from "../../services/firestore/types";
import { scriptRefs } from "../utils/sheets";

export interface SceneTextBeat {
  id: string;
  text: string;
}

export interface SceneTextItem {
  id: string;
  name: string;
}

interface SceneTextPanelProps {
  entries: Rc3SceneTextEntry[];
  beats: SceneTextBeat[];
  items: SceneTextItem[];
  /** Called with the whole new list; the parent saves it. */
  onChange: (entries: Rc3SceneTextEntry[]) => void;
  disabled?: boolean;
}

const SELECT_CLASS =
  "h-9 min-w-0 rounded-md border border-input bg-transparent px-2 text-sm dark:bg-gray-900";

/** Beats (with text) and item choices a run offers the panel. Items carry their ID as the name. */
export function sceneTextOptions(
  run: Pick<Rc3Run, "script" | "sourceItemRefs" | "sceneText">
): { beats: SceneTextBeat[]; items: SceneTextItem[] } {
  const beats: SceneTextBeat[] = [];
  const scenes = Array.isArray(run.script?.scenes) ? (run.script.scenes as unknown[]) : [];
  for (const scene of scenes as Array<Record<string, unknown>>) {
    const list = Array.isArray(scene?.beats) ? (scene.beats as Array<Record<string, unknown>>) : [];
    for (const beat of list) {
      if (typeof beat?.beat_id === "string") {
        beats.push({ id: beat.beat_id, text: typeof beat.text === "string" ? beat.text : "" });
      }
    }
  }
  const ids = scriptRefs(run.script, run.sourceItemRefs).items;
  for (const entry of run.sceneText ?? []) {
    if (entry.itemId && !ids.includes(entry.itemId)) ids.push(entry.itemId);
  }
  return { beats, items: ids.map((id) => ({ id, name: id })) };
}

function newEntryId(entries: Rc3SceneTextEntry[]): string {
  let n = entries.length + 1;
  while (entries.some((e) => e.id === `pd-${n}`)) n += 1;
  return `pd-${n}`;
}

/** One row: text is a draft until blur, so a keystroke does not write to Firestore. */
function Row({
  entry,
  beat,
  items,
  disabled,
  onPatch,
  onRemove,
}: {
  entry: Rc3SceneTextEntry;
  beat: SceneTextBeat | undefined;
  items: SceneTextItem[];
  disabled: boolean;
  onPatch: (patch: Partial<Rc3SceneTextEntry>) => void;
  onRemove: () => void;
}) {
  const { t } = useLanguage();
  const [draft, setDraft] = useState(entry.text);
  const [seen, setSeen] = useState(entry.text);
  // Follow a saved change that came from outside (reload, other tab).
  if (entry.text !== seen) {
    setSeen(entry.text);
    setDraft(entry.text);
  }
  const shown = draft.trim();
  const notInBeat = shown !== "" && beat !== undefined && !beat.text.includes(shown);

  const commit = () => {
    if (draft !== entry.text) onPatch({ text: draft, source: "pd" });
  };

  return (
    <li className="space-y-1" data-testid={`rc3-scene-text-row-${entry.id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="shrink-0 font-mono text-xs text-gray-500 dark:text-gray-400">
          {entry.beatId}
        </span>
        <select
          aria-label={t("rc3_scene_text_item_label")}
          className={SELECT_CLASS}
          value={entry.itemId}
          disabled={disabled}
          onChange={(e) => onPatch({ itemId: e.target.value, source: "pd" })}
        >
          <option value="">{t("rc3_scene_text_item_pick")}</option>
          {items.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
        <Input
          aria-label={t("rc3_scene_text_text_label")}
          className="min-w-0 flex-1"
          value={draft}
          disabled={disabled}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
        />
        <Button
          variant="outline"
          className="h-auto px-3 py-1 text-sm"
          disabled={disabled}
          onClick={onRemove}
        >
          {t("rc3_scene_text_remove")}
        </Button>
      </div>
      {notInBeat && (
        <p
          className="text-xs text-amber-700 dark:text-amber-300"
          data-testid={`rc3-scene-text-hint-${entry.id}`}
        >
          {t("rc3_scene_text_beat_missing")}
        </p>
      )}
    </li>
  );
}

/**
 * The written lines the script quotes on objects (#1037 D4): edit the text, change the item,
 * remove, or add a row. Pure view over `entries`; every edit hands the whole new list to
 * `onChange`. Text edits commit on blur.
 */
export function SceneTextPanel({ entries, beats, items, onChange, disabled = false }: SceneTextPanelProps) {
  const { t } = useLanguage();
  const [newBeat, setNewBeat] = useState("");
  const [newItem, setNewItem] = useState("");
  const [newText, setNewText] = useState("");

  const beatById = new Map(beats.map((b) => [b.id, b]));
  const beatId = newBeat || beats[0]?.id || "";
  const canAdd = !disabled && beatId !== "" && newItem !== "" && newText.trim() !== "";

  const patch = (id: string, change: Partial<Rc3SceneTextEntry>) =>
    onChange(entries.map((e) => (e.id === id ? { ...e, ...change } : e)));

  const add = () => {
    if (!canAdd) return;
    onChange([
      ...entries,
      { id: newEntryId(entries), beatId, itemId: newItem, text: newText.trim(), source: "pd" },
    ]);
    setNewText("");
  };

  return (
    <section
      className="space-y-2 rounded-md bg-gray-50 p-3 dark:bg-gray-900/40"
      data-testid="rc3-scene-text-panel"
    >
      <h4 className="text-sm font-bold text-gray-800 dark:text-gray-200">
        {t("rc3_scene_text_title")}
      </h4>
      <p className="text-xs text-gray-600 dark:text-gray-400">{t("rc3_scene_text_hint")}</p>
      {entries.length === 0 ? (
        <p className="text-xs text-gray-500 dark:text-gray-400">{t("rc3_scene_text_empty")}</p>
      ) : (
        <ul className="space-y-2">
          {entries.map((entry) => (
            <Row
              key={entry.id}
              entry={entry}
              beat={beatById.get(entry.beatId)}
              items={items}
              disabled={disabled}
              onPatch={(change) => patch(entry.id, change)}
              onRemove={() => onChange(entries.filter((e) => e.id !== entry.id))}
            />
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-2" data-testid="rc3-scene-text-add">
        <select
          aria-label={t("rc3_scene_text_beat_label")}
          className={SELECT_CLASS}
          value={beatId}
          disabled={disabled}
          onChange={(e) => setNewBeat(e.target.value)}
        >
          {beats.map((b) => (
            <option key={b.id} value={b.id}>
              {b.id}
            </option>
          ))}
        </select>
        <select
          aria-label={`${t("rc3_scene_text_item_label")} (+)`}
          className={SELECT_CLASS}
          value={newItem}
          disabled={disabled}
          onChange={(e) => setNewItem(e.target.value)}
        >
          <option value="">{t("rc3_scene_text_item_pick")}</option>
          {items.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
        <Input
          aria-label={`${t("rc3_scene_text_text_label")} (+)`}
          className="min-w-0 flex-1"
          value={newText}
          disabled={disabled}
          onChange={(e) => setNewText(e.target.value)}
        />
        <Button className="h-auto px-3 py-1 text-sm" disabled={!canAdd} onClick={add}>
          {t("rc3_scene_text_add")}
        </Button>
      </div>
    </section>
  );
}
