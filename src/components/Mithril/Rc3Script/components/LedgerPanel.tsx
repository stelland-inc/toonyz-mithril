"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/shadcnUI/Button";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import { callRc3World, isRc3WorldStateEnabled, type Rc3WorldBody } from "@/lib/rc3/rc3World";
import {
  RC3_LEDGER_ATTRIBUTES,
  RC3_LEDGER_PERMANENCE,
  setRc3LedgerStatus,
  subscribeToRc3Ledger,
  type Rc3LedgerAttribute,
  type Rc3LedgerEntry,
  type Rc3LedgerPermanence,
  type Rc3LedgerStatus,
} from "../../services/firestore/rc3Ledger";

const ATTRIBUTE_KEYS: Record<Rc3LedgerAttribute, TranslationKey> = {
  outfit: "rc3_ledger_outfit",
  possession: "rc3_ledger_possession",
  condition: "rc3_ledger_condition",
  appearance: "rc3_ledger_appearance",
  item_condition: "rc3_ledger_item_condition",
  place_condition: "rc3_ledger_place_condition",
  ability: "rc3_ledger_ability",
  identity_state: "rc3_ledger_identity_state",
  relationship: "rc3_ledger_relationship",
};
const SCOPE_KEYS: Record<Rc3LedgerEntry["scope"], TranslationKey> = {
  scene: "rc3_ledger_scope_scene",
  arc: "rc3_ledger_scope_arc",
  series: "rc3_ledger_scope_series",
};
const STATUS_KEYS: Record<Rc3LedgerStatus, TranslationKey> = {
  proposed: "rc3_ledger_status_proposed",
  approved: "rc3_ledger_status_approved",
  retired: "rc3_ledger_status_retired",
};
const PERMANENCE_KEYS: Record<Rc3LedgerPermanence, TranslationKey> = {
  permanent: "rc3_ledger_permanent",
  lasting: "rc3_ledger_lasting",
  temporary: "rc3_ledger_temporary",
  scene: "rc3_ledger_scene_only",
};

const inputClass = "rounded border border-gray-300 bg-transparent px-1.5 py-0.5 text-xs dark:border-gray-600";
const small = "h-auto px-2 py-0.5 text-xs";

type LedgerAction = "approve" | "retire" | "edit" | "end" | "add";

/** W3: one fact's v1 label, read as before: "injured" for a condition with no other value. */
function factLabel(t: (key: TranslationKey) => string, entry: Rc3LedgerEntry): string {
  const key = ATTRIBUTE_KEYS[entry.attribute] ?? "rc3_ledger_condition";
  if (entry.attribute === "condition" && entry.value !== "injured") {
    return interpolate(t("rc3_ledger_condition_value"), { name: entry.name, value: entry.value });
  }
  if (entry.attribute === "ability") {
    // W7: the ability is the facet (its id); the value says whether it can be used.
    return interpolate(t("rc3_ledger_ability"), { name: entry.name, value: entry.value, ability: entry.key ?? "" });
  }
  return interpolate(t(key), { name: entry.name, value: entry.value });
}

/** W3: correct a fact's value, detail and permanence. */
function EditFact({ entry, onSave, onCancel }: {
  entry: Rc3LedgerEntry;
  onSave: (fields: Partial<Rc3WorldBody>) => Promise<void>;
  onCancel: () => void;
}) {
  const { t } = useLanguage();
  const [value, setValue] = useState(entry.value);
  const [detail, setDetail] = useState(entry.detail ?? "");
  const [permanence, setPermanence] = useState<Rc3LedgerPermanence | "">(entry.permanence ?? "");
  return (
    <span className="flex flex-wrap items-center gap-1" data-testid={`ledger-edit-${entry.entryId}`}>
      <input className={inputClass} value={value} onChange={(e) => setValue(e.target.value)} aria-label={t("rc3_ledger_value")} data-testid="ledger-edit-value" />
      <input className={inputClass} value={detail} onChange={(e) => setDetail(e.target.value)} aria-label={t("rc3_ledger_detail")} placeholder={t("rc3_ledger_detail")} data-testid="ledger-edit-detail" />
      <select className={inputClass} value={permanence} onChange={(e) => setPermanence(e.target.value as Rc3LedgerPermanence)} aria-label={t("rc3_ledger_permanence")} data-testid="ledger-edit-permanence">
        {RC3_LEDGER_PERMANENCE.map((p) => (
          <option key={p} value={p}>{t(PERMANENCE_KEYS[p])}</option>
        ))}
      </select>
      <Button variant="outline" className={small} disabled={!value.trim()} onClick={() => void onSave({ value, detail, permanence: permanence || undefined })} data-testid="ledger-edit-save">
        {t("rc3_ledger_save")}
      </Button>
      <Button variant="outline" className={small} onClick={onCancel}>{t("cancel")}</Button>
    </span>
  );
}

/** W3: a fact the source states that staging did not propose; cited, or recorded as the PD's. */
function AddFact({ onAdd }: { onAdd: (fields: Partial<Rc3WorldBody>) => Promise<boolean> }) {
  const { t } = useLanguage();
  const empty = { entityId: "", name: "", attribute: "condition" as Rc3LedgerAttribute, key: "", value: "", detail: "", permanence: "", sceneId: "", sources: "" };
  const [form, setForm] = useState(empty);
  const set = (patch: Partial<typeof empty>) => setForm({ ...form, ...patch });
  const ready = form.entityId.trim() && form.value.trim() && form.sceneId.trim();
  return (
    <details className="text-xs" data-testid="ledger-add">
      <summary className="cursor-pointer text-gray-600 dark:text-gray-400">{t("rc3_ledger_add")}</summary>
      <div className="mt-1 flex flex-wrap items-center gap-1">
        <input className={inputClass} placeholder={t("rc3_ledger_entity_id")} value={form.entityId} onChange={(e) => set({ entityId: e.target.value })} data-testid="ledger-add-entity" />
        <input className={inputClass} placeholder={t("rc3_ledger_name")} value={form.name} onChange={(e) => set({ name: e.target.value })} data-testid="ledger-add-name" />
        <select className={inputClass} value={form.attribute} onChange={(e) => set({ attribute: e.target.value as Rc3LedgerAttribute })} aria-label={t("rc3_ledger_attribute")} data-testid="ledger-add-attribute">
          {RC3_LEDGER_ATTRIBUTES.map((a) => (
            <option key={a} value={a}>{a}</option>
          ))}
        </select>
        <input className={inputClass} placeholder={t("rc3_ledger_key")} value={form.key} onChange={(e) => set({ key: e.target.value })} data-testid="ledger-add-key" />
        <input className={inputClass} placeholder={t("rc3_ledger_value")} value={form.value} onChange={(e) => set({ value: e.target.value })} data-testid="ledger-add-value" />
        <input className={inputClass} placeholder={t("rc3_ledger_detail")} value={form.detail} onChange={(e) => set({ detail: e.target.value })} data-testid="ledger-add-detail" />
        <select className={inputClass} value={form.permanence} onChange={(e) => set({ permanence: e.target.value })} aria-label={t("rc3_ledger_permanence")} data-testid="ledger-add-permanence">
          <option value="">{t("rc3_ledger_permanence_default")}</option>
          {RC3_LEDGER_PERMANENCE.map((p) => (
            <option key={p} value={p}>{t(PERMANENCE_KEYS[p])}</option>
          ))}
        </select>
        <input className={inputClass} placeholder={t("rc3_ledger_from_scene")} value={form.sceneId} onChange={(e) => set({ sceneId: e.target.value })} data-testid="ledger-add-scene" />
        <input className={inputClass} placeholder={t("rc3_ledger_sources")} value={form.sources} onChange={(e) => set({ sources: e.target.value })} data-testid="ledger-add-sources" />
        <Button
          variant="outline"
          className={small}
          disabled={!ready}
          data-testid="ledger-add-save"
          onClick={async () => {
            const done = await onAdd({
              entityId: form.entityId.trim(),
              name: form.name.trim() || undefined,
              attribute: form.attribute,
              key: form.key.trim() || undefined,
              value: form.value,
              detail: form.detail || undefined,
              permanence: (form.permanence || undefined) as Rc3LedgerPermanence | undefined,
              sceneId: form.sceneId.trim(),
              sourceRefs: form.sources.split(",").map((s) => s.trim()).filter(Boolean),
            });
            if (done) setForm(empty);
          }}
        >
          {t("rc3_ledger_add_save")}
        </Button>
      </div>
      <p className="mt-1 text-gray-500">{t("rc3_ledger_add_hint")}</p>
    </details>
  );
}

/**
 * Batch 14: facts that may outlast a scene, proposed by code from the episode's staging. Only
 * approved ones reach the next episode. W3 (with its flag): decisions go through the backend, and
 * the PD can correct a fact, end it from a scene, or add one the source states. Renders nothing
 * while there are none, unless the PD can add one.
 */
export function LedgerPanel({ projectId, approver }: { projectId: string; approver: { id: string; name: string } | null }) {
  const { t } = useLanguage();
  const world = isRc3WorldStateEnabled();
  const [entries, setEntries] = useState<Rc3LedgerEntry[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [ending, setEnding] = useState<{ entryId: string; sceneId: string } | null>(null);

  useEffect(() => {
    setEntries([]);
    return subscribeToRc3Ledger(projectId, setEntries);
  }, [projectId]);

  if (entries.length === 0 && !(world && approver)) return null;

  const act = async (action: LedgerAction, fields: Partial<Rc3WorldBody> = {}): Promise<boolean> => {
    setError(null);
    try {
      await callRc3World("ledger", { projectId, decision: action, ...fields });
      return true;
    } catch (err) {
      console.error("Failed to save the ledger decision:", err);
      setError(t("rc3_ledger_save_failed"));
      return false;
    }
  };

  const decide = async (entry: Rc3LedgerEntry, status: Rc3LedgerStatus) => {
    if (!approver) return;
    if (world) {
      await act(status === "approved" ? "approve" : "retire", { entryId: entry.entryId });
      return;
    }
    setError(null);
    try {
      await setRc3LedgerStatus(projectId, entry.entryId, status, approver.name);
    } catch (err) {
      console.error("Failed to save the ledger decision:", err);
      setError(t("rc3_ledger_save_failed"));
    }
  };

  return (
    <section className="space-y-2 rounded-lg border border-gray-200 p-4 dark:border-gray-700" data-testid="ledger">
      <h3 className="text-sm font-bold text-gray-700 dark:text-gray-300">{t("rc3_ledger_title")}</h3>
      <p className="text-xs text-gray-500 dark:text-gray-400">{t("rc3_ledger_note")}</p>
      <ul className="space-y-1 text-sm">
        {entries.map((entry) => (
          <li key={entry.entryId} className="flex flex-wrap items-center gap-2" data-testid={`ledger-${entry.entryId}`}>
            <span className="text-gray-800 dark:text-gray-200">
              {world ? factLabel(t, entry) : interpolate(t(ATTRIBUTE_KEYS[entry.attribute]), { name: entry.name, value: entry.value })}
            </span>
            {world && entry.detail && <span className="text-xs text-gray-600 dark:text-gray-400">({entry.detail})</span>}
            <span className="font-mono text-xs text-gray-500">
              {entry.validFrom?.shotId ?? entry.validFrom?.sceneId} · {t(SCOPE_KEYS[entry.scope])}
            </span>
            {world && entry.permanence && (
              <span className="text-xs text-gray-500" data-testid={`ledger-permanence-${entry.entryId}`}>
                {t(PERMANENCE_KEYS[entry.permanence])}
              </span>
            )}
            {world && entry.validUntil && (
              <span className="text-xs text-gray-500" data-testid={`ledger-until-${entry.entryId}`}>
                {interpolate(t("rc3_ledger_until"), { scene: entry.validUntil.sceneId })}
              </span>
            )}
            {world && entry.origin === "pd" && <span className="text-xs text-gray-500">{t("rc3_ledger_by_pd")}</span>}
            <span className="text-xs text-gray-500" data-status={entry.status}>
              {t(STATUS_KEYS[entry.status])}
            </span>
            {approver && entry.status !== "approved" && (
              <Button variant="outline" className={small} onClick={() => void decide(entry, "approved")}>
                {t("rc3_ledger_approve")}
              </Button>
            )}
            {approver && entry.status !== "retired" && (
              <Button variant="outline" className={small} onClick={() => void decide(entry, "retired")}>
                {t("rc3_ledger_retire")}
              </Button>
            )}
            {world && approver && editing !== entry.entryId && (
              <Button variant="outline" className={small} onClick={() => setEditing(entry.entryId)} data-testid={`ledger-edit-open-${entry.entryId}`}>
                {t("rc3_ledger_edit")}
              </Button>
            )}
            {world && approver && editing === entry.entryId && (
              <EditFact
                entry={entry}
                onCancel={() => setEditing(null)}
                onSave={async (fields) => {
                  if (await act("edit", { entryId: entry.entryId, ...fields })) setEditing(null);
                }}
              />
            )}
            {world && approver && !entry.validUntil && ending?.entryId !== entry.entryId && (
              <Button variant="outline" className={small} onClick={() => setEnding({ entryId: entry.entryId, sceneId: "" })} data-testid={`ledger-end-open-${entry.entryId}`}>
                {t("rc3_ledger_end")}
              </Button>
            )}
            {world && approver && ending?.entryId === entry.entryId && (
              <span className="flex items-center gap-1">
                <input
                  className={inputClass}
                  placeholder={t("rc3_ledger_end_scene")}
                  value={ending.sceneId}
                  onChange={(e) => setEnding({ entryId: entry.entryId, sceneId: e.target.value })}
                  data-testid="ledger-end-scene"
                />
                <Button
                  variant="outline"
                  className={small}
                  disabled={!ending.sceneId.trim()}
                  data-testid="ledger-end-save"
                  onClick={async () => {
                    if (await act("end", { entryId: entry.entryId, untilSceneId: ending.sceneId.trim() })) setEnding(null);
                  }}
                >
                  {t("rc3_ledger_end")}
                </Button>
                <Button variant="outline" className={small} onClick={() => setEnding(null)}>{t("cancel")}</Button>
              </span>
            )}
          </li>
        ))}
      </ul>
      {world && approver && <AddFact onAdd={(fields) => act("add", fields)} />}
      {error && <p className="text-xs text-red-600 dark:text-red-400">{error}</p>}
    </section>
  );
}
